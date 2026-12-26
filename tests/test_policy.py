import pytest

from governed_text2sql import Policy


def test_pii_must_be_allowlisted():
    with pytest.raises(ValueError, match="allowlisted"):
        Policy(allowed_columns={"t": ("a",)}, pii_columns={"t": {"b": "email"}})


def test_unknown_pii_kind_rejected():
    with pytest.raises(ValueError, match="unknown PII"):
        Policy(allowed_columns={"t": ("a",)}, pii_columns={"t": {"a": "ssn"}})


def test_json_round_trip():
    p = Policy(allowed_columns={"t": ("a", "b")}, pii_columns={"t": {"b": "phone"}}, max_rows=7)
    again = Policy.from_dict(p.to_dict())
    assert again.allowed_columns == p.allowed_columns
    assert again.pii_columns == p.pii_columns
    assert again.max_rows == 7
    assert again.allowed_functions == p.allowed_functions


def test_allowed_functions_round_trip_from_json():
    p = Policy.from_dict(
        {
            "allowed_columns": {"t": ["a"]},
            "allowed_functions": ["count", "sum", "rank"],
        }
    )
    assert p.allowed_functions == frozenset({"count", "sum", "rank"})
    assert Policy.from_dict(p.to_dict()).allowed_functions == p.allowed_functions


def test_column_checks_are_case_insensitive():
    p = Policy.from_dict({"allowed_columns": {"Orders": ["Order_ID"]}})
    assert p.column_allowed("ORDERS", "order_id")
    assert not p.column_allowed("orders", "status")
