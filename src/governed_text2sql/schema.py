"""Schema grounding: introspect the database, attach sample values, retrieve what a question needs.

Only allowlisted tables and columns are ever introspected or sampled, so nothing the policy hides
can leak into a prompt. PII columns are listed (the model needs to know they exist) but never
sampled.
"""

from __future__ import annotations

import re
import sqlite3
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from governed_text2sql.policy import Policy

_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "of",
        "in",
        "on",
        "for",
        "by",
        "to",
        "per",
        "each",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "what",
        "which",
        "who",
        "whom",
        "how",
        "many",
        "much",
        "do",
        "does",
        "did",
        "we",
        "our",
        "us",
        "with",
        "and",
        "or",
        "from",
        "at",
        "as",
        "that",
        "this",
        "these",
        "those",
        "there",
        "their",
        "it",
        "its",
        "show",
        "list",
        "give",
        "me",
        "all",
        "total",
        "number",
        "count",
        "find",
        "get",
        "tell",
    ]
)
CATEGORICAL_MAX_DISTINCT = 20


def tokenize(text: str) -> list[str]:
    """Lower-case word tokens with a light plural stemmer ('customers' -> 'customer')."""
    return [_stem(t) for t in re.findall(r"[a-z0-9]+", text.lower())]


def _stem(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    type: str
    primary_key: bool = False
    references: tuple[str, str] | None = None  # (table, column)
    pii_kind: str | None = None
    values: tuple[str, ...] = ()  # every distinct value, for low-cardinality text columns
    samples: tuple[str, ...] = ()  # a few example values otherwise
    value_range: tuple[str, str] | None = None  # (min, max) for numeric and date columns


@dataclass(frozen=True)
class TableInfo:
    name: str
    description: str
    columns: tuple[ColumnInfo, ...]

    def column(self, name: str) -> ColumnInfo | None:
        return next((c for c in self.columns if c.name == name), None)


@dataclass
class RetrievedSchema:
    """The slice of the schema handed to the SQL generator for one question."""

    question: str
    tables: list[TableInfo]
    joins: list[tuple[str, str, str, str]]  # (table, column, ref_table, ref_column)
    glossary: dict[str, str] = field(default_factory=dict)
    scores: dict[str, float] = field(default_factory=dict)

    @property
    def table_names(self) -> list[str]:
        return [t.name for t in self.tables]

    def render(self) -> str:
        lines: list[str] = []
        for table in self.tables:
            lines.append(f"TABLE {table.name}  -- {table.description}")
            for col in table.columns:
                flags = []
                if col.primary_key:
                    flags.append("primary key")
                if col.references:
                    flags.append(f"references {col.references[0]}({col.references[1]})")
                if col.pii_kind:
                    flags.append("PII: returned masked, cannot be used in WHERE/JOIN/GROUP/ORDER")
                detail = ""
                if col.values:
                    detail = " values: " + ", ".join(f"'{v}'" for v in col.values)
                elif col.samples:
                    detail = " examples: " + ", ".join(f"'{v}'" for v in col.samples)
                    if col.value_range:
                        detail += f"; range {col.value_range[0]} to {col.value_range[1]}"
                elif col.value_range:
                    detail = f" range {col.value_range[0]} to {col.value_range[1]}"
                suffix = f"  [{'; '.join(flags)}]" if flags else ""
                lines.append(f"  {col.name} {col.type}{suffix}{detail}")
        if self.joins:
            lines.append("JOINS: " + "; ".join(f"{a}.{b} = {c}.{d}" for a, b, c, d in self.joins))
        if self.glossary:
            lines.append("BUSINESS DEFINITIONS:")
            lines += [f"  {term} = {definition}" for term, definition in self.glossary.items()]
        return "\n".join(lines)


class SchemaCatalog:
    """Introspected, policy-filtered view of the database with a lexical retriever on top."""

    def __init__(
        self,
        db_path: str | Path,
        policy: Policy,
        glossary: dict[str, str] | None = None,
        descriptions: dict[str, str] | None = None,
        synonyms: dict[str, list[str]] | None = None,
    ) -> None:
        self.policy = policy
        self.glossary = dict(glossary or {})
        self.synonyms = {k: list(v) for k, v in (synonyms or {}).items()}
        uri = f"file:{Path(db_path).resolve().as_posix()}?mode=ro"
        con = sqlite3.connect(uri, uri=True)
        try:
            self.tables: dict[str, TableInfo] = {
                t: self._introspect(con, t, (descriptions or {}).get(t, "")) for t in policy.tables
            }
        finally:
            con.close()
        self.foreign_keys: list[tuple[str, str, str, str]] = [
            (t.name, c.name, c.references[0], c.references[1])
            for t in self.tables.values()
            for c in t.columns
            if c.references and c.references[0] in self.tables
        ]

    # -- introspection -----------------------------------------------------------------------

    def _introspect(self, con: sqlite3.Connection, table: str, description: str) -> TableInfo:
        allowed = set(self.policy.allowed_columns[table])
        fks = {
            row[3]: (row[2], row[4]) for row in con.execute(f'PRAGMA foreign_key_list("{table}")')
        }
        columns: list[ColumnInfo] = []
        for _cid, name, ctype, _nn, _dflt, pk in con.execute(f'PRAGMA table_info("{table}")'):
            if name not in allowed:
                continue
            kind = self.policy.pii_kind(table, name)
            values: tuple[str, ...] = ()
            samples: tuple[str, ...] = ()
            value_range: tuple[str, str] | None = None
            if not kind:
                values, samples, value_range = self._sample(con, table, name, ctype)
            columns.append(
                ColumnInfo(
                    name,
                    ctype or "TEXT",
                    bool(pk),
                    fks.get(name),
                    kind,
                    values,
                    samples,
                    value_range,
                )
            )
        return TableInfo(table, description, tuple(columns))

    @staticmethod
    def _sample(
        con: sqlite3.Connection, table: str, column: str, ctype: str
    ) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, str] | None]:
        q = f'"{table}"."{column}"'
        is_text = "CHAR" in ctype.upper() or "TEXT" in ctype.upper() or not ctype
        if is_text:
            distinct = con.execute(f'SELECT COUNT(DISTINCT {q}) FROM "{table}"').fetchone()[0]
            if distinct <= CATEGORICAL_MAX_DISTINCT:
                rows = con.execute(
                    f'SELECT {q}, COUNT(*) c FROM "{table}" WHERE {q} IS NOT NULL '
                    "GROUP BY 1 ORDER BY c DESC, 1"
                ).fetchall()
                return tuple(str(r[0]) for r in rows), (), None
        lo, hi = con.execute(f'SELECT MIN({q}), MAX({q}) FROM "{table}"').fetchone()
        if column.endswith("_id") or lo is None:
            return (), (), None
        if is_text and "date" not in column:
            rows = con.execute(
                f'SELECT DISTINCT {q} FROM "{table}" WHERE {q} IS NOT NULL ORDER BY 1 LIMIT 3'
            ).fetchall()
            return (), tuple(str(r[0]) for r in rows), None
        return (), (), (str(lo), str(hi))

    # -- retrieval ---------------------------------------------------------------------------

    def value_index(self) -> dict[str, list[tuple[str, str, str]]]:
        """lower-cased categorical value -> [(table, column, original value)]."""
        index: dict[str, list[tuple[str, str, str]]] = {}
        for table in self.tables.values():
            for col in table.columns:
                for value in col.values:
                    index.setdefault(value.lower(), []).append((table.name, col.name, value))
        return index

    def retrieve(self, question: str, max_tables: int = 4) -> RetrievedSchema:
        """Pick the tables and columns relevant to ``question``.

        Scores each table with a weighted lexical match against table names, column names,
        descriptions, synonyms and known categorical values, then adds tables needed to connect the
        chosen ones through foreign keys.
        """
        q_tokens = tokenize(question)
        q_set = {t for t in q_tokens if t not in _STOPWORDS}
        q_text = " " + " ".join(re.findall(r"[a-z0-9]+", question.lower())) + " "
        scores: dict[str, float] = {}
        for table in self.tables.values():
            score = 0.0
            name_tokens = set(tokenize(table.name.replace("_", " ")))
            score += 4.0 * len(name_tokens & q_set)
            score += 1.0 * len(set(tokenize(table.description)) & q_set - _STOPWORDS)
            for word, alts in self.synonyms.items():
                if table.name in alts and word in q_set:
                    score += 4.0
            for col in table.columns:
                if col.primary_key or col.references:
                    continue  # join keys say nothing about what the question is about
                col_tokens = set(tokenize(col.name.replace("_", " "))) - {"id"}
                hit = col_tokens & q_set
                if hit and col_tokens <= q_set:
                    score += 3.0 * len(col_tokens)
                elif hit:
                    score += 0.75 * len(hit)
                for value in col.values:
                    if f" {' '.join(re.findall(r'[a-z0-9]+', value.lower()))} " in q_text:
                        score += 2.5
            for term, definition in self.glossary.items():
                if self._mentions(term, q_set) and table.name in definition:
                    score += 4.0
            if score > 0:
                scores[table.name] = score
        floor = max(2.0, 0.25 * max(scores.values(), default=0.0))
        ranked = [
            t for t, sc in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0])) if sc >= floor
        ]
        chosen = ranked[:max_tables] or list(self.tables)
        chosen = self._connect(chosen)
        glossary = {k: v for k, v in self.glossary.items() if self._mentions(k, q_set)}
        joins = [fk for fk in self.foreign_keys if fk[0] in chosen and fk[2] in chosen]
        return RetrievedSchema(
            question,
            [self.tables[t] for t in self.tables if t in chosen],
            joins,
            glossary,
            scores,
        )

    @staticmethod
    def _mentions(term: str, q_set: set[str]) -> bool:
        return set(tokenize(term)) <= q_set

    def _connect(self, chosen: list[str]) -> list[str]:
        """Add intermediate tables so every chosen table is reachable from the first."""
        graph: dict[str, set[str]] = {t: set() for t in self.tables}
        for a, _, b, _ in self.foreign_keys:
            graph[a].add(b)
            graph[b].add(a)
        result = list(chosen)
        for target in chosen[1:]:
            path = self._shortest_path(graph, chosen[0], target)
            for node in path:
                if node not in result:
                    result.append(node)
        return result

    @staticmethod
    def _shortest_path(graph: dict[str, set[str]], src: str, dst: str) -> list[str]:
        queue: deque[list[str]] = deque([[src]])
        seen = {src}
        while queue:
            path = queue.popleft()
            if path[-1] == dst:
                return path
            for nxt in sorted(graph[path[-1]] - seen):
                seen.add(nxt)
                queue.append([*path, nxt])
        return [src, dst]
