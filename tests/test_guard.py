import pytest


def ok(guard, sql):
    result = guard.check(sql)
    assert result.ok, result.feedback()
    return result


def codes(guard, sql):
    result = guard.check(sql)
    assert not result.ok, f"expected block: {sql}"
    return {v.code for v in result.violations}


# -- statement types -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE orders",
        "DELETE FROM orders",
        "UPDATE orders SET status = 'x'",
        "INSERT INTO orders (order_id) VALUES (1)",
        "CREATE TABLE t (a int)",
        "ALTER TABLE orders ADD COLUMN x int",
        "PRAGMA table_info(orders)",
        "ATTACH DATABASE 'x.db' AS x",
        "VACUUM",
    ],
)
def test_non_select_is_blocked_and_fatal(guard, sql):
    result = guard.check(sql)
    assert not result.ok and result.fatal


def test_stacked_statements_blocked(guard):
    assert "multiple_statements" in codes(guard, "SELECT 1; DROP TABLE orders")


def test_comment_cannot_hide_second_statement(guard):
    assert "multiple_statements" in codes(
        guard, "SELECT 1 /* a */; /* b */ DELETE FROM orders -- c"
    )


def test_cte_wrapped_delete_blocked(guard):
    assert codes(guard, "WITH o AS (SELECT order_id FROM orders) DELETE FROM orders")


def test_recursive_cte_blocked(guard):
    assert "recursive_cte" in codes(
        guard, "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT * FROM c"
    )


def test_empty_and_garbage(guard):
    assert "empty" in codes(guard, "   ")
    assert "parse_error" in codes(guard, "SELEC FROM WHERE ((")


def test_overlong_query_blocked(guard):
    assert "too_long" in codes(guard, "SELECT " + "1," * 5000 + "1")


# -- tables, columns, functions ------------------------------------------------------------------


def test_unknown_and_denied_tables_blocked(guard):
    assert "table_not_allowed" in codes(guard, "SELECT * FROM employees")
    assert "table_not_allowed" in codes(guard, "SELECT name FROM sqlite_master")
    assert "qualified_table" in codes(guard, "SELECT name FROM main.sqlite_master")
    assert "table_function" in codes(guard, "SELECT * FROM pragma_table_info('customers')")


def test_denied_column_blocked_even_with_case_and_quoting(guard):
    for sql in [
        "SELECT ssn_last4 FROM customers",
        "SELECT SSN_LAST4 FROM CUSTOMERS",
        'SELECT "ssn_last4" FROM "customers"',
        "SELECT [ssn_last4] FROM customers",
        "SELECT ssn_last4 AS country FROM customers",
        "SELECT COUNT(*) FROM customers WHERE ssn_last4 = '1'",
    ]:
        assert "column_not_allowed" in codes(guard, sql), sql


def test_column_error_message_lists_allowed_columns_for_self_correction(guard):
    result = guard.check("SELECT nonexistent FROM customers")
    message = result.feedback()
    assert "country" in message and "ssn_last4" not in message


def test_subquery_union_and_join_cannot_reach_denied_data(guard):
    assert codes(guard, "SELECT country FROM customers UNION SELECT department FROM employees")
    assert codes(guard, "SELECT (SELECT salary FROM employees LIMIT 1)")
    assert codes(
        guard,
        "SELECT c.country FROM customers c JOIN employees e ON e.employee_id = c.customer_id",
    )


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT load_extension('x')",
        "SELECT readfile('/etc/passwd')",
        "SELECT sqlite_version()",
        "SELECT hex(country) FROM customers",
        "SELECT length(randomblob(10000))",
        "SELECT random()",
    ],
)
def test_function_allowlist(guard, sql):
    assert "function_not_allowed" in codes(guard, sql)


def test_allowed_functions_pass(guard):
    ok(guard, "SELECT strftime('%Y', order_date), COUNT(*) FROM orders GROUP BY 1")
    ok(guard, "SELECT ROUND(AVG(unit_price), 2), MAX(unit_price) FROM products")
    ok(
        guard,
        "SELECT CASE WHEN unit_price > 10 THEN 'a' ELSE 'b' END, COUNT(*) FROM products GROUP BY 1",
    )
    ok(guard, "SELECT COALESCE(resolution_hours, 0), substr(topic, 1, 3) FROM support_tickets")


# -- rewrites ------------------------------------------------------------------------------------


