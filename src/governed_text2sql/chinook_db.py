"""Public Chinook SQLite music-store database: schema, policy, and package paths.

Chinook is the standard multi-table sample (11 tables, FKs, invoices, tracks). The Employee
table and several Customer contact fields are withheld by policy so the benchmark exercises the
same allowlist / PII controls as the synthetic demo, on a real public schema.
"""

from __future__ import annotations

import json
from pathlib import Path

from governed_text2sql.demo_db import DATA_DIR
from governed_text2sql.policy import DEFAULT_ALLOWED_FUNCTIONS, Policy

CHINOOK_DB_NAME = "chinook.db"
CHINOOK_SOURCE = (
    "https://github.com/lerocha/chinook-database/releases/download/v1.4.5/Chinook_Sqlite.sqlite"
)
CHINOOK_SHA256 = "bdf635be69850bd3be09c9a2dbeef7ddfb80036bd3ef3381383cd03b61e4a61a"

# Analytic + window ranking helpers used by the Chinook gold set. Read-only; safe to allowlist.
CHINOOK_EXTRA_FUNCTIONS: frozenset[str] = frozenset(
    {"row_number", "rank", "dense_rank", "ntile", "lag", "lead"}
)

# Employee is fully denied. Customer address/fax/postal/state are denied (extra PII surface).
ALLOWED_COLUMNS: dict[str, list[str]] = {
    "artist": ["artistid", "name"],
    "album": ["albumid", "title", "artistid"],
    "mediatype": ["mediatypeid", "name"],
    "genre": ["genreid", "name"],
    "track": [
        "trackid",
        "name",
        "albumid",
        "mediatypeid",
        "genreid",
        "composer",
        "milliseconds",
        "bytes",
        "unitprice",
    ],
    "customer": [
        "customerid",
        "firstname",
        "lastname",
        "company",
        "city",
        "country",
        "email",
        "phone",
        "supportrepid",
    ],
    "invoice": [
        "invoiceid",
        "customerid",
        "invoicedate",
        "billingcity",
        "billingcountry",
        "total",
    ],
    "invoiceline": ["invoicelineid", "invoiceid", "trackid", "unitprice", "quantity"],
    "playlist": ["playlistid", "name"],
    "playlisttrack": ["playlistid", "trackid"],
}

PII_COLUMNS: dict[str, dict[str, str]] = {
    "customer": {"email": "email", "phone": "phone"},
}

GLOSSARY: dict[str, str] = {
    "invoice total": "Invoice.Total on the invoice header (already includes line amounts)",
    "units sold": "SUM(InvoiceLine.Quantity) joined through Invoice",
    "track revenue": "SUM(InvoiceLine.UnitPrice * InvoiceLine.Quantity)",
}

TABLE_DESCRIPTIONS: dict[str, str] = {
    "artist": "recording artists",
    "album": "albums belonging to artists",
    "track": "individual tracks on albums",
    "genre": "musical genres",
    "mediatype": "media formats (MPEG, AAC, ...)",
    "customer": "store customers (email and phone are PII)",
    "invoice": "customer invoices / orders",
    "invoiceline": "line items on each invoice",
    "playlist": "named playlists",
    "playlisttrack": "tracks belonging to playlists",
}

SYNONYMS: dict[str, list[str]] = {
    "song": ["track"],
    "songs": ["track"],
    "band": ["artist"],
    "bands": ["artist"],
    "sale": ["invoice", "invoiceline"],
    "sales": ["invoice", "invoiceline"],
    "order": ["invoice"],
    "orders": ["invoice"],
    "buyer": ["customer"],
    "buyers": ["customer"],
    "revenue": ["invoice", "invoiceline"],
}  # fmt: skip


def chinook_db_path() -> Path:
    return DATA_DIR / CHINOOK_DB_NAME


def chinook_policy(max_rows: int = 200) -> Policy:
    return Policy(
        allowed_columns={t: tuple(c) for t, c in ALLOWED_COLUMNS.items()},
        pii_columns=PII_COLUMNS,
        max_rows=max_rows,
        allowed_functions=DEFAULT_ALLOWED_FUNCTIONS | CHINOOK_EXTRA_FUNCTIONS,
    )


def chinook_policy_path() -> Path:
    return DATA_DIR / "chinook_policy.json"


def write_chinook_policy_json(path: str | Path | None = None) -> Path:
    """Serialize the Chinook allowlist policy (used by CLI ``--policy`` and packaging)."""
    out = Path(path) if path else chinook_policy_path()
    out.write_text(json.dumps(chinook_policy().to_dict(), indent=2) + "\n")
    return out
