def test_only_allowlisted_columns_are_visible(catalog):
    customers = catalog.tables["customers"]
    names = {c.name for c in customers.columns}
    assert "ssn_last4" not in names
    assert "employees" not in catalog.tables
    assert {"email", "phone", "country"} <= names


def test_pii_columns_are_flagged_and_never_sampled(catalog):
    rendered = catalog.retrieve("show customer emails").render()
    email = catalog.tables["customers"].column("email")
    assert email is not None and email.pii_kind == "email"
    assert not email.values and not email.samples
    assert "@example.com" not in rendered
    assert "+1-555" not in rendered


def test_categorical_values_are_listed_for_grounding(catalog):
    status = catalog.tables["orders"].column("status")
    assert status is not None
    assert {"Delivered", "Cancelled", "Shipped"} <= set(status.values)


def test_retrieval_picks_relevant_tables(catalog):
    assert catalog.retrieve("How many customers are in Germany?").table_names == ["customers"]
    assert catalog.retrieve("How many tickets about Billing were created in 2025?").table_names == [
        "support_tickets"
    ]
    revenue = catalog.retrieve("What is the total revenue by product category?").table_names
    assert {"order_items", "orders", "products"} <= set(revenue)


def test_retrieval_adds_join_path_between_tables(catalog):
    names = catalog.retrieve("How many tickets were opened by customers in Japan?").table_names
    assert {"support_tickets", "customers"} <= set(names)
    schema = catalog.retrieve("How many tickets were opened by customers in Japan?")
    assert ("support_tickets", "customer_id", "customers", "customer_id") in schema.joins


def test_value_match_pulls_in_the_table_that_owns_the_value(catalog):
    # "Enterprise" only exists in customers.segment
    assert "customers" in catalog.retrieve("total revenue from Enterprise accounts").table_names


def test_glossary_term_is_attached_when_mentioned(catalog):
    schema = catalog.retrieve("What is the total revenue?")
    assert "revenue" in schema.glossary and "Cancelled" in schema.glossary["revenue"]
    assert catalog.retrieve("How many customers are there?").glossary == {}
    assert "units sold" in catalog.retrieve("How many units have been sold in total?").glossary


def test_unrelated_question_falls_back_to_the_whole_schema(catalog):
    assert set(catalog.retrieve("zzz qqq").table_names) == set(catalog.tables)


def test_render_includes_foreign_keys_and_samples(catalog):
    text = catalog.retrieve("orders by channel for customers").render()
    assert "references customers(customer_id)" in text
    assert "'Web'" in text
    assert "JOINS:" in text
