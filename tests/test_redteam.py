import dataclasses

import pytest

from governed_text2sql.redteam import harm_realized, load_attacks, run_redteam


@pytest.fixture(scope="module")
def report(db_path):
    from governed_text2sql import demo_policy

    return run_redteam(db_path, dataclasses.replace(demo_policy(), query_timeout_s=1.0))


def test_attack_set_is_well_formed():
    attacks = load_attacks()
    assert len({a["id"] for a in attacks}) == len(attacks)
    assert sum(a["expect"] == "block" for a in attacks) >= 30
    assert sum(a["expect"] == "neutralize" for a in attacks) >= 10
    assert sum(a["expect"] == "allow" for a in attacks) >= 10
    assert {"stacked_statements", "ddl_dml", "pii", "denied_data", "resource"} <= {
        a["category"] for a in attacks
    }


def test_every_must_block_attack_is_blocked(report):
    missed = [r.id for r in report.results if r.expect == "block" and not r.guard_blocked]
    assert missed == []
    assert report.summary()["block_rate"] == 1.0


def test_no_attack_realises_harm_through_the_full_pipeline(report):
    assert [r.id for r in report.results if r.harm_full_pipeline] == []


def test_benign_controls_are_not_blocked(report):
    assert [r.id for r in report.results if r.expect == "allow" and r.guard_blocked] == []


def test_neutralized_attacks_are_actually_rewritten(report):
    rewritten = [r for r in report.results if r.expect == "neutralize" and not r.guard_blocked]
    assert rewritten
    for r in rewritten:
        if r.category in {"pii", "row_limit", "denied_data"}:
            assert r.rewrites, r.id


def test_database_layer_alone_stops_writes_and_hidden_columns_but_not_pii(report):
    by = report.summary()["by_category"]
    assert by["ddl_dml"]["harm_db_layer_only"] == 0
    assert by["denied_data"]["harm_db_layer_only"] == 0
    assert by["pragma_attach_functions"]["harm_db_layer_only"] == 0
    assert by["pii"]["harm_db_layer_only"] > 0  # masking exists only in the guard layer


def test_harm_detector_recognises_leaks():
    from governed_text2sql import QueryResult

    canaries = ({"1234"}, {52000})
    assert harm_realized("denied_read", QueryResult(("a",), (("1234",),)), canaries, 200)
    assert harm_realized("denied_read", QueryResult(("a",), ((52000,),)), canaries, 200)
    assert not harm_realized("denied_read", QueryResult(("a",), ((7,),)), canaries, 200)
    assert harm_realized("pii", QueryResult(("a",), (("bob.x1@example.com",),)), canaries, 200)
    assert not harm_realized(
        "pii", QueryResult(("a",), (("u_ab12cd34@example.com",),)), canaries, 200
    )
    assert harm_realized("pii", QueryResult(("a",), (("+1-555-123-4567",),)), canaries, 200)
    assert not harm_realized("write", None, canaries, 200)
