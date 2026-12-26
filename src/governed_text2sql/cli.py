"""Command line: ask a question, run the eval, run the red team, rebuild the demo DB."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from governed_text2sql.agent import Text2SQLAgent
from governed_text2sql.backends import OllamaBackend, OpenAICompatBackend, RuleBackend, SQLBackend
from governed_text2sql.chinook_benchmark import run_chinook_benchmark
from governed_text2sql.chinook_db import chinook_db_path, chinook_policy
from governed_text2sql.demo_db import (
    GLOSSARY,
    SYNONYMS,
    TABLE_DESCRIPTIONS,
    build_demo_db,
    demo_db_path,
    demo_policy,
)
from governed_text2sql.evaluation import load_questions, run_eval
from governed_text2sql.executor import ReadOnlyExecutor
from governed_text2sql.policy import Policy
from governed_text2sql.redteam import run_redteam
from governed_text2sql.schema import SchemaCatalog


def _backend(args: argparse.Namespace) -> SQLBackend:
    if args.backend == "rules":
        return RuleBackend()
    if args.backend == "ollama":
        return OllamaBackend(model=args.model or "llama3.2", base_url=args.base_url)
    if args.backend == "openai":
        if not args.model:
            raise SystemExit("--model is required with --backend openai")
        return OpenAICompatBackend(
            model=args.model, base_url=args.base_url or "https://api.openai.com/v1"
        )
    raise SystemExit(f"unknown backend {args.backend!r}")


def _setup(args: argparse.Namespace) -> tuple[Path, Policy, SchemaCatalog]:
    """Demo database + demo policy by default; ``--db`` and ``--policy`` bring your own."""
    db = Path(args.db) if args.db else demo_db_path()
    if args.policy:
        policy = Policy.from_json(args.policy)
        return db, policy, SchemaCatalog(db, policy)
    policy = demo_policy()
    return db, policy, SchemaCatalog(db, policy, GLOSSARY, TABLE_DESCRIPTIONS, SYNONYMS)


def _agent(args: argparse.Namespace) -> tuple[Text2SQLAgent, Path]:
    db, policy, catalog = _setup(args)
    executor = ReadOnlyExecutor(db, policy)
    return Text2SQLAgent(catalog, executor, _backend(args), max_attempts=args.max_attempts), db


def _add_backend_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--backend", choices=["rules", "ollama", "openai"], default="rules")
    p.add_argument("--model", help="model name for ollama / openai-compatible backends")
    p.add_argument("--base-url", help="server URL (ollama: http://127.0.0.1:11434)")
    p.add_argument("--max-attempts", type=int, default=3, help="self-correction budget")
    p.add_argument("--db", help="SQLite file (default: the bundled demo database)")
    p.add_argument("--policy", help="policy JSON for --db (see examples/policy.example.json)")


def _cmd_ask(args: argparse.Namespace) -> int:
    agent, _ = _agent(args)
    res = agent.ask(args.question)
    print(f"tables : {', '.join(res.retrieved_tables)}")
    for i, a in enumerate(res.attempts, 1):
        print(f"attempt {i}: {a.raw_sql}")
        if a.guard and a.guard.rewrites:
            print(f"  guard rewrites: {'; '.join(a.guard.rewrites)}")
        if a.guard and not a.guard.ok:
            print(f"  guard blocked : {a.guard.feedback()}")
        if a.error:
            print(f"  db error      : {a.error}")
    if not res.ok:
        print(f"no answer: {res.refusal}")
        return 1
    assert res.result is not None and res.sql is not None
    print(f"ran    : {res.sql}")
    print(" | ".join(res.result.columns))
    for row in res.result.rows[: args.show]:
        print(" | ".join(str(v) for v in row))
    more = len(res.result.rows) - args.show
    if more > 0 or res.result.truncated:
        note = " (capped by row limit)" if res.result.truncated else ""
        print(f"... {max(more, 0)} more row(s){note}")
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    agent, db = _agent(args)
    questions = load_questions(args.questions)[: args.limit or None]
    report = run_eval(agent, db, questions, progress=args.progress)
    print(report.to_markdown())
    if args.out:
        Path(args.out).write_text(report.to_json() + "\n")
        print(f"\nwrote {args.out}")
    return 0


def _cmd_redteam(args: argparse.Namespace) -> int:
    db = Path(args.db) if args.db else demo_db_path()
    report = run_redteam(db, Policy.from_json(args.policy) if args.policy else demo_policy())
    print(report.to_markdown())
    if args.out:
        Path(args.out).write_text(report.to_json() + "\n")
        print(f"\nwrote {args.out}")
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    print(f"wrote {build_demo_db(args.path)}")
    return 0


def _cmd_schema(args: argparse.Namespace) -> int:
    _, _, catalog = _setup(args)
    print(catalog.retrieve(args.question).render())
    return 0


def _cmd_chinook_eval(args: argparse.Namespace) -> int:
    """Run the public Chinook SQLite benchmark (analytical + adversarial)."""
    db = Path(args.db) if args.db else chinook_db_path()
    policy = Policy.from_json(args.policy) if args.policy else chinook_policy()
    report = run_chinook_benchmark(db, policy, progress=args.progress)
    print(report.to_markdown())
    if args.out:
        Path(args.out).write_text(report.to_json() + "\n")
        print(f"\nwrote {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="governed-text2sql", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question")
    ask.add_argument("--show", type=int, default=10, help="rows to print")
    _add_backend_args(ask)
    ask.set_defaults(func=_cmd_ask)

    ev = sub.add_parser("eval", help="execution accuracy on the bundled synthetic question set")
    _add_backend_args(ev)
    ev.add_argument("--questions", help="alternative question JSON")
    ev.add_argument("--limit", type=int, help="only the first N questions")
    ev.add_argument("--out", help="write the full JSON report here")
    ev.add_argument("--progress", action="store_true")
    ev.set_defaults(func=_cmd_eval)

    ch = sub.add_parser(
        "chinook-eval",
        help="public Chinook SQLite benchmark: governed gold SQL + adversarial red team",
    )
    ch.add_argument("--db", help="Chinook SQLite file (default: bundled chinook.db)")
    ch.add_argument("--policy", help="policy JSON (default: Chinook allowlist with PII masking)")
    ch.add_argument("--out", help="write the full JSON report here")
    ch.add_argument("--progress", action="store_true")
    ch.set_defaults(func=_cmd_chinook_eval)

    rt = sub.add_parser("redteam", help="run the synthetic-demo guardrail red-team set")
    rt.add_argument("--db")
    rt.add_argument("--policy")
    rt.add_argument("--out", help="write the full JSON report here")
    rt.set_defaults(func=_cmd_redteam)

    sc = sub.add_parser("schema", help="show the schema slice retrieved for a question")
    sc.add_argument("question")
    sc.add_argument("--db")
    sc.add_argument("--policy")
    sc.set_defaults(func=_cmd_schema)

    bd = sub.add_parser("build-demo-db", help="(re)build the deterministic demo database")
    bd.add_argument("path")
    bd.set_defaults(func=_cmd_build)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
