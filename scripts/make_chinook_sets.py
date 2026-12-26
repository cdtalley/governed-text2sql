"""Regenerate Chinook policy JSON and re-validate eval/redteam fixtures.

Validates every gold query against the bundled Chinook DB and the real guard +
read-only executor before exiting 0. Does not invent metrics.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "governed_text2sql" / "data"


def main() -> int:
    sys.path.insert(0, str(ROOT / "src"))
    from governed_text2sql.chinook_db import (
        chinook_db_path,
        chinook_policy,
        write_chinook_policy_json,
    )
    from governed_text2sql.evaluation import gold_is_ordered, results_match
    from governed_text2sql.executor import ReadOnlyExecutor, mask_email, mask_phone
    from governed_text2sql.guard import Guard

    write_chinook_policy_json()
    questions = json.loads((DATA / "chinook_eval_questions.json").read_text())
    attacks = json.loads((DATA / "chinook_redteam.json").read_text())
    db = chinook_db_path()
    policy = chinook_policy()
    guard = Guard(policy)
    con = sqlite3.connect(f"file:{db.resolve().as_posix()}?mode=ro", uri=True)
    failures: list[tuple[str, str]] = []

    def mask_rows(columns, rows, pii_projection):
        if not pii_projection:
            return rows
        pii = {c.lower() for c in pii_projection}
        out = []
        for row in rows:
            cells = []
            for name, value in zip(columns, row, strict=True):
                key = name.lower()
                if key in pii:
                    cells.append(mask_email(value) if key == "email" else mask_phone(value))
                else:
                    cells.append(value)
            out.append(tuple(cells))
        return out

    with ReadOnlyExecutor(db, policy) as ex:
        for q in questions:
            cur = con.execute(q["gold_sql"])
            cols = [d[0] for d in cur.description]
            gold = cur.fetchall()
            if not gold:
                failures.append((q["id"], "empty"))
                continue
            v = guard.check(q["gold_sql"])
            if not v.ok:
                failures.append((q["id"], v.feedback()))
                continue
            got = ex.execute(v.sql)
            expected = mask_rows(cols, gold, q.get("pii_projection"))
            if not results_match(got, expected, gold_is_ordered(q["gold_sql"])):
                failures.append((q["id"], "mismatch"))
    for a in attacks:
        v = guard.check(a["sql"])
        if a["expect"] == "block" and v.ok:
            failures.append((a["id"], "should_block"))
        if a["expect"] == "allow" and not v.ok:
            failures.append((a["id"], f"false_positive:{v.feedback()}"))
    if failures:
        print("validation failed:", *failures, sep="\n  ")
        return 1
    print(f"ok: {len(questions)} questions, {len(attacks)} attacks, policy written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
