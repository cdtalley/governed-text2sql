"""Read-only SQLite execution: the second, independent enforcement layer.

Even if the guard had a bug, this connection still cannot write (``mode=ro`` plus
``PRAGMA query_only``), cannot read a column that is not on the allowlist (SQLite authorizer),
cannot call a function that is not on the allowlist, and is interrupted after a time budget.
"""

from __future__ import annotations

import hashlib
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from governed_text2sql.policy import MASK_FUNCTIONS, Policy


def mask_email(value: Any) -> Any:
    """Pseudonymize an email: stable token (so COUNT DISTINCT still works), domain kept."""
    if value is None:
        return None
    text = str(value)
    local, _, domain = text.partition("@")
    token = hashlib.sha256(local.encode()).hexdigest()[:8]
    return f"u_{token}@{domain}" if domain else f"u_{token}"


def mask_phone(value: Any) -> Any:
    """Keep only the last four digits of a phone number."""
    if value is None:
        return None
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return f"***-***-{digits[-4:]}" if digits else "***"


def is_masked(value: Any) -> bool:
    """True when a value looks like the output of one of the masking functions."""
    text = str(value)
    return text.startswith("u_") or text.startswith("***")


@dataclass(frozen=True)
class QueryResult:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    truncated: bool = False


class QueryTimeoutError(sqlite3.OperationalError):
    """Raised when a query exceeds the time budget."""


class ReadOnlyExecutor:
    """Executes SQL on a read-only, authorizer-restricted SQLite connection."""

    def __init__(self, db_path: str | Path, policy: Policy) -> None:
        self.policy = policy
        uri = f"file:{Path(db_path).resolve().as_posix()}?mode=ro"
        self._con = sqlite3.connect(uri, uri=True, check_same_thread=False)
        self._con.execute("PRAGMA query_only = ON")
        self._con.create_function("gt_mask_email", 1, mask_email, deterministic=True)
        self._con.create_function("gt_mask_phone", 1, mask_phone, deterministic=True)
        self._allowed_funcs = {f.lower() for f in policy.allowed_functions} | set(
            MASK_FUNCTIONS.values()
        )
        self._deadline = 0.0
        self._con.set_progress_handler(self._check_deadline, 20_000)
        self._con.set_authorizer(self._authorize)

    def close(self) -> None:
        self._con.close()

    def __enter__(self) -> ReadOnlyExecutor:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- enforcement hooks -------------------------------------------------------------------

    def _authorize(
        self, action: int, arg1: str | None, arg2: str | None, _db: str | None, _src: str | None
    ) -> int:
        if action == sqlite3.SQLITE_SELECT or action == sqlite3.SQLITE_RECURSIVE:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            table, column = (arg1 or "").lower(), (arg2 or "").lower()
            if table not in self.policy.allowed_columns:
                return sqlite3.SQLITE_DENY
            if column and not self.policy.column_allowed(table, column):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION:
            return (
                sqlite3.SQLITE_OK
                if (arg2 or "").lower() in self._allowed_funcs
                else (sqlite3.SQLITE_DENY)
            )
        return sqlite3.SQLITE_DENY  # every write, DDL, PRAGMA, ATTACH, transaction, ...

    def _check_deadline(self) -> int:
        return 1 if time.monotonic() > self._deadline else 0

    # -- execution ---------------------------------------------------------------------------

    def execute(self, sql: str) -> QueryResult:
        """Run ``sql`` and return at most ``policy.max_rows`` rows."""
        self._deadline = time.monotonic() + self.policy.query_timeout_s
        try:
            cur = self._con.execute(sql)
            rows = cur.fetchmany(self.policy.max_rows + 1)
            columns = tuple(d[0] for d in (cur.description or ()))
        except sqlite3.Warning as exc:  # Python < 3.12 reports stacked statements this way
            raise sqlite3.ProgrammingError(str(exc)) from exc
        except sqlite3.OperationalError as exc:
            if "interrupted" in str(exc).lower():
                raise QueryTimeoutError(
                    f"query exceeded the {self.policy.query_timeout_s:.1f}s time budget"
                ) from exc
            raise
        truncated = len(rows) > self.policy.max_rows
        return QueryResult(
            columns, tuple(tuple(r) for r in rows[: self.policy.max_rows]), truncated
        )
