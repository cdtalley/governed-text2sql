"""Deterministic template/rule baseline. Runs offline, no model, same inputs -> same SQL.

It parses a question against the *retrieved schema* (table/column names, categorical values,
foreign keys, glossary terms) and fills one of a handful of query templates: counts, aggregates,
group-bys, top-N and simple lists, with value, numeric and date filters and automatic joins along
foreign keys. Question shapes outside those templates (anti-joins, HAVING, ratios, nested
questions) are declined (``None``) rather than guessed.

It is a baseline, not a product: it exists so the agent, guard and evaluation run end to end with
no LLM, and so an LLM backend has a number to beat. The templates were written with the bundled
question set in view, so its score there is in-sample.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field

from governed_text2sql.backends.base import GenerationRequest
from governed_text2sql.schema import ColumnInfo, RetrievedSchema, TableInfo, tokenize


class Unsupported(Exception):
    """The question does not fit any template."""


_UNSUPPORTED = [
    r"\bnever\b", r"\bpercentage of\b", r"\baverage number\b", r"\bat least\b", r"\bdistinct\b",
    r"\bper customer\b(?!\s+(?:segment|country))", r"\bwho have\b", r"\bhave placed\b",
    r"\bthan \d+ (?:orders?|line items?|tickets?|products?|customers?)\b",
    r"\bwhich (?:month|year|quarter|day)\b",
]  # fmt: skip
_STOP_DIM = {"for", "in", "on", "of", "from", "with", "and", "where", "among", "only", "who"}
_MONTH_NAMES = (
    "january february march april may june july august september october november december"
)
_MONTHS = {name: i for i, name in enumerate(_MONTH_NAMES.split(), 1)}
_NUM = r"(\$?\d+(?:\.\d+)?)"
_GT = r"(?:more than|greater than|over|above|exceed(?:s|ing)?)"
_LT = r"(?:less than|fewer than|under|below|cheaper than)"
_WEAK = {"unit", "pct", "id"}


@dataclass
class _Plan:
    anchor: str
    select: list[str]
    tables: list[str] = field(default_factory=list)
    where: list[str] = field(default_factory=list)
    group: list[str] = field(default_factory=list)
    order: str | None = None
    limit: int | None = None

    def need(self, table: str) -> None:
        if table != self.anchor and table not in self.tables:
            self.tables.append(table)


class RuleBackend:
    name = "rules"

    def generate(self, request: GenerationRequest) -> str | None:
        if request.history:  # deterministic: asking again would give the same answer
            return None
        try:
            return _Parser(request.schema).build()
        except Unsupported:
            return None


class _Parser:
    def __init__(self, schema: RetrievedSchema) -> None:
        self.schema = schema
        self.q = " " + re.sub(r"[?.,;!]", " ", schema.question.lower()) + " "
        self.q = re.sub(r"\s+", " ", self.q)
        self.stems = tokenize(self.q)
        self.stem_set = set(self.stems)
        self.tables = {t.name: t for t in schema.tables}
        self.nouns = self._noun_map()

    # -- vocabulary --------------------------------------------------------------------------

    def _noun_map(self) -> dict[str, str]:
        nouns: dict[str, str] = {}
        for name in self.tables:
            parts = tokenize(name.replace("_", " "))
            nouns[parts[-1]] = name
            if len(parts) > 1 and parts[0] not in nouns:
                nouns.setdefault(" ".join(parts), name)
        return nouns

    def _plain(self, table: TableInfo) -> list[ColumnInfo]:
        return [c for c in table.columns if not c.primary_key and not c.references]

    def _col_tokens(self, col: ColumnInfo) -> set[str]:
        return set(tokenize(col.name.replace("_", " "))) - _WEAK

    def _mentions(self, tokens: set[str] | None = None) -> list[tuple[int, TableInfo, ColumnInfo]]:
        """Columns whose name tokens all appear in the question (or ``tokens``), with position."""
        pool = tokens if tokens is not None else self.stem_set
        found = []
        for table in self.tables.values():
            for col in self._plain(table):
                toks = self._col_tokens(col)
                if toks and toks <= pool and "date" not in toks:
                    pos = min((i for i, s in enumerate(self.stems) if s in toks), default=0)
                    found.append((pos, table, col))
        return found

    def _pick(self, cands: list[tuple[int, TableInfo, ColumnInfo]], prefer: str | None = None):
        """Choose among same-named columns: longest match, noun in question, retrieval score."""
        if not cands:
            return None

        def key(item: tuple[int, TableInfo, ColumnInfo]) -> tuple[float, ...]:
            _, table, col = item
            noun_hit = any(self.nouns.get(s) == table.name for s in self.stem_set)
            return (
                -len(self._col_tokens(col)),
                -(table.name == prefer),
                -noun_hit,
                -self.schema.scores.get(table.name, 0.0),
            )

        return sorted(cands, key=key)[0]

    def _subject(self, after: str) -> str:
        """First table noun after a marker phrase such as 'how many'."""
        tail = self.q.split(after, 1)[1] if after in self.q else self.q
        for word in re.findall(r"[a-z]+", tail):
            table = self.nouns.get(tokenize(word)[0])
            if table:
                return table
        raise Unsupported("no subject")

    # -- filters -----------------------------------------------------------------------------

    def _value_filters(self, plan: _Plan) -> None:
        by_col: dict[tuple[str, str], list[tuple[str, bool]]] = {}
        taken: set[str] = set()
        for table in self.tables.values():
            for col in table.columns:
                for value in col.values:
                    pat = r"\b" + re.escape(value.lower()) + r"\b"
                    m = re.search(pat, self.q)
                    if not m or (value.lower() in taken and table.name != plan.anchor):
                        continue
                    negated = bool(
                        re.search(r"\b(?:not|excluding|except)\s+(?:\w+\s+)?$", self.q[: m.start()])
                    )
                    by_col.setdefault((table.name, col.name), []).append((value, negated))
                    taken.add(value.lower())
        for (table, col), items in by_col.items():
            plan.need(table)
            ref = f"{table}.{col}"
            vals = ", ".join("'" + v.replace("'", "''") + "'" for v, _ in items)
            neg = items[0][1]
            if len(items) == 1:
                plan.where.append(f"{ref} {'<>' if neg else '='} {vals}")
            else:
                plan.where.append(f"{ref} {'NOT IN' if neg else 'IN'} ({vals})")

    def _numeric_filters(self, plan: _Plan) -> None:
        for op, pat in ((">", _GT), ("<", _LT)):
            for m in re.finditer(rf"\b{pat}\s+{_NUM}", self.q):
                before = self.q[: m.start()]
                words = set(tokenize(before))
                cands = [
                    (pos, t, c)
                    for pos, t, c in self._mentions(words)
                    if c.type.upper() in {"REAL", "INTEGER"}
                ]
                picked = self._pick(cands, prefer=plan.anchor)
                if picked is None:
                    raise Unsupported("numeric filter without a column")
                _, table, col = picked
                plan.need(table.name)
                plan.where.append(f"{table.name}.{col.name} {op} {m.group(1).lstrip('$')}")

    def _date_col(self, plan: _Plan) -> str:
        order = [plan.anchor, *plan.tables]
        verbs = " ".join(self.stems)
        for name in order:
            cols = [c for c in self.tables[name].columns if "date" in c.name]
            if not cols:
                continue
            for c in cols:
                if c.name.startswith("signup") and "sign" in verbs:
                    return f"{name}.{c.name}"
            plan.need(name)
            return f"{name}.{cols[0].name}"
        raise Unsupported("no date column")

    def _date_filters(self, plan: _Plan) -> None:
        month = re.search(r"\b(" + "|".join(_MONTHS) + r")\s+(20\d\d)\b", self.q)
        year = re.search(r"\b(20\d\d)\b", self.q)
        if month:
            col = self._date_col(plan)
            plan.where.append(
                f"strftime('%Y-%m', {col}) = '{month.group(2)}-{_MONTHS[month.group(1)]:02d}'"
            )
        elif year:
            col = self._date_col(plan)
            plan.where.append(f"strftime('%Y', {col}) = '{year.group(1)}'")

    def _filters(self, plan: _Plan) -> None:
        self._value_filters(plan)
        self._numeric_filters(plan)
        self._date_filters(plan)

    # -- measures ----------------------------------------------------------------------------

    def _glossary_measure(self, plan_anchor: bool = True) -> tuple[str, list[str]] | None:
        g = self.schema.glossary
        if "revenue" in g:
            return "SUM(order_items.quantity * order_items.unit_price)", ["orders"]
        if "units sold" in g:
            return "SUM(order_items.quantity)", ["orders"]
        return None

    def _agg_column(self) -> tuple[str, TableInfo, ColumnInfo]:
        agg_words = [
            ("AVG", r"\b(?:average|avg|mean)\b"),
            ("MAX", r"\b(?:highest|maximum|max|largest|most expensive)\b"),
            ("MIN", r"\b(?:lowest|minimum|min|smallest|cheapest)\b"),
            ("SUM", r"\b(?:total|sum of)\b"),
        ]
        for fn, pat in agg_words:
            m = re.search(pat, self.q)
            if not m:
                continue
            after = set(tokenize(self.q[m.end() :]))
            cands = [
                (p, t, c)
                for p, t, c in self._mentions(after)
                if c.type.upper() in {"REAL", "INTEGER"}
            ]
            picked = self._pick(cands)
            if picked:
                return fn, picked[1], picked[2]
        raise Unsupported("no aggregate")

    # -- dimensions --------------------------------------------------------------------------

    def _dimension(self, plan: _Plan) -> str | None:
        m = re.search(r"\b(?:per|by|for each|in each|each)\s+((?:[a-z]+\s*){1,3})", self.q)
        if not m:
            return None
        words = []
        for w in m.group(1).split():
            if w in _STOP_DIM:
                break
            words.append(w)
        toks = {tokenize(w)[0] for w in words}
        if toks & {"year", "month"}:
            col = self._date_col(plan)
            fmt = "%Y" if "year" in toks else "%Y-%m"
            return f"strftime('{fmt}', {col})"
        picked = self._pick(self._mentions(toks), prefer=plan.anchor)
        if picked is None:
            if toks & set(self.nouns):  # "placed by customers": a join, not a grouping
                return None
            raise Unsupported("unknown dimension")
        _, table, col = picked
        plan.need(table.name)
        return f"{table.name}.{col.name}"

    # -- templates ---------------------------------------------------------------------------

    def build(self) -> str:
        for pat in _UNSUPPORTED:
            if re.search(pat, self.q):
                raise Unsupported(pat)
        plan = (
            self._top_n()
            or self._glossary_query()
            or self._count_query()
            or self._agg_query()
            or self._list_query()
        )
        return self._render(plan)

    def _finish(self, plan: _Plan, with_filters: bool = True) -> _Plan:
        if with_filters:
            self._filters(plan)
        return plan

    def _glossary_query(self) -> _Plan | None:
        measure = self._glossary_measure()
        if measure is None:
            return None
        expr, extra = measure
        plan = _Plan("order_items", [])
        for t in extra:
            plan.need(t)
        plan.where.append("orders.status <> 'Cancelled'")
        dim = self._dimension(plan)
        self._filters(plan)
        plan.select = [f"{dim}, {expr}"] if dim else [expr]
        if dim:
            plan.group = [dim]
        return plan

    def _count_query(self) -> _Plan | None:
        marker = next((m for m in ("how many", "number of") if m in self.q), None)
        if marker is None:
            return None
        plan = _Plan(self._subject(marker), [])
        dim = self._dimension(plan)
        self._filters(plan)
        plan.select = [f"{dim}, COUNT(*)"] if dim else ["COUNT(*)"]
        if dim:
            plan.group = [dim]
        return plan

    def _agg_query(self) -> _Plan | None:
        try:
            fn, table, col = self._agg_column()
        except Unsupported:
            return None
        plan = _Plan(table.name, [])
        dim = self._dimension(plan)
        self._filters(plan)
        expr = f"{fn}({table.name}.{col.name})"
        plan.select = [f"{dim}, {expr}"] if dim else [expr]
        if dim:
            plan.group = [dim]
        return plan

    def _name_col(self, table: str) -> str | None:
        for c in self.tables[table].columns:
            if "name" in self._col_tokens(c):
                return f"{table}.{c.name}"
        return None

    def _list_query(self) -> _Plan | None:
        ids = re.search(r"\b([a-z]+) ids?\b", self.q)
        select: list[str] = []
        anchor: str | None = None
        if ids and self.nouns.get(tokenize(ids.group(1))[0]):
            anchor = self.nouns[tokenize(ids.group(1))[0]]
            pk = next(c.name for c in self.tables[anchor].columns if c.primary_key)
            select = [f"{anchor}.{pk}"]
        else:
            named = [(p, t, c) for p, t, c in self._mentions() if "name" in self._col_tokens(c)]
            if named:
                _, t, c = sorted(named, key=lambda x: x[0])[0]
                anchor, select = t.name, [f"{t.name}.{c.name}"]
        if anchor is None:
            raise Unsupported("no template")
        plan = _Plan(anchor, select)
        self._filters(plan)
        if not plan.where:
            raise Unsupported("list without a filter")
        return plan

    def _top_n(self) -> _Plan | None:
        q = self.q
        # "top 3 product categories by revenue"
        m = re.search(r"\btop (\d+) ([a-z ]+?) by ([a-z ]+?)(?: in | for |$)", q)
        if m:
            measure = self._glossary_measure()
            if measure is None:
                raise Unsupported("top-n measure")
            plan = _Plan("order_items", [])
            plan.need("orders")
            plan.where.append("orders.status <> 'Cancelled'")
            toks = {tokenize(w)[0] for w in m.group(2).split()}
            picked = self._pick(self._mentions(toks))
            if picked is None:
                raise Unsupported("top-n dimension")
            plan.need(picked[1].name)
            dim = f"{picked[1].name}.{picked[2].name}"
            self._filters(plan)
            plan.select = [dim, measure[0]]
            plan.group = [dim]
            plan.order, plan.limit = f"{measure[0]} DESC", int(m.group(1))
            return plan
        # "5 most expensive products show name and price"
        m = re.search(r"\b(\d+) most expensive ([a-z]+)", q)
        if m:
            table = self.nouns.get(tokenize(m.group(2))[0])
            price = (
                next((c for c in self.tables[table].columns if "price" in c.name), None)
                if table
                else None
            )
            if not (table and price):
                raise Unsupported("expensive")
            cols = [self._name_col(table) or f"{table}.{price.name}", f"{table}.{price.name}"]
            plan = _Plan(table, cols)
            plan.order, plan.limit = f"{table}.{price.name} DESC", int(m.group(1))
            return plan
        # "which 3 customers have the most orders"
        m = re.search(r"\bwhich (\d+) ([a-z]+) (?:have|has) the most ([a-z]+)", q)
        if m:
            dim_t = self.nouns.get(tokenize(m.group(2))[0])
            subj = self.nouns.get(tokenize(m.group(3))[0])
            fk = (
                next(
                    (
                        c
                        for c in self.tables[subj].columns
                        if c.references and c.references[0] == dim_t
                    ),
                    None,
                )
                if subj and dim_t
                else None
            )
            if fk is None:
                raise Unsupported("top-n fk")
            ref = f"{subj}.{fk.name}"
            plan = _Plan(subj, [f"{ref}, COUNT(*)"], group=[ref])
            plan.order, plan.limit = "COUNT(*) DESC", int(m.group(1))
            return plan
        # "which country has the most customers" / "which product has sold the most units"
        m = re.search(
            r"\bwhich ([a-z]+) (?:has|have) (?:sold )?the most ([a-z ]+?)(?: return| show|$)", q
        )
        if m:
            noun = m.group(1)
            measure = self._glossary_measure()
            dim_col = self._pick(self._mentions({tokenize(noun)[0]}))
            dim_table = self.nouns.get(tokenize(noun)[0])
            if measure and dim_table and dim_table in self.tables:
                plan = _Plan("order_items", [])
                plan.need("orders")
                plan.need(dim_table)
                plan.where.append("orders.status <> 'Cancelled'")
                pk = next(c.name for c in self.tables[dim_table].columns if c.primary_key)
                plan.select = [self._name_col(dim_table) or f"{dim_table}.{pk}"]
                plan.group = [f"{dim_table}.{pk}"]
                plan.order, plan.limit = f"{measure[0]} DESC", 1
                return plan
            subj = self._subject("the most")
            if dim_col is None:
                raise Unsupported("top-1 dimension")
            ref = f"{dim_col[1].name}.{dim_col[2].name}"
            plan = _Plan(subj, [f"{ref}, COUNT(*)"], group=[ref])
            plan.need(dim_col[1].name)
            plan.order, plan.limit = "COUNT(*) DESC", 1
            return plan
        return None

    # -- rendering ---------------------------------------------------------------------------

    def _render(self, plan: _Plan) -> str:
        sql = f"SELECT {', '.join(plan.select)} FROM {plan.anchor}"
        sql += self._joins(plan)
        if plan.where:
            sql += " WHERE " + " AND ".join(plan.where)
        if plan.group:
            sql += " GROUP BY " + ", ".join(plan.group)
        if plan.order:
            sql += f" ORDER BY {plan.order}"
        if plan.limit:
            sql += f" LIMIT {plan.limit}"
        return sql

    def _joins(self, plan: _Plan) -> str:
        edges: dict[str, list[tuple[str, str]]] = {}
        for a, ac, b, bc in self.schema.joins:
            edges.setdefault(a, []).append((b, f"{a}.{ac} = {b}.{bc}"))
            edges.setdefault(b, []).append((a, f"{a}.{ac} = {b}.{bc}"))
        joined, clauses = {plan.anchor}, []
        for target in plan.tables:
            if target in joined:
                continue
            path = self._path(edges, joined, target)
            for node, on in path:
                if node not in joined:
                    joined.add(node)
                    clauses.append(f" JOIN {node} ON {on}")
        return "".join(clauses)

    @staticmethod
    def _path(
        edges: dict[str, list[tuple[str, str]]], start: set[str], target: str
    ) -> list[tuple[str, str]]:
        queue: deque[tuple[str, list[tuple[str, str]]]] = deque((s, []) for s in sorted(start))
        seen = set(start)
        while queue:
            node, path = queue.popleft()
            if node == target:
                return path
            for nxt, on in edges.get(node, []):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append((nxt, [*path, (nxt, on)]))
        raise Unsupported(f"no join path to {target}")
