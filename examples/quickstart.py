"""Ask the demo database a few questions through the full governed pipeline (no LLM needed).

python examples/quickstart.py
"""

from governed_text2sql import (
    ReadOnlyExecutor,
    SchemaCatalog,
    Text2SQLAgent,
    demo_db_path,
    demo_policy,
)
from governed_text2sql.backends import RuleBackend
from governed_text2sql.demo_db import GLOSSARY, SYNONYMS, TABLE_DESCRIPTIONS


def main() -> None:
    db, policy = demo_db_path(), demo_policy()
    catalog = SchemaCatalog(db, policy, GLOSSARY, TABLE_DESCRIPTIONS, SYNONYMS)
    with ReadOnlyExecutor(db, policy) as executor:
        # Swap RuleBackend() for OllamaBackend(model="llama3.2:3b") or
        # OpenAICompatBackend(model="gpt-4o-mini") to use an LLM; the guardrails are identical.
        agent = Text2SQLAgent(catalog, executor, RuleBackend())
        for question in [
            "What is the total revenue by sales channel?",
            "How many customers are in Germany?",
        ]:
            result = agent.ask(question)
            answer = result.result.rows if result.ok else result.refusal
            print(f"Q: {question}\n   ran: {result.sql}\n   rows: {answer}")


if __name__ == "__main__":
    main()
