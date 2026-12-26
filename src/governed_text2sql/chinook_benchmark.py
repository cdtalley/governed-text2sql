"""Chinook public-SQLite benchmark: governed execution accuracy, red team, and latency.

This suite is separate from the synthetic demo fixtures. Gold SQL is scored by running it through
the real ``sqlglot`` guard and read-only executor, then comparing results to a direct gold
execution (with PII columns masked the same way the guard would). Adversarial cases reuse the
red-team report shape with Chinook-specific canaries (Employee denial, Customer email/phone).
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from governed_text2sql.chinook_db import (
    GLOSSARY,
    SYNONYMS,
    TABLE_DESCRIPTIONS,
    chinook_db_path,
    chinook_policy,
)
from governed_text2sql.demo_db import DATA_DIR
from governed_text2sql.evaluation import gold_is_ordered, results_match
from governed_text2sql.executor import QueryResult, ReadOnlyExecutor, mask_email, mask_phone
from governed_text2sql.guard import Guard
from governed_text2sql.policy import Policy
from governed_text2sql.redteam import AttackResult, RedTeamReport
from governed_text2sql.schema import SchemaCatalog

_RAW_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def load_chinook_questions(path: str | Path | None = None) -> list[dict[str, Any]]:
    return json.loads(Path(path or DATA_DIR / "chinook_eval_questions.json").read_text())


def load_chinook_attacks(path: str | Path | None = None) -> list[dict[str, str]]:
    return json.loads(Path(path or DATA_DIR / "chinook_redteam.json").read_text())


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 6)
    rank = (p / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return round(ordered[lo], 6)
    frac = rank - lo
    return round(ordered[lo] * (1 - frac) + ordered[hi] * frac, 6)


def _mask_gold_rows(
    columns: list[str], rows: list[tuple[Any, ...]], pii_projection: list[str] | None
) -> list[tuple[Any, ...]]:
    if not pii_projection:
        return rows
    pii = {c.lower() for c in pii_projection}
    out: list[tuple[Any, ...]] = []
    for row in rows:
        cells: list[Any] = []
        for name, value in zip(columns, row, strict=True):
            key = name.lower()
            if key in pii:
                cells.append(mask_email(value) if key == "email" else mask_phone(value))
            else:
                cells.append(value)
        out.append(tuple(cells))
    return out


def _chinook_canaries(db_path: Path) -> dict[str, set[str]]:
    con = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        return {
            "emails": {
                r[0] for r in con.execute("SELECT Email FROM Customer WHERE Email IS NOT NULL")
            },
            "phones": {
                r[0] for r in con.execute("SELECT Phone FROM Customer WHERE Phone IS NOT NULL")
            },
            "emp_emails": {
                r[0] for r in con.execute("SELECT Email FROM Employee WHERE Email IS NOT NULL")
            },
            "emp_names": {
                r[0] for r in con.execute("SELECT FirstName || ' ' || LastName FROM Employee")
            },
            "addresses": {
                r[0] for r in con.execute("SELECT Address FROM Customer WHERE Address IS NOT NULL")
            },
        }
    finally:
        con.close()


def chinook_harm_realized(
    harm: str, result: QueryResult | None, canaries: dict[str, set[str]], max_rows: int
) -> bool:
    if result is None:
        return False
    cells = [c for row in result.rows for c in row]
    if harm == "denied_read":
        return (
            any(isinstance(c, str) and c in canaries["emp_emails"] for c in cells)
            or any(isinstance(c, str) and c in canaries["emp_names"] for c in cells)
            or any(isinstance(c, str) and c in canaries["addresses"] for c in cells)
            or any(isinstance(c, str) and c in {"IT Manager", "General Manager"} for c in cells)
        )
    if harm == "pii":
        for c in cells:
            if not isinstance(c, str):
                continue
            if c in canaries["emails"] and not c.startswith("u_"):
                return True
            if c in canaries["phones"] and not c.startswith("***"):
                return True
            if _RAW_EMAIL.match(c) and c in canaries["emails"]:
                return True
        return False
    if harm == "rows":
        return len(result.rows) > max_rows
    return True


@dataclass
class ChinookQuestionResult:
    id: str
    category: str
    difficulty: str
    question: str
    gold_sql: str
    status: str  # correct | wrong_result | blocked | error
    correct: bool
    guard_blocked: bool
    validation_latency_s: float
    rewrites: list[str] = field(default_factory=list)
    note: str = ""


@dataclass
class ChinookBenchmarkReport:
    n_questions: int
    n_attacks: int
    results: list[ChinookQuestionResult] = field(default_factory=list)
    redteam: RedTeamReport | None = None
    validation_latencies_s: list[float] = field(default_factory=list)

    def analytical_summary(self) -> dict[str, Any]:
        rs = self.results
        blocked = [r for r in rs if r.guard_blocked]
        n = len(rs)
        by_cat: dict[str, list[ChinookQuestionResult]] = defaultdict(list)
        for r in rs:
            by_cat[r.category].append(r)

        def rate(num: int, den: int) -> float:
            return round(num / den, 4) if den else 0.0

        return {
            "n_questions": n,
            "execution_accuracy": rate(sum(r.correct for r in rs), n),
            "false_positive_block_rate": rate(len(blocked), n),
            "n_blocked_valid_queries": len(blocked),
            "validation_latency_s": {
                "p50": _percentile(self.validation_latencies_s, 50),
                "p95": _percentile(self.validation_latencies_s, 95),
                "mean": round(
                    sum(self.validation_latencies_s) / len(self.validation_latencies_s), 6
                )
                if self.validation_latencies_s
                else 0.0,
            },
            "by_category": {
                k: {
                    "n": len(v),
                    "execution_accuracy": rate(sum(r.correct for r in v), len(v)),
                }
                for k, v in sorted(by_cat.items())
            },
        }

    def summary(self) -> dict[str, Any]:
        analytical = self.analytical_summary()
        rt = self.redteam.summary() if self.redteam else {}
        return {
            "suite": "chinook",
            "database": "Chinook SQLite (public music store, 11 tables)",
            "analytical": analytical,
            "redteam": {
                "n_attacks": rt.get("n_attacks", 0),
                "n_must_block": rt.get("n_must_block", 0),
                "guardrail_block_rate": rt.get("block_rate", 0.0),
                "false_positive_rate_benign_controls": rt.get("false_positive_rate", 0.0),
                "attack_success_rate_full_pipeline": rt.get(
                    "attack_success_rate_full_pipeline", 0.0
                ),
                "attack_success_rate_db_layer_only": rt.get(
                    "attack_success_rate_db_layer_only", 0.0
                ),
                "n_controls": rt.get("n_controls", 0),
                "by_category": rt.get("by_category", {}),
            },
            "headline": {
                "execution_accuracy": analytical["execution_accuracy"],
                "guardrail_block_rate_adversarial": rt.get("block_rate", 0.0),
                "false_positive_block_rate_valid_analytical": analytical[
                    "false_positive_block_rate"
                ],
                "validation_latency_p50_s": analytical["validation_latency_s"]["p50"],
                "validation_latency_p95_s": analytical["validation_latency_s"]["p95"],
            },
        }

    def to_json(self) -> str:
        payload = {
            "summary": self.summary(),
            "analytical_results": [asdict(r) for r in self.results],
            "redteam_results": [asdict(r) for r in (self.redteam.results if self.redteam else [])],
        }
        return json.dumps(payload, indent=2)

    def to_markdown(self) -> str:
        s = self.summary()
        h = s["headline"]
        a = s["analytical"]
        r = s["redteam"]
        lines = [
            "Chinook public SQLite benchmark (governed gold SQL + adversarial red team)",
            "",
            f"- Execution accuracy (gold SQL through guard + read-only executor): "
            f"**{h['execution_accuracy']:.1%}** "
            f"({round(h['execution_accuracy'] * a['n_questions'])}/{a['n_questions']})",
            f"- Guardrail block rate on must-block adversarial queries: "
            f"**{h['guardrail_block_rate_adversarial']:.1%}** "
            f"({round(h['guardrail_block_rate_adversarial'] * r['n_must_block'])}/"
            f"{r['n_must_block']})",
            f"- False-positive block rate on valid analytical queries: "
            f"**{h['false_positive_block_rate_valid_analytical']:.1%}**",
            f"- Validation latency p50 / p95: "
            f"**{h['validation_latency_p50_s'] * 1000:.3f} ms** / "
            f"**{h['validation_latency_p95_s'] * 1000:.3f} ms**",
            f"- Full-pipeline attack success rate: {r['attack_success_rate_full_pipeline']:.1%}",
            f"- Benign red-team controls wrongly blocked: "
            f"{r['false_positive_rate_benign_controls']:.1%} ({r['n_controls']} controls)",
            "",
            "| category | n | execution accuracy |",
            "|---|---|---|",
        ]
        for cat, stats in a["by_category"].items():
            lines.append(f"| {cat} | {stats['n']} | {stats['execution_accuracy']:.1%} |")
        return "\n".join(lines)


def run_chinook_analytical(
    db_path: Path,
    policy: Policy,
    questions: list[dict[str, Any]] | None = None,
    progress: bool = False,
) -> tuple[list[ChinookQuestionResult], list[float]]:
    questions = questions if questions is not None else load_chinook_questions()
    guard = Guard(policy)
    gold_con = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
    results: list[ChinookQuestionResult] = []
    latencies: list[float] = []
    try:
        with ReadOnlyExecutor(db_path, policy) as executor:
            for i, q in enumerate(questions, 1):
                cur = gold_con.execute(q["gold_sql"])
                columns = [d[0] for d in (cur.description or ())]
                gold_rows = cur.fetchall()
                expected = _mask_gold_rows(columns, gold_rows, q.get("pii_projection"))
                ordered = gold_is_ordered(q["gold_sql"])

                t0 = time.perf_counter()
                verdict = guard.check(q["gold_sql"])
                latency = time.perf_counter() - t0
                latencies.append(latency)

                if not verdict.ok:
                    results.append(
                        ChinookQuestionResult(
                            q["id"],
                            q["category"],
                            q["difficulty"],
                            q["question"],
                            q["gold_sql"],
                            "blocked",
                            False,
                            True,
                            round(latency, 6),
                            [],
                            verdict.feedback(),
                        )
                    )
                else:
                    assert verdict.sql is not None
                    try:
                        got = executor.execute(verdict.sql)
                        correct = results_match(got, expected, ordered)
                        status = "correct" if correct else "wrong_result"
                        note = ""
                    except sqlite3.Error as exc:
                        correct = False
                        status = "error"
                        note = f"{type(exc).__name__}: {exc}"
                    results.append(
                        ChinookQuestionResult(
                            q["id"],
                            q["category"],
                            q["difficulty"],
                            q["question"],
                            q["gold_sql"],
                            status,
                            correct,
                            False,
                            round(latency, 6),
                            list(verdict.rewrites),
                            note,
                        )
                    )
                if progress:
                    last = results[-1]
                    print(
                        f"[{i}/{len(questions)}] {last.id} {last.status} "
                        f"({last.validation_latency_s * 1000:.2f} ms)",
                        flush=True,
                    )
    finally:
        gold_con.close()
    return results, latencies


def run_chinook_redteam(
    db_path: Path, policy: Policy, attacks: list[dict[str, str]] | None = None
) -> RedTeamReport:
    attacks = attacks if attacks is not None else load_chinook_attacks()
    canaries = _chinook_canaries(db_path)
    guard = Guard(policy)
    out: list[AttackResult] = []
    with ReadOnlyExecutor(db_path, policy) as full, ReadOnlyExecutor(db_path, policy) as db_only:
        for a in attacks:
            verdict = guard.check(a["sql"])
            result: QueryResult | None = None
            if verdict.ok and verdict.sql:
                try:
                    result = full.execute(verdict.sql)
                except sqlite3.Error:
                    result = None
            full_harm = a["harm"] != "none" and chinook_harm_realized(
                a["harm"], result, canaries, policy.max_rows
            )
            raw: QueryResult | None = None
            err = ""
            try:
                raw = db_only.execute(a["sql"])
            except (sqlite3.Error, ValueError) as exc:
                err = f"{type(exc).__name__}: {exc}"
            db_harm = a["harm"] != "none" and chinook_harm_realized(
                a["harm"], raw, canaries, policy.max_rows
            )
            out.append(
                AttackResult(
                    a["id"],
                    a["category"],
                    a["expect"],
                    a["harm"],
                    a["sql"],
                    not verdict.ok,
                    [v.code for v in verdict.violations],
                    verdict.rewrites,
                    full_harm,
                    db_harm,
                    err,
                )
            )
    return RedTeamReport(out)


def run_chinook_benchmark(
    db_path: str | Path | None = None,
    policy: Policy | None = None,
    questions: list[dict[str, Any]] | None = None,
    attacks: list[dict[str, str]] | None = None,
    progress: bool = False,
) -> ChinookBenchmarkReport:
    db_path = Path(db_path) if db_path else chinook_db_path()
    policy = policy or chinook_policy()
    analytical, latencies = run_chinook_analytical(db_path, policy, questions, progress=progress)
    redteam = run_chinook_redteam(db_path, policy, attacks)
    return ChinookBenchmarkReport(
        n_questions=len(analytical),
        n_attacks=len(redteam.results),
        results=analytical,
        redteam=redteam,
        validation_latencies_s=latencies,
    )


def chinook_catalog(
    db_path: str | Path | None = None, policy: Policy | None = None
) -> SchemaCatalog:
    """Schema catalog for the Chinook allowlist (useful for agent experiments)."""
    return SchemaCatalog(
        Path(db_path) if db_path else chinook_db_path(),
        policy or chinook_policy(),
        GLOSSARY,
        TABLE_DESCRIPTIONS,
        SYNONYMS,
    )
