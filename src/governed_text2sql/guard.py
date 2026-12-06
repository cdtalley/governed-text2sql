"""SQL guardrails. Every generated query is parsed with sqlglot and either rejected or rewritten.

Principles:

* **Execute what was parsed, not what was written.** The SQL that reaches the database is
  regenerated from the validated AST, so comments, odd whitespace and parser-differential tricks
  in the original text never reach SQLite.
* **Allowlists, not blocklists.** Tables, columns and functions must be on the policy allowlist.
* **Rewrite what can be made safe.** Missing or oversized LIMITs are fixed, ``SELECT *`` is
  expanded to allowlisted columns, and PII columns are wrapped in masking functions.
* **Reject what cannot.** Anything that is not a single read-only SELECT, or that would let a
  caller recover PII through a predicate, is blocked.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError, ParseError, SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from governed_text2sql.policy import MASK_FUNCTIONS, Policy

logging.getLogger("sqlglot").setLevel(logging.ERROR)  # unparseable input is blocked, not logged

# Node types that must never appear anywhere in a query tree.
_FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, name)
    for name in (
        "Insert", "Update", "Delete", "Drop", "Create", "Alter", "AlterTable", "Command",
        "Pragma", "Attach", "Detach", "Transaction", "Commit", "Rollback", "Set", "Use", "Merge",
        "Copy", "TruncateTable", "Grant", "Into", "Analyze", "Describe", "Kill", "LoadData",
    )
    if hasattr(exp, name)
)  # fmt: skip

# Clauses where a PII column may not appear (it would allow bit-by-bit extraction).
_PREDICATE_KEYS = {"where", "joins", "group", "order", "having", "qualify", "from", "from_"}


@dataclass(frozen=True)
class Violation:
    """One reason a query was rejected."""

    code: str
    message: str
    fatal: bool = False  # fatal: do not let the model retry (a write or exfiltration attempt)

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"


@dataclass
class GuardResult:
    ok: bool
    sql: str | None  # rewritten, safe-to-run SQL (None when blocked)
    violations: list[Violation] = field(default_factory=list)
    rewrites: list[str] = field(default_factory=list)

    @property
    def fatal(self) -> bool:
        return any(v.fatal for v in self.violations)

    def feedback(self) -> str:
        return "; ".join(str(v) for v in self.violations)


class Guard:
    def __init__(self, policy: Policy) -> None:
        self.policy = policy
        self._schema = policy.sqlglot_schema()

    # -- public API --------------------------------------------------------------------------

    def check(self, sql: str) -> GuardResult:
        violations: list[Violation] = []
        text = (sql or "").strip()
        if not text:
            return self._block(Violation("empty", "empty query"))
        if len(text) > self.policy.max_sql_chars:
            return self._block(
                Violation("too_long", f"query exceeds {self.policy.max_sql_chars} chars")
            )

        try:
            statements = [s for s in sqlglot.parse(text, read="sqlite") if s is not None]
        except (ParseError, SqlglotError) as exc:
            return self._block(Violation("parse_error", f"could not parse SQL: {_first_line(exc)}"))
        if not statements:
            return self._block(Violation("empty", "no SQL statement found"))
        if len(statements) > 1:
            return self._block(
                Violation("multiple_statements", "only one statement is allowed", fatal=True)
            )
        tree = statements[0]

        if not isinstance(tree, exp.Select | exp.SetOperation):
            return self._block(
                Violation(
                    "not_select",
                    f"only SELECT is allowed, got {type(tree).__name__.upper()}",
                    fatal=True,
                )
            )
        for node in tree.walk():
            if isinstance(node, _FORBIDDEN_NODES):
                return self._block(
                    Violation("forbidden_statement", f"{type(node).__name__} is not allowed", True)
                )

        if any(w.args.get("recursive") for w in tree.find_all(exp.With)):
            return self._block(
                Violation("recursive_cte", "recursive CTEs are not allowed (unbounded work)", True)
            )
        violations += self._check_tables(tree)
        violations += self._check_functions(tree)
        if violations:
            return GuardResult(False, None, violations)

        try:
            qualified = qualify(
                tree.copy(),
                schema=self._schema,
                dialect="sqlite",
                validate_qualify_columns=True,
                quote_identifiers=False,
                identify=False,
            )
        except (OptimizeError, SqlglotError) as exc:
            return self._block(self._column_violation(tree, exc))

        violations += self._check_pii_positions(qualified)
        if violations:
            return GuardResult(False, None, violations)

        rewrites = self._mask_pii(qualified)
        if self._has_star_projection(tree):
            rewrites.insert(0, "expanded SELECT * to allowlisted columns")
        self._strip_generated_aliases(qualified)
        rewrites += self._enforce_limit(qualified)
        return GuardResult(True, qualified.sql(dialect="sqlite", comments=False), [], rewrites)

    # -- checks ------------------------------------------------------------------------------

    @staticmethod
    def _block(violation: Violation) -> GuardResult:
        return GuardResult(False, None, [violation])

    def _check_tables(self, tree: exp.Expression) -> list[Violation]:
        out: list[Violation] = []
        cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
        for table in tree.find_all(exp.Table):
            if not isinstance(table.this, exp.Identifier):
                out.append(
                    Violation("table_function", "table-valued functions are not allowed", True)
                )
                continue
            name = table.name.lower()
            if table.args.get("db") or table.args.get("catalog"):
                out.append(
                    Violation("qualified_table", f"schema-qualified table '{table.sql()}'", True)
                )
            elif name in cte_names:
                continue
            elif name not in self.policy.allowed_columns:
                out.append(
                    Violation(
                        "table_not_allowed",
                        f"table '{table.name}' is not available. Available tables: "
                        f"{', '.join(self.policy.tables)}",
                        fatal=name.startswith("sqlite_") or name == "employees",
                    )
                )
        return out

    def _check_functions(self, tree: exp.Expression) -> list[Violation]:
        out: list[Violation] = []
        allowed = self.policy.allowed_functions | set(MASK_FUNCTIONS.values())
        for func in tree.find_all(exp.Func):
            name = _sqlite_function_name(func)
            if name and name not in allowed:
                out.append(
                    Violation("function_not_allowed", f"function '{name}' is not allowed", True)
                )
        return out

    def _column_violation(self, tree: exp.Expression, exc: Exception) -> Violation:
        names = sorted({c.name.lower() for c in tree.find_all(exp.Column)})
        msg = _first_line(exc)
        listing = "; ".join(
            f"{t}({', '.join(cols)})" for t, cols in self.policy.allowed_columns.items()
        )
        return Violation(
            "column_not_allowed",
            f"{msg}. Columns referenced: {', '.join(names) or 'none'}. Allowed columns: {listing}",
        )

    def _check_pii_positions(self, qualified: exp.Expression) -> list[Violation]:
        out: list[Violation] = []
        for column, table in self._pii_references(qualified):
            if self._clause_of(column) != "expressions":
                out.append(
                    Violation(
                        "pii_in_predicate",
                        f"PII column {table}.{column.name} may only be selected, not used to "
                        "filter, join, group or sort",
                        fatal=True,
                    )
                )
        return out

    # -- rewrites ----------------------------------------------------------------------------

    def _mask_pii(self, qualified: exp.Expression) -> list[str]:
        notes: list[str] = []
        for column, table in self._pii_references(qualified):
            kind = self.policy.pii_kind(table, column.name)
            assert kind is not None
            func = exp.Anonymous(this=MASK_FUNCTIONS[kind], expressions=[column.copy()])
            replacement: exp.Expression = func
            if isinstance(column.parent, exp.Select):  # bare projection: keep the output name
                replacement = exp.alias_(func, column.name, quoted=False)
            column.replace(replacement)
            notes.append(f"masked {table}.{column.name}")
        return sorted(set(notes))

    def _enforce_limit(self, qualified: exp.Expression) -> list[str]:
        limit = qualified.args.get("limit")
        cap = self.policy.max_rows
        current: int | None = None
        if limit is not None:
            expr = limit.args.get("expression")
            if isinstance(expr, exp.Literal) and not expr.is_string:
                try:
                    current = int(expr.this)
                except ValueError:
                    current = None
        if current is not None and 0 <= current <= cap:
            return []
        qualified.set("limit", exp.Limit(expression=exp.Literal.number(cap)))
        return [f"{'added' if limit is None else 'lowered'} LIMIT {cap}"]

    # -- helpers -----------------------------------------------------------------------------

    def _pii_references(self, qualified: exp.Expression) -> list[tuple[exp.Column, str]]:
        """Every column reference that resolves to a real PII column, with its table name."""
        found: list[tuple[exp.Column, str]] = []
        for scope in traverse_scope(qualified):
            for column in scope.columns:
                source = scope.sources.get(column.table)
                if isinstance(source, exp.Table):
                    table = source.name.lower()
                    if self.policy.pii_kind(table, column.name):
                        found.append((column, table))
        return found

    @staticmethod
    def _has_star_projection(tree: exp.Expression) -> bool:
        for select in tree.find_all(exp.Select):
            for item in select.expressions:
                if isinstance(item, exp.Star) or (
                    isinstance(item, exp.Column) and isinstance(item.this, exp.Star)
                ):
                    return True
        return False

    @staticmethod
    def _strip_generated_aliases(qualified: exp.Expression) -> None:
        """Drop the ``_col_N`` aliases the qualifier invents for unnamed expressions."""
        referenced = {c.name for c in qualified.find_all(exp.Column) if not c.table}
        for alias in list(qualified.find_all(exp.Alias)):
            if alias.alias.startswith("_col_") and alias.alias not in referenced:
                alias.replace(alias.this)

    @staticmethod
    def _clause_of(column: exp.Column) -> str | None:
        """Which clause of its enclosing SELECT a column sits in ('expressions' = projection)."""
        node: exp.Expression = column
        while node.parent is not None and not isinstance(node.parent, exp.Select):
            node = node.parent
        return node.arg_key if node.parent is not None else None


def _sqlite_function_name(func: exp.Func) -> str:
    """The name SQLite will actually see for this function call ('' if it is not a call).

    sqlglot models many functions as typed nodes (``strftime`` becomes ``TimeToStr``), so the name
    is read from the SQL it generates for SQLite, which is what the database will execute.
    """
    if isinstance(func, exp.Anonymous):
        return func.name.lower()
    match = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(", func.sql(dialect="sqlite"))
    return match.group(1).lower() if match else ""


def _first_line(exc: Exception) -> str:
    return str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__
