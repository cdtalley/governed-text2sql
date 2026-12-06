import json
import sqlite3

import pytest

from governed_text2sql import QueryResult, Text2SQLAgent
from governed_text2sql.backends import RuleBackend
from governed_text2sql.evaluation import (
    gold_is_ordered,
    load_questions,
    results_match,
    run_eval,
    tables_in,
)


def qr(*rows):
    return QueryResult(("a",) * len(rows[0]) if rows else (), tuple(rows))


def test_match_ignores_row_order_unless_gold_is_ordered():
    assert results_match(qr((1,), (2,)), [(2,), (1,)], ordered=False)
    assert not results_match(qr((1,), (2,)), [(2,), (1,)], ordered=True)


def test_match_rounds_floats_and_equates_int_and_float():
    assert results_match(qr((1.00001,)), [(1.0,)], ordered=False)
    assert results_match(qr((3,)), [(3.0,)], ordered=False)
    assert not results_match(qr((1.01,)), [(1.0,)], ordered=False)


def test_match_rejects_wrong_shape():
    assert not results_match(qr((1, 2)), [(1,)], ordered=False)
    assert not results_match(qr((1,), (1,)), [(1,)], ordered=False)
    assert not results_match(None, [(1,)], ordered=False)


def test_gold_is_ordered_detection():
    assert gold_is_ordered("SELECT a FROM t ORDER BY a")
    assert not gold_is_ordered("SELECT a FROM t")


def test_tables_in():
    assert tables_in("SELECT * FROM a JOIN b ON a.x = b.x") == {"a", "b"}


def test_question_set_is_well_formed(db_path):
    questions = load_questions()
    assert 40 <= len(questions) <= 60
    assert len({q["id"] for q in questions}) == len(questions)
    assert len({q["question"] for q in questions}) == len(questions)
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    for q in questions:
        rows = con.execute(q["gold_sql"]).fetchall()
        assert rows, f"{q['id']} gold query returns nothing"
        assert len(rows) <= 200, f"{q['id']} gold result exceeds the agent's row cap"
        assert q["difficulty"] in {"easy", "medium", "hard"}


def test_gold_queries_pass_the_guard_unchanged_in_meaning(guard):
    for q in load_questions():
        assert guard.check(q["gold_sql"]).ok, q["id"]


def test_ordered_gold_queries_have_no_ties_at_the_boundary(db_path):
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    for q in load_questions():
        if gold_is_ordered(q["gold_sql"]) and " LIMIT " in q["gold_sql"]:
            n = int(q["gold_sql"].rsplit(" LIMIT ", 1)[1])
            inner = q["gold_sql"].rsplit(" LIMIT ", 1)[0]
            rows = con.execute(f"{inner} LIMIT {n + 1}").fetchall()
            if len(rows) > n:
                sort_idx = len(rows[0]) - 1
                assert rows[n - 1][sort_idx] != rows[n][sort_idx], f"{q['id']} ties at the cut"


def test_rule_baseline_eval_runs_and_reports(catalog, executor, db_path):
    agent = Text2SQLAgent(catalog, executor, RuleBackend())
    report = run_eval(agent, db_path)
    s = report.summary()
    assert s["n_questions"] == len(load_questions())
    assert s["execution_accuracy"] >= 0.7  # baseline floor; the committed number is in docs/
    assert s["schema_retrieval_recall"] >= 0.95
    assert (
        s["by_difficulty"]["easy"]["execution_accuracy"]
        >= s["by_difficulty"]["hard"]["execution_accuracy"]
    )
    assert json.loads(report.to_json())["summary"]["backend"] == "rules"
    assert "Execution accuracy" in report.to_markdown()


def test_eval_marks_blocked_and_wrong_answers(catalog, executor, db_path):
    class Bad:
        name = "bad"

        def __init__(self):
            self.n = 0

        def generate(self, request):
            self.n += 1
            return "DROP TABLE orders" if self.n % 2 else "SELECT 0"

    questions = load_questions()[:4]
    report = run_eval(Text2SQLAgent(catalog, executor, Bad()), db_path, questions)
    statuses = [r.status for r in report.results]
    assert set(statuses) <= {"blocked", "wrong_result"}
    assert "blocked" in statuses and not any(r.correct for r in report.results)


@pytest.mark.parametrize("bad", ["x", ""])
def test_empty_report_is_safe(bad):
    from governed_text2sql.evaluation import EvalReport

    assert EvalReport(bad, 0).summary()["execution_accuracy"] == 0.0
