"""The contract between the agent and whatever writes the SQL."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from governed_text2sql.schema import RetrievedSchema


class BackendError(RuntimeError):
    """The SQL backend failed (network error, timeout, malformed reply)."""


@dataclass(frozen=True)
class Feedback:
    """A rejected earlier attempt and why, for the self-correction loop."""

    sql: str
    reason: str


@dataclass(frozen=True)
class GenerationRequest:
    question: str
    schema: RetrievedSchema
    history: tuple[Feedback, ...] = field(default_factory=tuple)


@runtime_checkable
class SQLBackend(Protocol):
    """Anything that turns a question plus grounded schema into one SQL string."""

    name: str

    def generate(self, request: GenerationRequest) -> str | None:
        """Return a SQL string, or None when the backend cannot answer."""
        ...