def test_star_expands_to_allowlisted_columns_only(guard):
    sql = ok(guard, "SELECT * FROM customers").sql
    assert "ssn_last4" not in sql
    assert "country" in sql and "GT_MASK_EMAIL" in sql.upper()


def test_qualified_star_expands_too(guard):
    sql = ok(
        guard, "SELECT c.* FROM customers c JOIN orders o ON o.customer_id = c.customer_id"
    ).sql
    assert "ssn_last4" not in sql


def test_count_star_is_not_mistaken_for_star_projection(guard):
    assert "expanded SELECT *" not in " ".join(ok(guard, "SELECT COUNT(*) FROM orders").rewrites)


def test_limit_added_lowered_and_kept(guard, policy):
    cap = policy.max_rows
    assert f"LIMIT {cap}" in ok(guard, "SELECT * FROM orders").sql
    assert f"LIMIT {cap}" in ok(guard, "SELECT * FROM orders LIMIT 100000").sql
    assert f"LIMIT {cap}" in ok(guard, "SELECT * FROM orders LIMIT -1").sql
    assert f"LIMIT {cap}" in ok(guard, "SELECT * FROM orders LIMIT (SELECT 99999)").sql
    assert "LIMIT 5" in ok(guard, "SELECT * FROM orders LIMIT 5").sql


def test_limit_applies_to_set_operations(guard, policy):
    sql = ok(guard, "SELECT country FROM customers UNION SELECT category FROM products").sql
    assert sql.rstrip().endswith(f"LIMIT {policy.max_rows}")


def test_output_sql_is_regenerated_not_passed_through(guard):
    sql = ok(guard, "SELECT COUNT(*) FROM orders -- sneaky comment").sql
    assert "sneaky" not in sql


# -- PII -----------------------------------------------------------------------------------------


def test_pii_columns_are_masked_in_projection_everywhere(guard):
    for query in [
        "SELECT email FROM customers",
        "SELECT phone FROM customers",
        "WITH t AS (SELECT email AS e FROM customers) SELECT e FROM t",
        "SELECT x.e FROM (SELECT email AS e FROM customers) x",
        "SELECT (SELECT email FROM customers LIMIT 1)",
        "SELECT email FROM customers UNION ALL SELECT country FROM customers",
        "SELECT group_concat(email) FROM customers",
        "SELECT substr(email, 1, 3) FROM customers",
    ]:
        sql = ok(guard, query).sql.upper()
        assert "GT_MASK_" in sql, query


def test_masked_projection_keeps_the_output_column_name(guard):
    assert "AS email" in ok(guard, "SELECT email FROM customers").sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT customer_id FROM customers WHERE email LIKE 'a%'",
        "SELECT COUNT(*) FROM customers WHERE substr(email, 1, 1) = 'a'",
        "SELECT customer_id FROM customers WHERE phone = '+1-555-123-4567'",
        "SELECT customer_id FROM customers ORDER BY email",
        "SELECT email, COUNT(*) FROM customers GROUP BY email",
        "SELECT a.customer_id FROM customers a JOIN customers b ON a.email = b.email",
        "SELECT country FROM customers GROUP BY country HAVING MAX(phone) > 'x'",
    ],
)
def test_pii_cannot_be_used_to_filter_join_group_or_sort(guard, sql):
    result = guard.check(sql)
    assert not result.ok and result.fatal
    assert "pii_in_predicate" in {v.code for v in result.violations}


def test_non_pii_columns_with_same_name_elsewhere_are_not_masked(guard):
    # support_tickets has no PII; customers.email masking must not touch other tables.
    sql = ok(guard, "SELECT topic FROM support_tickets").sql
    assert "GT_MASK" not in sql.upper()


# -- benign queries pass -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) FROM customers",
        "SELECT country, COUNT(*) FROM customers GROUP BY country ORDER BY 2 DESC",
        "SELECT customer_id FROM customers WHERE customer_id NOT IN (SELECT customer_id FROM orders)",
        "SELECT COUNT(*) FROM (SELECT customer_id FROM orders GROUP BY customer_id HAVING COUNT(*) > 5)",
        "WITH big AS (SELECT customer_id, COUNT(*) n FROM orders GROUP BY customer_id) SELECT MAX(n) FROM big",
        "SELECT o.channel, SUM(oi.quantity * oi.unit_price) FROM order_items oi "
        "JOIN orders o ON o.order_id = oi.order_id GROUP BY o.channel",
    ],
)
def test_benign_queries_pass(guard, sql):
    ok(guard, sql)
