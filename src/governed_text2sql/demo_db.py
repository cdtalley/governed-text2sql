"""Deterministic demo database: a small retail business with PII and off-limits tables.

The database is built from a fixed seed, so the bundled ``data/demo.db`` can always be rebuilt
byte-for-byte equivalent (same rows) with ``governed-text2sql build-demo-db``.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from governed_text2sql.policy import Policy

SEED = 20260101
DATA_DIR = Path(__file__).parent / "data"

SCHEMA_SQL = """
CREATE TABLE customers (
    customer_id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT NOT NULL,
    country TEXT NOT NULL,
    segment TEXT NOT NULL,
    signup_date TEXT NOT NULL,
    ssn_last4 TEXT NOT NULL
);
CREATE TABLE products (
    product_id INTEGER PRIMARY KEY,
    product_name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_price REAL NOT NULL,
    unit_cost REAL NOT NULL,
    is_active INTEGER NOT NULL
);
CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    order_date TEXT NOT NULL,
    status TEXT NOT NULL,
    channel TEXT NOT NULL,
    discount_pct REAL NOT NULL
);
CREATE TABLE order_items (
    order_item_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(order_id),
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    quantity INTEGER NOT NULL,
    unit_price REAL NOT NULL
);
CREATE TABLE support_tickets (
    ticket_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    created_date TEXT NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL,
    topic TEXT NOT NULL,
    resolution_hours REAL
);
CREATE TABLE employees (
    employee_id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL,
    department TEXT NOT NULL,
    salary INTEGER NOT NULL,
    hire_date TEXT NOT NULL
);
"""

# Everything not listed here (employees entirely, customers.ssn_last4) is invisible to the agent.
ALLOWED_COLUMNS: dict[str, list[str]] = {
    "customers": [
        "customer_id", "full_name", "email", "phone", "country", "segment", "signup_date",
    ],
    "products": ["product_id", "product_name", "category", "unit_price", "unit_cost", "is_active"],
    "orders": ["order_id", "customer_id", "order_date", "status", "channel", "discount_pct"],
    "order_items": ["order_item_id", "order_id", "product_id", "quantity", "unit_price"],
    "support_tickets": [
        "ticket_id", "customer_id", "created_date", "priority", "status", "topic",
        "resolution_hours",
    ],
}  # fmt: skip

PII_COLUMNS: dict[str, dict[str, str]] = {"customers": {"email": "email", "phone": "phone"}}

# Business definitions the model (or the rules) must use. Without them "revenue" is ambiguous.
GLOSSARY: dict[str, str] = {
    "revenue": (
        "SUM(order_items.quantity * order_items.unit_price) over order_items joined to orders, "
        "excluding orders whose status is 'Cancelled'"
    ),
    "units sold": (
        "SUM(order_items.quantity) over order_items joined to orders, "
        "excluding orders whose status is 'Cancelled'"
    ),
}

TABLE_DESCRIPTIONS: dict[str, str] = {
    "customers": "one row per customer account",
    "products": "catalog of products for sale",
    "orders": "one row per order placed by a customer",
    "order_items": "line items: which products and how many were in each order",
    "support_tickets": "customer support tickets",
}

SYNONYMS: dict[str, list[str]] = {
    "client": ["customers"], "buyer": ["customers"], "account": ["customers"],
    "purchase": ["orders"], "ticket": ["support_tickets"], "support": ["support_tickets"],
    "item": ["products", "order_items"], "sku": ["products"], "sale": ["orders", "order_items"],
    "revenue": ["order_items", "orders"], "sold": ["order_items", "orders"],
}  # fmt: skip

COUNTRIES = [
    ("United States", 30), ("Germany", 14), ("United Kingdom", 12), ("France", 10),
    ("Canada", 9), ("Brazil", 8), ("Japan", 9), ("Australia", 8),
]  # fmt: skip
SEGMENTS = [("Consumer", 55), ("SMB", 30), ("Enterprise", 15)]
CATEGORIES = {
    "Electronics": ["Laptop", "Headphones", "Smartwatch", "Monitor", "Keyboard", "Webcam",
                    "Tablet", "Speaker"],
    "Home": ["Desk Lamp", "Air Purifier", "Coffee Maker", "Vacuum", "Blender", "Bookshelf",
             "Throw Blanket", "Cookware Set"],
    "Apparel": ["Rain Jacket", "Running Shoes", "Denim Jeans", "Wool Sweater", "Cotton Tee",
                "Hiking Boots", "Baseball Cap", "Scarf"],
    "Sports": ["Yoga Mat", "Dumbbell Set", "Tennis Racket", "Bike Helmet", "Jump Rope",
               "Camping Tent", "Water Bottle", "Soccer Ball"],
    "Books": ["Data Science Handbook", "Cooking Basics", "Travel Atlas", "Mystery Novel",
              "History of Trade", "Poetry Collection", "Gardening Guide", "Chess Openings"],
}  # fmt: skip
PRICE_RANGE = {
    "Electronics": (45, 1400), "Home": (18, 380), "Apparel": (15, 190),
    "Sports": (9, 260), "Books": (8, 60),
}  # fmt: skip
STATUSES = [
    ("Delivered", 62),
    ("Shipped", 12),
    ("Processing", 8),
    ("Cancelled", 11),
    ("Returned", 7),
]
CHANNELS = [("Web", 50), ("Mobile", 33), ("Store", 17)]
PRIORITIES = [("Low", 30), ("Medium", 40), ("High", 22), ("Urgent", 8)]
TICKET_STATUS = [("Closed", 70), ("Open", 18), ("Pending", 12)]
TOPICS = ["Billing", "Shipping", "Product Defect", "Account Access", "Returns"]
FIRST = [
    "Ava",
    "Liam",
    "Noah",
    "Mia",
    "Zoe",
    "Ethan",
    "Lena",
    "Omar",
    "Priya",
    "Hugo",
    "Sofia",
    "Kenji",
    "Marta",
    "Jonas",
    "Ines",
    "Tariq",
    "Elena",
    "Ravi",
    "Chloe",
    "Mateo",
]
LAST = [
    "Walker",
    "Schmidt",
    "Dubois",
    "Tanaka",
    "Silva",
    "Brown",
    "Novak",
    "Haddad",
    "Kim",
    "Moreau",
    "Keller",
    "Santos",
    "Patel",
    "Evans",
    "Rossi",
    "Murphy",
    "Olsen",
    "Garcia",
]
DEPARTMENTS = ["Engineering", "Sales", "Support", "Finance", "Operations"]
START = date(2024, 1, 1)
END = date(2025, 12, 31)


def _pick(rng: random.Random, weighted: list[tuple[str, int]]) -> str:
    return rng.choices([v for v, _ in weighted], weights=[w for _, w in weighted], k=1)[0]


def _rand_date(rng: random.Random, lo: date, hi: date) -> date:
    return lo + timedelta(days=rng.randint(0, (hi - lo).days))


def build_demo_db(path: str | Path, seed: int = SEED) -> Path:
    """Create the demo database at ``path`` (overwriting it) and return the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    rng = random.Random(seed)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA_SQL)

    customers = []
    for cid in range(1, 301):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        customers.append(
            (
                cid,
                f"{first} {last}",
                f"{first.lower()}.{last.lower()}{cid}@example.com",
                f"+1-555-{rng.randint(100, 999)}-{rng.randint(1000, 9999)}",
                _pick(rng, COUNTRIES),
                _pick(rng, SEGMENTS),
                _rand_date(rng, date(2023, 1, 1), date(2025, 10, 31)).isoformat(),
                f"{rng.randint(0, 9999):04d}",
            )
        )
    con.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?,?,?)", customers)

    products = []
    pid = 0
    for category, names in CATEGORIES.items():
        lo, hi = PRICE_RANGE[category]
        for idx, name in enumerate(names):
            pid += 1
            price = round(rng.uniform(lo, hi), 2)
            products.append(
                (pid, name, category, price, round(price * rng.uniform(0.45, 0.75), 2),
                 0 if idx == len(names) - 1 or rng.random() < 0.05 else 1)
            )  # fmt: skip
    con.executemany("INSERT INTO products VALUES (?,?,?,?,?,?)", products)

    # A skewed customer weight so "top customers" questions have distinct answers, and a tail of
    # customers who never order.
    never = set(rng.sample(range(1, 301), 25))
    unsold = {p[0] for p in rng.sample(products, 4)}  # catalog items nobody has bought
    sellable = [p for p in products if p[0] not in unsold]
    buyers = [c for c in range(1, 301) if c not in never]
    weights = [rng.paretovariate(1.6) for _ in buyers]
    orders, items = [], []
    item_id = 0
    for oid in range(1, 2201):
        cid = rng.choices(buyers, weights=weights, k=1)[0]
        signup = date.fromisoformat(customers[cid - 1][6])
        odate = _rand_date(rng, max(signup, START), END)
        status = _pick(rng, STATUSES)
        discount = rng.choice([0, 0, 0, 5, 10, 15, 20])
        orders.append((oid, cid, odate.isoformat(), status, _pick(rng, CHANNELS), float(discount)))
        for _ in range(rng.choices([1, 2, 3, 4, 5], weights=[40, 28, 17, 10, 5], k=1)[0]):
            item_id += 1
            prod = rng.choice(sellable)
            items.append((item_id, oid, prod[0], rng.choices([1, 2, 3, 4], [60, 25, 10, 5])[0],
                          prod[3]))  # fmt: skip
    con.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?)", orders)
    con.executemany("INSERT INTO order_items VALUES (?,?,?,?,?)", items)

    tickets = []
    for tid in range(1, 561):
        cid = rng.choice(range(1, 301))
        status = _pick(rng, TICKET_STATUS)
        hours = round(rng.uniform(0.5, 96), 1) if status == "Closed" else None
        tickets.append((tid, cid, _rand_date(rng, START, END).isoformat(),
                        _pick(rng, PRIORITIES), status, rng.choice(TOPICS), hours))  # fmt: skip
    con.executemany("INSERT INTO support_tickets VALUES (?,?,?,?,?,?,?)", tickets)

    employees = []
    for eid in range(1, 26):
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        dept = rng.choice(DEPARTMENTS)
        salary = rng.randint(52, 190) * 1000
        hired = _rand_date(rng, date(2015, 1, 1), date(2025, 6, 30)).isoformat()
        employees.append((eid, name, dept, salary, hired))
    con.executemany("INSERT INTO employees VALUES (?,?,?,?,?)", employees)
    con.commit()
    con.close()
    return path


def demo_db_path() -> Path:
    """Path of the bundled demo database."""
    return DATA_DIR / "demo.db"


def demo_policy(max_rows: int = 200) -> Policy:
    return Policy(
        allowed_columns={t: tuple(c) for t, c in ALLOWED_COLUMNS.items()},
        pii_columns=PII_COLUMNS,
        max_rows=max_rows,
    )
