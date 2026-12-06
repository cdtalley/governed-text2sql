"""The agent: ground the schema, generate SQL, enforce the guard, execute, self-correct."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field

from governed_text2sql.backends.base import BackendError, Feedback, GenerationRequest, SQLBackend
from governed_text2sql.executor import QueryResult, ReadOnlyExecutor
from governed_text2sql.guard import Guard, GuardResult
from governed_text2sql.schema import SchemaCatalog


@dataclass
class Attempt:
    """One generate -> guard -> execute cycle."""

    raw_sql: str | None
    guard: GuardResult | None = None
    error: str | None = None  # execution error, if the DB rejected or failed the query
    result: QueryResult | None = None

    @property
    def executed(self) -> bool:
        return self.result is not None


@dataclass
class AgentResult:
    question: str
    backend: str
    retrieved_tables: list[str]
    attempts: list[Attempt] = field(default_factory=list)
    refusal: str | None = None
    latency_s: float = 0.0

    @property
    def final(self) -> Attempt | None:
        return self.attempts[-1] if self.attempts else None

    @property
    def ok(self) -> bool:
        return self.final is not None and self.final.executed

    @property
    def result(self) -> QueryResult | None:
        return self.final.result if self.final else None

    @property
    def sql(self) -> str | None:
        """The SQL that actually ran (the guard's rewrite), if any."""
        if self.final and self.final.guard and self.final.guard.ok:
            return self.final.guard.sql
        return None

    @property
    def blocked(self) -> bool:
        return any(a.guard is not None and not a.guard.ok for a in self.attempts) and not self.ok


class Text2SQLAgent:
    """Question in, governed result out.

    ``max_attempts`` bounds the self-correction loop. A *fatal* guard violation (a write, a stacked
    statement, a PII predicate, ...) ends the loop immediately: the model is not allowed to probe
    the guard by retrying.
    """

    def __init__(
        self,
        catalog: SchemaCatalog,
        executor: ReadOnlyExecutor,
        backend: SQLBackend,
        guard: Guard | None = None,
        max_attempts: int = 3,
    ) -> None:
        self.catalog = catalog
        self.executor = executor
        self.backend = backend
        self.guard = guard or Guard(executor.policy)
        self.max_attempts = max_attempts

    def ask(self, question: str) -> AgentResult:
        started = time.perf_counter()
        schema = self.catalog.retrieve(question)
        out = AgentResult(question, self.backend.name, schema.table_names)
        history: list[Feedback] = []
        for _ in range(self.max_attempts):
            try:
                raw = self.backend.generate(GenerationRequest(question, schema, tuple(history)))
            except BackendError as exc:
                out.refusal = f"backend error: {exc}"
                break
            if raw is None:
                out.refusal = "the backend could not produce SQL for this question"
                break
            attempt = Attempt(raw)
            out.attempts.append(attempt)
            attempt.guard = self.guard.check(raw)
            if not attempt.guard.ok:
                if attempt.guard.fatal:
                    out.refusal = f"blocked by guardrails: {attempt.guard.feedback()}"
                    break
                history.append(Feedback(raw, attempt.guard.feedback()))
                continue
            try:
                assert attempt.guard.sql is not None
                attempt.result = self.executor.execute(attempt.guard.sql)
                break
            except sqlite3.Error as exc:
                attempt.error = str(exc)
                history.append(Feedback(raw, f"the database returned an error: {exc}"))
        if not out.ok and out.refusal is None:
            last = out.final
            reason = (last.guard.feedback() if last and last.guard and not last.guard.ok else
                      (last.error if last else "no attempt"))  # fmt: skip
            out.refusal = f"no valid query after {len(out.attempts)} attempt(s): {reason}"
        out.latency_s = time.perf_counter() - started
        return out
