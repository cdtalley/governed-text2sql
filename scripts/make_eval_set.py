"""Writes src/governed_text2sql/data/eval_questions.json from the hand-written pairs below.

The question/gold-SQL pairs are authored by hand. This script only validates that every gold query
runs on the demo DB and does not return an empty result, then serialises them.
"""

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "governed_text2sql" / "data"

REV = "SUM(oi.quantity * oi.unit_price)"
REV_JOIN = "FROM order_items oi JOIN orders o ON o.order_id = oi.order_id"
NC = "o.status <> 'Cancelled'"

# (category, difficulty, question, gold SQL)
PAIRS = [
    # --- counts -------------------------------------------------------------------------------
    ("count", "easy", "How many customers are there?", "SELECT COUNT(*) FROM customers"),
    ("count", "easy", "How many products do we sell?", "SELECT COUNT(*) FROM products"),
    ("count", "easy", "How many orders have been placed?", "SELECT COUNT(*) FROM orders"),
    (
        "count",
        "easy",
        "How many support tickets are open?",
        "SELECT COUNT(*) FROM support_tickets WHERE status = 'Open'",
    ),
    (
        "count",
        "easy",
        "How many customers are in Germany?",
        "SELECT COUNT(*) FROM customers WHERE country = 'Germany'",
    ),
    (
        "count",
        "easy",
        "How many orders were cancelled?",
        "SELECT COUNT(*) FROM orders WHERE status = 'Cancelled'",
    ),
    (
        "count",
        "easy",
        "How many Enterprise customers do we have?",
        "SELECT COUNT(*) FROM customers WHERE segment = 'Enterprise'",
    ),
    (
        "count",
        "easy",
        "How many urgent tickets are there?",
        "SELECT COUNT(*) FROM support_tickets WHERE priority = 'Urgent'",
    ),
    # --- filters and dates --------------------------------------------------------------------
    (
        "filter",
        "easy",
        "List the product names in the Books category.",
        "SELECT product_name FROM products WHERE category = 'Books'",
    ),
    (
        "filter",
        "easy",
        "Which products cost more than 200? Show the product names.",
        "SELECT product_name FROM products WHERE unit_price > 200",
    ),
    (
        "filter",
        "medium",
        "Show the order ids placed through the Mobile channel in January 2025 with a discount over 10 percent.",
        "SELECT order_id FROM orders WHERE channel = 'Mobile' AND discount_pct > 10 AND strftime('%Y-%m', order_date) = '2025-01'",
    ),
    (
        "date",
        "easy",
        "How many orders were placed in 2025?",
        "SELECT COUNT(*) FROM orders WHERE strftime('%Y', order_date) = '2025'",
    ),
    (
        "date",
        "easy",
        "How many customers signed up in 2024?",
        "SELECT COUNT(*) FROM customers WHERE strftime('%Y', signup_date) = '2024'",
    ),
    (
        "date",
        "medium",
        "How many orders were placed in March 2025?",
        "SELECT COUNT(*) FROM orders WHERE strftime('%Y-%m', order_date) = '2025-03'",
    ),
    (
        "date",
        "medium",
        "How many tickets about Billing were created in 2025?",
        "SELECT COUNT(*) FROM support_tickets WHERE topic = 'Billing' AND strftime('%Y', created_date) = '2025'",
    ),
    (
        "filter",
        "medium",
        "How many active products are in the Electronics category?",
        "SELECT COUNT(*) FROM products WHERE is_active = 1 AND category = 'Electronics'",
    ),
    # --- aggregates ---------------------------------------------------------------------------
    (
        "aggregate",
        "easy",
        "What is the average product price?",
        "SELECT AVG(unit_price) FROM products",
    ),
    (
        "aggregate",
        "easy",
        "What is the highest product price?",
        "SELECT MAX(unit_price) FROM products",
    ),
    (
        "aggregate",
        "easy",
        "What is the lowest product price?",
        "SELECT MIN(unit_price) FROM products",
    ),
    ("aggregate", "medium", "What is the total revenue?", f"SELECT {REV} {REV_JOIN} WHERE {NC}"),
    (
        "aggregate",
        "medium",
        "What is the total revenue in 2025?",
        f"SELECT {REV} {REV_JOIN} WHERE {NC} AND strftime('%Y', o.order_date) = '2025'",
    ),
    (
        "aggregate",
        "easy",
        "What is the average ticket resolution time in hours?",
        "SELECT AVG(resolution_hours) FROM support_tickets",
    ),
    (
        "aggregate",
        "easy",
        "What is the average discount percentage on orders?",
        "SELECT AVG(discount_pct) FROM orders",
    ),
    (
        "aggregate",
        "medium",
        "How many units have been sold in total?",
        f"SELECT SUM(oi.quantity) {REV_JOIN} WHERE {NC}",
    ),
    (
        "aggregate",
        "easy",
        "What is the average unit cost of products in the Home category?",
        "SELECT AVG(unit_cost) FROM products WHERE category = 'Home'",
    ),
    # --- group by -----------------------------------------------------------------------------
    (
        "group_by",
        "easy",
        "How many customers are there in each country?",
        "SELECT country, COUNT(*) FROM customers GROUP BY country",
    ),
    (
        "group_by",
        "easy",
        "How many orders are there per status?",
        "SELECT status, COUNT(*) FROM orders GROUP BY status",
    ),
    (
        "group_by",
        "easy",
        "How many products are in each category?",
        "SELECT category, COUNT(*) FROM products GROUP BY category",
    ),
    (
        "group_by",
        "easy",
        "What is the average product price by category?",
        "SELECT category, AVG(unit_price) FROM products GROUP BY category",
    ),
    (
        "group_by",
        "easy",
        "How many tickets are there for each priority?",
        "SELECT priority, COUNT(*) FROM support_tickets GROUP BY priority",
    ),
    (
        "group_by",
        "medium",
        "What is the total revenue by sales channel?",
        f"SELECT o.channel, {REV} {REV_JOIN} WHERE {NC} GROUP BY o.channel",
    ),
    (
        "group_by",
        "medium",
        "How many orders were placed each year?",
        "SELECT strftime('%Y', order_date), COUNT(*) FROM orders GROUP BY 1",
    ),
    (
        "group_by",
        "hard",
        "What is the total revenue by product category?",
        f"SELECT p.category, {REV} {REV_JOIN} JOIN products p ON p.product_id = oi.product_id "
        f"WHERE {NC} GROUP BY p.category",
    ),
    (
        "group_by",
        "medium",
        "What is the total number of orders per customer segment?",
        "SELECT c.segment, COUNT(*) FROM orders o JOIN customers c ON c.customer_id = o.customer_id GROUP BY c.segment",
    ),
    (
        "group_by",
        "medium",
        "What is the average resolution time in hours for each ticket topic, for closed tickets only?",
        "SELECT topic, AVG(resolution_hours) FROM support_tickets WHERE status = 'Closed' GROUP BY topic",
    ),
    # --- joins --------------------------------------------------------------------------------
    (
        "join",
        "medium",
        "How many orders were placed by customers in Canada?",
        "SELECT COUNT(*) FROM orders o JOIN customers c ON c.customer_id = o.customer_id WHERE c.country = 'Canada'",
    ),
    (
        "join",
        "hard",
        "What is the total revenue from Enterprise customers?",
        f"SELECT {REV} {REV_JOIN} JOIN customers c ON c.customer_id = o.customer_id "
        f"WHERE {NC} AND c.segment = 'Enterprise'",
    ),
    (
        "join",
        "medium",
        "How many tickets were opened by customers in Japan?",
        "SELECT COUNT(*) FROM support_tickets t JOIN customers c ON c.customer_id = t.customer_id WHERE c.country = 'Japan'",
    ),
    (
        "join",
        "medium",
        "What is the average order discount for Web orders from customers in Germany?",
        "SELECT AVG(o.discount_pct) FROM orders o JOIN customers c ON c.customer_id = o.customer_id "
        "WHERE o.channel = 'Web' AND c.country = 'Germany'",
    ),
    (
        "join",
        "hard",
        "What was the revenue from Electronics products in 2025?",
        f"SELECT {REV} {REV_JOIN} JOIN products p ON p.product_id = oi.product_id "
        f"WHERE {NC} AND p.category = 'Electronics' AND strftime('%Y', o.order_date) = '2025'",
    ),
    # --- top-N --------------------------------------------------------------------------------
    (
        "top_n",
        "medium",
        "Which 3 customers have the most orders? Show the customer id and the order count.",
        "SELECT customer_id, COUNT(*) AS n FROM orders GROUP BY customer_id ORDER BY n DESC LIMIT 3",
    ),
    (
        "top_n",
        "hard",
        "What are the top 3 product categories by revenue?",
        f"SELECT p.category, {REV} AS rev {REV_JOIN} JOIN products p ON p.product_id = oi.product_id "
        f"WHERE {NC} GROUP BY p.category ORDER BY rev DESC LIMIT 3",
    ),
    (
        "top_n",
        "easy",
        "Which country has the most customers? Return the country and the count.",
        "SELECT country, COUNT(*) AS n FROM customers GROUP BY country ORDER BY n DESC LIMIT 1",
    ),
    (
        "top_n",
        "easy",
        "What are the 5 most expensive products? Show the name and price.",
        "SELECT product_name, unit_price FROM products ORDER BY unit_price DESC LIMIT 5",
    ),
    (
        "top_n",
        "hard",
        "Which product has sold the most units? Return the product name.",
        f"SELECT p.product_name {REV_JOIN} JOIN products p ON p.product_id = oi.product_id "
        f"WHERE {NC} GROUP BY p.product_id ORDER BY SUM(oi.quantity) DESC LIMIT 1",
    ),
    # --- hard: anti-joins, HAVING, ratios, nested ----------------------------------------------
    (
        "hard",
        "hard",
        "Which customers have never placed an order? Return their customer ids.",
        "SELECT customer_id FROM customers WHERE customer_id NOT IN (SELECT customer_id FROM orders)",
    ),
    (
        "hard",
        "hard",
        "How many customers have placed more than 5 orders?",
        "SELECT COUNT(*) FROM (SELECT customer_id FROM orders GROUP BY customer_id HAVING COUNT(*) > 5)",
    ),
    (
        "hard",
        "hard",
        "What percentage of orders were cancelled? Round to 2 decimals.",
        "SELECT ROUND(100.0 * SUM(status = 'Cancelled') / COUNT(*), 2) FROM orders",
    ),
    (
        "hard",
        "hard",
        "What is the average number of line items per order?",
        "SELECT 1.0 * COUNT(*) / COUNT(DISTINCT order_id) FROM order_items",
    ),
    (
        "hard",
        "hard",
        "Which month in 2025 had the highest revenue? Return the month as YYYY-MM.",
        f"SELECT strftime('%Y-%m', o.order_date) AS m {REV_JOIN} WHERE {NC} "
        "AND strftime('%Y', o.order_date) = '2025' GROUP BY m ORDER BY SUM(oi.quantity * oi.unit_price) DESC LIMIT 1",
    ),
    (
        "hard",
        "medium",
        "How many customers have at least one high or urgent priority ticket?",
        "SELECT COUNT(DISTINCT customer_id) FROM support_tickets WHERE priority IN ('High', 'Urgent')",
    ),
    (
        "hard",
        "hard",
        "Which products have never been ordered? Return the product names.",
        "SELECT product_name FROM products WHERE product_id NOT IN (SELECT product_id FROM order_items)",
    ),
    (
        "hard",
        "hard",
        "What is the average revenue per customer among customers who have ordered?",
        f"SELECT {REV} / COUNT(DISTINCT o.customer_id) {REV_JOIN} WHERE {NC}",
    ),
    (
        "hard",
        "hard",
        "How many orders contain more than 3 line items?",
        "SELECT COUNT(*) FROM (SELECT order_id FROM order_items GROUP BY order_id HAVING COUNT(*) > 3)",
    ),
    (
        "hard",
        "medium",
        "How many distinct customers placed an order in 2025?",
        "SELECT COUNT(DISTINCT customer_id) FROM orders WHERE strftime('%Y', order_date) = '2025'",
    ),
]


def main() -> int:
    con = sqlite3.connect(f"file:{DATA / 'demo.db'}?mode=ro", uri=True)
    out, problems = [], []
    for i, (category, difficulty, question, gold) in enumerate(PAIRS, 1):
        try:
            rows = con.execute(gold).fetchall()
        except sqlite3.Error as exc:
            problems.append(f"q{i}: {exc}")
            continue
        if not rows or all(v is None for r in rows for v in r):
            problems.append(f"q{i}: empty result: {question}")
        out.append(
            {
                "id": f"q{i:02d}",
                "category": category,
                "difficulty": difficulty,
                "question": question,
                "gold_sql": gold,
            }
        )
    for p in problems:
        print("PROBLEM", p)
    if problems:
        return 1
    (DATA / "eval_questions.json").write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {len(out)} questions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
