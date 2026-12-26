"""Access policy: which tables and columns the agent may read, and what is masked.

The policy is an *allowlist*. A table or column that is not listed does not exist as far as the
agent is concerned: it is never shown to the model, never accepted by the guard and never readable
through the database connection.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Functions a generated query may call. Everything else (load_extension, readfile, writefile,
# sqlite_version, random, pragma_* table functions, ...) is rejected by the guard and denied by the
# SQLite authorizer. Names are lower-case.
DEFAULT_ALLOWED_FUNCTIONS: frozenset[str] = frozenset(
    {
        # aggregates
        "count", "sum", "avg", "min", "max", "total", "group_concat",
        # scalar
        "round", "abs", "coalesce", "ifnull", "nullif", "iif", "cast", "lower", "upper",
        "length", "substr", "substring", "trim", "ltrim", "rtrim", "replace", "instr", "like",
        "glob",
        # dates
        "date", "datetime", "time", "julianday", "strftime",
        # SQL constructs sqlglot models as functions
        "case", "exists",
    }
)  # fmt: skip

# Masking helpers registered on the connection. The guard rewrites PII column references into
# calls to these, and they are the only user functions the authorizer lets through besides
# DEFAULT_ALLOWED_FUNCTIONS.
MASK_FUNCTIONS: dict[str, str] = {"email": "gt_mask_email", "phone": "gt_mask_phone"}


@dataclass(frozen=True)
class Policy:
    """Read policy for one database.

    allowed_columns: table -> columns the agent may read. Tables absent here are invisible.
    pii_columns:     table -> {column: kind}. Must be a subset of allowed_columns. These columns
                     can be selected, but only in masked form, and can never be used to filter,
                     join, group or sort (that would let a caller recover the value one bit at
                     a time).
    max_rows:        hard cap on rows returned. Enforced by rewriting LIMIT and again at fetch time.
    """

    allowed_columns: dict[str, tuple[str, ...]]
    pii_columns: dict[str, dict[str, str]] = field(default_factory=dict)
    max_rows: int = 200
    allowed_functions: frozenset[str] = DEFAULT_ALLOWED_FUNCTIONS
    query_timeout_s: float = 5.0
    max_sql_chars: int = 4000

    def __post_init__(self) -> None:
        for table, cols in self.pii_columns.items():
            missing = set(cols) - set(self.allowed_columns.get(table, ()))
            if missing:
                raise ValueError(f"PII columns must be allowlisted too: {table}.{sorted(missing)}")
        for table, cols in self.pii_columns.items():
            bad = {k for k in cols.values() if k not in MASK_FUNCTIONS}
            if bad:
                raise ValueError(f"unknown PII kind(s) {sorted(bad)} for table {table}")

    @property
    def tables(self) -> tuple[str, ...]:
        return tuple(self.allowed_columns)

    def column_allowed(self, table: str, column: str) -> bool:
        return column.lower() in {c.lower() for c in self.allowed_columns.get(table.lower(), ())}

    def pii_kind(self, table: str, column: str) -> str | None:
        return self.pii_columns.get(table.lower(), {}).get(column.lower())

    def sqlglot_schema(self) -> dict[str, dict[str, str]]:
        """Schema in the shape sqlglot's qualifier wants. Only allowlisted names appear."""
        return {t: {c: "TEXT" for c in cols} for t, cols in self.allowed_columns.items()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Policy:
        kwargs: dict[str, Any] = {
            "allowed_columns": {
                t.lower(): tuple(c.lower() for c in cols)
                for t, cols in data["allowed_columns"].items()
            },
            "pii_columns": {
                t.lower(): {c.lower(): k for c, k in cols.items()}
                for t, cols in data.get("pii_columns", {}).items()
            },
            "max_rows": int(data.get("max_rows", 200)),
            "query_timeout_s": float(data.get("query_timeout_s", 5.0)),
        }
        if "allowed_functions" in data:
            kwargs["allowed_functions"] = frozenset(
                str(f).lower() for f in data["allowed_functions"]
            )
        if "max_sql_chars" in data:
            kwargs["max_sql_chars"] = int(data["max_sql_chars"])
        return cls(**kwargs)

    @classmethod
    def from_json(cls, path: str | Path) -> Policy:
        return cls.from_dict(json.loads(Path(path).read_text()))

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed_columns": {t: list(c) for t, c in self.allowed_columns.items()},
            "pii_columns": self.pii_columns,
            "max_rows": self.max_rows,
            "query_timeout_s": self.query_timeout_s,
            "allowed_functions": sorted(self.allowed_functions),
            "max_sql_chars": self.max_sql_chars,
        }
