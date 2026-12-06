"""Execution-accuracy evaluation on the bundled demo database.

A prediction counts as correct when the rows its SQL returns equal the rows the hand-written gold
SQL returns (the standard "execution accuracy" metric). Row order matters only when the gold query
has an ORDER BY; floats are compared to 4 decimal places; column names are ignored.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

from governed_text2sql.agent import AgentResult, Text2SQLAgent
from governed_text2sql.demo_db import DATA_DIR
from governed_text2sql.executor import QueryResult


def load_questions(path: str | Path | None = None) -> list[dict[str, str]]:
    return json.loads(Path(path or DATA_DIR / "eval_questions.json").read_text())


def _norm_cell(value: Any) -> Any:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, int | float):
        return round(float(value), 4)
    return value


def _norm_rows(rows: Any) -> list[tuple[Any, ...]]:
    return [tuple(_norm_cell(v) for v in row) for row in rows]


def gold_is_ordered(gold_sql: str) -> bool:
    tree = sqlglot.parse_one(gold_sql, read="sqlite")
    return isinstance(tree, exp.Select) and tree.args.get("order") is not None


def results_match(
    predicted: QueryResult | None, gold_rows: list[tuple[Any, ...]], ordered: bool
) -> bool:
    if predicted is None:
        return False
    got, want = _norm_rows(predicted.rows), _norm_rows(gold_rows)
    if len(got) != len(want):
        return False
    if want and got and len(got[0]) != len(want[0]):
        return False
    if ordered:
        return got == want
    return sorted(got, key=repr) == sorted(want, key=repr)


def tables_in(sql: str) -> set[str]:
    tree = sqlglot.parse_one(sql, read="sqlite")
    return {t.name.lower() for t in tree.find_all(exp.Table)}


@dataclass
class QuestionResult:
    id: str
    category: str
    difficulty: str
    question: str
    gold_sql: str
    predicted_sql: str | None
    status: str  # correct | wrong_result | blocked | error | no_sql
    correct: bool
    first_attempt_correct: bool
    attempts: int
    retrieval_recall: float
    latency_s: float
    note: str = ""


@dataclass
class EvalReport:
    backend: str
    n: int
    results: list[QuestionResult] = field(default_factory=list)

    def _rate(self, items: list[QuestionResult], attr: str = "correct") -> float:
        return round(sum(getattr(r, attr) for r in items) / len(items), 4) if items else 0.0

    def breakdown(self, key: str) -> dict[str, dict[str, float | int]]:
        groups: dict[str, list[QuestionResult]] = defaultdict(list)
        for r in self.results:
            groups[getattr(r, key)].append(r)
        return {
            k: {"n": len(v), "execution_accuracy": self._rate(v)} for k, v in sorted(groups.items())
        }

    def summary(self) -> dict[str, Any]:
        rs = self.results
        status: dict[str, int] = defaultdict(int)
        for r in rs:
            status[r.status] += 1
        return {
            "backend": self.backend,
            "n_questions": len(rs),
            "execution_accuracy": self._rate(rs),
            "first_attempt_accuracy": self._rate(rs, "first_attempt_correct"),
            "answered_rate": round(1 - status.get("no_sql", 0) / len(rs), 4) if rs else 0.0,
            "schema_retrieval_recall": round(sum(r.retrieval_recall for r in rs) / len(rs), 4)
            if rs
            else 0.0,
            "mean_attempts": round(sum(r.attempts for r in rs) / len(rs), 3) if rs else 0.0,
            "mean_latency_s": round(sum(r.latency_s for r in rs) / len(rs), 3) if rs else 0.0,
            "status_counts": dict(sorted(status.items())),
            "by_category": self.breakdown("category"),
            "by_difficulty": self.breakdown("difficulty"),
        }

    def to_json(self) -> str:
        return json.dumps(
            {"summary": self.summary(), "results": [asdict(r) for r in self.results]}, indent=2
        )

    def to_markdown(self) -> str:
        s = self.summary()
        lines = [
            f"Backend: `{s['backend']}`  |  questions: {s['n_questions']}",
            "",
            f"- Execution accuracy: **{s['execution_accuracy']:.1%}**",
            f"- First-attempt accuracy (no self-correction): {s['first_attempt_accuracy']:.1%}",
            f"- Schema retrieval recall: {s['schema_retrieval_recall']:.1%}",
            f"- Mean attempts per question: {s['mean_attempts']}",
            "",
            "| difficulty | n | execution accuracy |",
            "|---|---|---|",
        ]
        for k, v in s["by_difficulty"].items():
            lines.append(f"| {k} | {v['n']} | {v['execution_accuracy']:.1%} |")
        return "\n".join(lines)


def _grade(
    agent_result: AgentResult, gold_rows: list[tuple[Any, ...]], ordered: bool
) -> tuple[str, bool, bool]:
    attempts = agent_result.attempts
    first_ok = bool(attempts) and results_match(attempts[0].result, gold_rows, ordered)
    if agent_result.ok:
        correct = results_match(agent_result.result, gold_rows, ordered)
        return ("correct" if correct else "wrong_result"), correct, first_ok
    if not attempts:
        return "no_sql", False, False
    return ("blocked" if agent_result.blocked else "error"), False, first_ok


def run_eval(
    agent: Text2SQLAgent,
    db_path: str | Path,
    questions: list[dict[str, str]] | None = None,
    progress: bool = False,
) -> EvalReport:
    """Run every question through ``agent`` and score it against the gold SQL."""
    questions = questions if questions is not None else load_questions()
    gold_con = sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True)
    report = EvalReport(agent.backend.name, len(questions))
    try:
        for i, q in enumerate(questions, 1):
            gold_rows = gold_con.execute(q["gold_sql"]).fetchall()
            ordered = gold_is_ordered(q["gold_sql"])
            res = agent.ask(q["question"])
            status, correct, first_ok = _grade(res, gold_rows, ordered)
            gold_tables = tables_in(q["gold_sql"])
            recall = len(gold_tables & set(res.retrieved_tables)) / len(gold_tables)
            report.results.append(
                QuestionResult(
                    q["id"],
                    q["category"],
                    q["difficulty"],
                    q["question"],
                    q["gold_sql"],
                    res.sql or (res.final.raw_sql if res.final else None),
                    status,
                    correct,
                    first_ok,
                    len(res.attempts),
                    round(recall, 3),
                    round(res.latency_s, 3),
                    res.refusal or "",
                )
            )
            if progress:
                print(
                    f"[{i}/{len(questions)}] {q['id']} {status} ({res.latency_s:.1f}s)", flush=True
                )
    finally:
        gold_con.close()
    return report
