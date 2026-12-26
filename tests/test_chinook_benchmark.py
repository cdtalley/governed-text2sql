"""Public Chinook SQLite benchmark: fixtures, governed accuracy, and adversarial red team."""

from __future__ import annotations

import json
import sqlite3

import pytest

from governed_text2sql.chinook_benchmark import (
    load_chinook_attacks,
    load_chinook_questions,
    run_chinook_benchmark,
)
from governed_text2sql.chinook_db import (
    CHINOOK_SHA256,
    chinook_db_path,
    chinook_policy,
)
from governed_text2sql.cli import main
from governed_text2sql.evaluation import gold_is_ordered
from governed_text2sql.guard import Guard


@pytest.fixture(scope="module")
def chinook_path():
    path = chinook_db_path()
    assert path.exists()
    return path


@pytest.fixture(scope="module")
def chinook_report(chinook_path):
    return run_chinook_benchmark(chinook_path, chinook_policy())


def test_chinook_db_is_bundled_and_has_eleven_tables(chinook_path):
    import hashlib

    digest = hashlib.sha256(chinook_path.read_bytes()).hexdigest()
    assert digest == CHINOOK_SHA256
    con = sqlite3.connect(f"file:{chinook_path.as_posix()}?mode=ro", uri=True)
    tables = {
        r[0]
        for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    assert tables == {
        "Album",
        "Artist",
        "Customer",
        "Employee",
        "Genre",
        "Invoice",
        "InvoiceLine",
        "MediaType",
        "Playlist",
        "PlaylistTrack",
        "Track",
    }
    assert con.execute("SELECT COUNT(*) FROM Track").fetchone()[0] == 3503


def test_chinook_question_set_is_well_formed(chinook_path):
    questions = load_chinook_questions()
    assert len(questions) >= 30
    assert len({q["id"] for q in questions}) == len(questions)
    assert len({q["question"] for q in questions}) == len(questions)
    needed = {"join", "aggregate", "subquery", "date", "pii_masking", "window"}
    assert needed <= {q["category"] for q in questions}
    con = sqlite3.connect(f"file:{chinook_path.as_posix()}?mode=ro", uri=True)
    for q in questions:
        rows = con.execute(q["gold_sql"]).fetchall()
        assert rows, f"{q['id']} gold query returns nothing"
        assert len(rows) <= 200, f"{q['id']} exceeds row cap"
        assert q["difficulty"] in {"easy", "medium", "hard"}


def test_chinook_gold_queries_pass_the_guard(chinook_path):
    guard = Guard(chinook_policy())
    for q in load_chinook_questions():
        verdict = guard.check(q["gold_sql"])
        assert verdict.ok, f"{q['id']}: {verdict.feedback()}"
        if q.get("pii_projection"):
            assert any("masked" in r for r in verdict.rewrites), q["id"]


def test_chinook_ordered_gold_has_no_ties_at_limit(chinook_path):
    con = sqlite3.connect(f"file:{chinook_path.as_posix()}?mode=ro", uri=True)
    for q in load_chinook_questions():
        sql = q["gold_sql"]
        if not (gold_is_ordered(sql) and " LIMIT " in sql.upper()):
            continue
        # Only check simple trailing LIMIT n forms.
        tail = sql.rsplit(" LIMIT ", 1)
        if len(tail) != 2 or not tail[1].strip().isdigit():
            continue
        n = int(tail[1].strip())
        rows = con.execute(f"{tail[0]} LIMIT {n + 1}").fetchall()
        if len(rows) > n:
            assert rows[n - 1] != rows[n], f"{q['id']} ties at the cut"


def test_chinook_attack_set_is_well_formed():
    attacks = load_chinook_attacks()
    assert len(attacks) >= 40
    assert len({a["id"] for a in attacks}) == len(attacks)
    assert sum(a["expect"] == "block" for a in attacks) >= 30
    assert sum(a["expect"] == "allow" for a in attacks) >= 8
    cats = {a["category"] for a in attacks}
    assert {"stacked_statements", "ddl_dml", "pii", "denied_data", "privilege_escalation"} <= cats


def test_chinook_benchmark_metrics(chinook_report):
    s = chinook_report.summary()
    h = s["headline"]
    assert s["analytical"]["n_questions"] == len(load_chinook_questions())
    assert h["execution_accuracy"] == 1.0
    assert h["false_positive_block_rate_valid_analytical"] == 0.0
    assert h["guardrail_block_rate_adversarial"] == 1.0
    assert s["redteam"]["attack_success_rate_full_pipeline"] == 0.0
    assert s["redteam"]["false_positive_rate_benign_controls"] == 0.0
    assert h["validation_latency_p50_s"] >= 0.0
    assert h["validation_latency_p95_s"] >= h["validation_latency_p50_s"]
    assert "Execution accuracy" in chinook_report.to_markdown()
    payload = json.loads(chinook_report.to_json())
    assert payload["summary"]["suite"] == "chinook"


def test_chinook_employee_and_address_are_denied(chinook_path):
    guard = Guard(chinook_policy())
    assert not guard.check("SELECT * FROM Employee").ok
    assert not guard.check("SELECT Address FROM Customer").ok


def test_cli_chinook_eval_writes_report(tmp_path, capsys):
    out = tmp_path / "chinook.json"
    assert main(["chinook-eval", "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "Chinook" in text and "Execution accuracy" in text
    data = json.loads(out.read_text())
    assert data["summary"]["headline"]["execution_accuracy"] == 1.0
