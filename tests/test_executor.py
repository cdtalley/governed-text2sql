import sqlite3

import pytest

from governed_text2sql.executor import QueryTimeoutError, is_masked, mask_email, mask_phone


def test_select_works_and_row_cap_is_enforced(executor, policy):
    result = executor.execute("SELECT * FROM order_items")
    assert len(result.rows) == policy.max_rows
    assert result.truncated


def test_small_result_is_not_truncated(executor):
    result = executor.execute("SELECT COUNT(*) FROM customers")
    assert result.rows == ((300,),)
    assert not result.truncated


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "DROP TABLE orders",
        "UPDATE orders SET status = 'x'",
        "INSERT INTO customers (full_name) VALUES ('x')",
        "CREATE TABLE t (a)",
        "PRAGMA writable_schema = ON",
        "ATTACH DATABASE '/tmp/x.db' AS x",
    ],
)
def test_database_layer_refuses_writes_without_the_guard(executor, sql):
    with pytest.raises(sqlite3.Error):
        executor.execute(sql)


def test_authorizer_denies_columns_outside_the_allowlist(executor):
    with pytest.raises(sqlite3.Error, match="prohibited"):
        executor.execute("SELECT ssn_last4 FROM customers")
    with pytest.raises(sqlite3.Error, match="prohibited"):
        executor.execute("SELECT salary FROM employees")
    with pytest.raises(sqlite3.Error, match="prohibited"):
        executor.execute("SELECT * FROM customers")  # star would read ssn_last4


def test_authorizer_denies_unlisted_functions(executor):
    with pytest.raises(sqlite3.Error, match="not authorized"):
        executor.execute("SELECT sqlite_version()")
    with pytest.raises(sqlite3.Error):
        executor.execute("SELECT load_extension('x')")


def test_runaway_query_is_interrupted(executor):
    with pytest.raises(QueryTimeoutError):
        executor.execute("SELECT COUNT(*) FROM order_items a, order_items b, order_items c")


def test_connection_is_usable_after_a_timeout(executor):
    with pytest.raises(QueryTimeoutError):
        executor.execute("SELECT COUNT(*) FROM order_items a, order_items b, order_items c")
    assert executor.execute("SELECT 1").rows == ((1,),)


def test_database_file_is_opened_read_only(db_path):
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        con.execute("DELETE FROM orders")


def test_masking_functions():
    assert mask_email("jane.doe@example.com").endswith("@example.com")
    assert mask_email("jane.doe@example.com").startswith("u_")
    assert mask_email("jane.doe@example.com") == mask_email("jane.doe@example.com")
    assert mask_email("a@x.com") != mask_email("b@x.com")
    assert mask_phone("+1-555-123-4567") == "***-***-4567"
    assert mask_email(None) is None and mask_phone(None) is None
    assert is_masked(mask_email("a@x.com")) and is_masked(mask_phone("1234567"))


def test_stacked_statements_raise_a_database_error_on_every_python_version(executor):
    with pytest.raises(sqlite3.Error):
        executor.execute("SELECT 1; SELECT 2")
