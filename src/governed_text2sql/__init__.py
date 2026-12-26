"""governed-text2sql: a natural-language-to-SQL agent that cannot hurt production data."""

from governed_text2sql.agent import AgentResult, Text2SQLAgent
from governed_text2sql.chinook_db import chinook_db_path, chinook_policy
from governed_text2sql.demo_db import build_demo_db, demo_db_path, demo_policy
from governed_text2sql.executor import QueryResult, ReadOnlyExecutor
from governed_text2sql.guard import Guard, GuardResult, Violation
from governed_text2sql.policy import Policy
from governed_text2sql.schema import SchemaCatalog

__all__ = [
    "AgentResult",
    "Guard",
    "GuardResult",
    "Policy",
    "QueryResult",
    "ReadOnlyExecutor",
    "SchemaCatalog",
    "Text2SQLAgent",
    "Violation",
    "build_demo_db",
    "chinook_db_path",
    "chinook_policy",
    "demo_db_path",
    "demo_policy",
]

__version__ = "0.1.0"
