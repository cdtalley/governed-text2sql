import sqlite3

from governed_text2sql import build_demo_db
from governed_text2sql.cli import main


def dump(path):
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    return list(con.iterdump())


def test_bundled_db_is_the_deterministic_build(tmp_path, db_path):
    rebuilt = build_demo_db(tmp_path / "again.db")
    assert dump(rebuilt) == dump(db_path)


def test_demo_db_has_pii_and_off_limits_data(db_path):
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    assert con.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 300
    assert con.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == 25
    email = con.execute("SELECT email FROM customers LIMIT 1").fetchone()[0]
    assert "@example.com" in email


def test_cli_ask(capsys):
    assert main(["ask", "How many customers are in Germany?"]) == 0
    out = capsys.readouterr().out
    assert "41" in out and "guard rewrites" in out


def test_cli_ask_declined_returns_nonzero(capsys):
    assert main(["ask", "Which customers have never placed an order?"]) == 1
    assert "no answer" in capsys.readouterr().out


def test_cli_schema(capsys):
    assert main(["schema", "How many orders were cancelled?"]) == 0
    assert "TABLE orders" in capsys.readouterr().out


def test_cli_eval_and_redteam_write_reports(tmp_path, capsys):
    out = tmp_path / "eval.json"
    assert main(["eval", "--backend", "rules", "--limit", "10", "--out", str(out)]) == 0
    assert out.exists()
    out2 = tmp_path / "rt.json"
    assert main(["redteam", "--out", str(out2)]) == 0
    assert "block rate" in capsys.readouterr().out


def test_cli_bring_your_own_policy(tmp_path, capsys, db_path):
    import json

    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"allowed_columns": {"orders": ["order_id", "status"]}}))
    assert main(["ask", "How many orders were cancelled?", "--policy", str(policy)]) == 0
    assert "COUNT(*)" in capsys.readouterr().out
    # a table outside the custom policy does not exist for the agent
    assert main(["schema", "customers", "--policy", str(policy)]) == 0
    assert "customers" not in capsys.readouterr().out.replace("references customers", "")


def test_quickstart_example_runs(capsys):
    import runpy
    from pathlib import Path

    runpy.run_path(
        str(Path(__file__).parents[1] / "examples" / "quickstart.py"), run_name="__main__"
    )
    out = capsys.readouterr().out
    assert "ran:" in out and "rows:" in out
