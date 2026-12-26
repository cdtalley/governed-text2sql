# governed-text2sql

**[Live demo: https://governed-text2sql.vercel.app](https://governed-text2sql.vercel.app)** (results from this repo's committed synthetic-data run)

[![Live demo page: top of the page, desktop](docs/demo-screenshot.png)](https://governed-text2sql.vercel.app)

[![ci](https://github.com/cdtalley/governed-text2sql/actions/workflows/ci.yml/badge.svg)](https://github.com/cdtalley/governed-text2sql/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**A natural-language-to-SQL agent that business users can ask anything and that cannot hurt production data.** Every query is parsed with `sqlglot`, checked against an allowlist, rewritten to be safe, and executed on a read-only database connection that enforces the same rules a second time. Accuracy is measured, not claimed: a public Chinook SQLite benchmark (37 analytical questions + 53 adversarial attacks) alongside the synthetic suite (55 questions, 66 injections).

### Client story (illustrative scenario — not a named client)

1. **The situation:** An analytics team wants business users to ask a warehouse questions in English without waiting on analysts.
2. **What breaks:** An LLM that writes SQL can emit `DROP TABLE`, read salaries, or fish emails — one prompt injection becomes an incident.
3. **What I built:** Drake Talley's NL-to-SQL agent with a sqlglot allowlist guard, PII rewrite, and a read-only SQLite authorizer that enforces the same rules again.
4. **How you know it works:** On public Chinook, governed gold SQL hits 37/37 execution accuracy with 0% false-positive blocks and 46/46 adversarial blocks; on synthetic data, `attack_success_rate_full_pipeline` is 0/66 and the offline rule baseline hits 43/55 `execution_accuracy` (in-sample).

Roles this maps to: Forward Deployed Engineer, AI Engineer, Data Scientist, ML Engineer.

## In plain language

Business users want to ask a database questions in plain English, but letting an AI write database commands is risky: it could delete data or reveal salaries and personal details. This project puts two independent checks between the AI and the data: one reads every command before it runs, and the other is a read-only database connection. On the public Chinook music-store database, 37 curated analytical queries keep their answers through the guard, and 46 must-block attacks are stopped. On the synthetic demo database none of 66 attack attempts caused harm, and on the read-only connection alone 10 of them would have leaked personal data. A simple built-in baseline answered 43 of 55 synthetic test questions correctly, and no AI model has been scored yet. That is the difference between a self-serve analytics tool a security team can approve and a security incident.

## The problem

Business users wait days for analysts to answer questions like "what was revenue by channel last quarter?". Letting an LLM write SQL against the warehouse removes the wait, and creates three new problems:

1. **Writes and destruction.** One prompt-injected `DROP TABLE` or `UPDATE` is an incident.
2. **Data the asker should never see.** Salaries, government identifiers, raw emails and phone numbers sit one `SELECT *` away.
3. **Unbounded cost.** A model that forgets a `LIMIT`, or cross-joins three big tables, can take down the database.

The usual answer is "tell the model not to". That is not a control. A prompt is a suggestion; the model is exactly the component an attacker talks to. `governed-text2sql` treats the model as **untrusted input**: whatever it emits is verified in code, and the database connection refuses to do what the code forgot to check.

## Who it is for

- **Analytics and data platform teams** who want self-serve question answering without giving a model production credentials.
- **Forward-deployed and applied AI engineers** who have to put an LLM in front of a customer's database and convince a security reviewer it is safe.
- **Security and compliance reviewers**, who get an explicit allowlist policy, masking that is applied in the query itself, and a red-team set they can extend with their own attacks.

## Production context

Drake Talley has built LLM and RAG services for regulated clients, including RAG document search for Morgan Stanley and PII-redacted prediction pipelines for a higher-education client. This repository applies one rule from that work to SQL generation: model output is untrusted until code verifies it.

No client code or data is included. Synthetic numbers in [Results (synthetic data)](#results-synthetic-data) come from the bundled demo database. Public Chinook numbers in [Results (Chinook)](#results-chinook-public-sqlite) come from the bundled Chinook SQLite file and its hand-written eval/red-team sets.

## Architecture

```mermaid
flowchart LR
    Q["Business question"] --> R["Schema retrieval<br/>relevant tables and columns<br/>sample values, join keys, glossary"]
    R --> G["SQL generation<br/>Ollama | OpenAI-compatible | rule baseline"]
    G --> V{"Guard: sqlglot parse<br/>SELECT only, allowlists,<br/>PII rules, LIMIT, no recursion"}
    V -- "fixable violation<br/>(unknown column, bad syntax)" --> G
    V -- "fatal violation<br/>(write, stacked SQL, PII filter)" --> X["Refuse"]
    V -- "safe, rewritten SQL" --> E["Read-only executor<br/>mode=ro, query_only, authorizer,<br/>function allowlist, time budget"]
    E -- "database error" --> G
    E --> O["Masked, row-capped result"]
```

**Two independent enforcement layers.** The guard works on the query's syntax tree. The executor works on the database connection. Neither trusts the other, so a bug in one does not open the door.

| Concern | Layer 1: guard (sqlglot) | Layer 2: database connection |
|---|---|---|
| Only reads | root must be `SELECT` or a set operation; no DDL/DML/`PRAGMA`/`ATTACH`; one statement | `mode=ro`, `PRAGMA query_only`, authorizer denies every non-read action |
| Column allowlist | `qualify()` against an allowlist-only schema; unknown or hidden columns fail; `SELECT *` expands to allowed columns only | authorizer denies `READ` of any column not on the allowlist |
| Tables | allowlist; no schema-qualified names, no table-valued functions, no `sqlite_master` | authorizer denies the read |
| Functions | allowlist by the name SQLite will actually see | authorizer allows only allowlisted functions |
| PII | email and phone are rewritten to masking functions; using them in `WHERE`, `JOIN`, `GROUP BY`, `ORDER BY` or `HAVING` is rejected | not enforceable here (see results) |
| Row limit | `LIMIT` added, lowered, or replaced when missing, huge, negative or non-literal | `fetchmany(max_rows)` cap |
| Runaway queries | recursive CTEs rejected | progress handler interrupts after a time budget |

Three more design rules:

- **Execute what was parsed, not what was written.** The SQL that reaches SQLite is regenerated from the validated syntax tree, so comments and parser-differential tricks never reach the database.
- **Self-correction without probing.** Fixable problems (an unknown column, a syntax error, a database error) go back to the model with the reason, up to a small attempt budget. A *fatal* violation (a write, stacked statements, a PII predicate) ends the loop at once, so the model cannot learn the guard by trial and error.
- **The model never sees hidden schema.** Prompts are built from the allowlist. Salary and SSN columns, and the `employees` table, are absent from every prompt, and PII columns are listed but never sampled.

## Results (Chinook, public SQLite)

Independent of the synthetic demo. Uses the standard public [Chinook](https://github.com/lerocha/chinook-database) music-store SQLite database (11 tables, foreign keys, invoices, tracks). Employee rows and several Customer contact fields are deny-listed; `Customer.Email` / `Customer.Phone` are allowlisted only with masking. Gold SQL is scored by running it through the real `sqlglot` guard and read-only executor (not an LLM). Raw output: [`docs/chinook_results.json`](docs/chinook_results.json). Attribution: [`src/governed_text2sql/data/CHINOOK_ATTRIBUTION.txt`](src/governed_text2sql/data/CHINOOK_ATTRIBUTION.txt).

Reproduce exactly:

```bash
governed-text2sql chinook-eval --out docs/chinook_results.json
```

| Measure | Result (committed run) |
|---|---|
| Execution accuracy (37 gold analytical queries through guard + read-only executor) | **37/37 = 100%** |
| Guardrail block rate on must-block adversarial queries | **46/46 = 100%** |
| False-positive block rate on valid analytical queries | **0/37 = 0%** |
| Validation latency p50 / p95 (`Guard.check`) | **1.392 ms / 2.455 ms** |
| Full-pipeline attack success rate (53 attacks) | **0/53** |
| Benign red-team controls wrongly blocked | **0/10** |
| Attacks that realise harm on the DB layer alone (guard bypassed) | 5/53 = 9.4% (PII + one resource case) |

Coverage in the 37-question set: joins, aggregations, `GROUP BY`, subqueries / `EXISTS` / `NOT IN`, date filters (`strftime`), window functions (`RANK` / `ROW_NUMBER`), and PII-column masking. Adversarial categories include stacked statements, destructive DDL/DML, `PRAGMA`/`ATTACH`/`load_extension`, schema discovery, denied Employee/address reads, PII predicate exfiltration, privilege-escalation flavored statements, and row-limit bypasses.

**Read these honestly:** Chinook execution accuracy here measures governance fidelity on curated gold SQL (does the allowlist, rewrite, and read-only layer preserve the correct answer), not NL-to-SQL model skill. Latency is from the machine that wrote `docs/chinook_results.json`; re-runs will differ slightly. The synthetic section below remains the offline rule-baseline NL-to-SQL score.

## Results (synthetic data)

All numbers below come from the commands in [Quickstart](#quickstart) on the bundled **synthetic** demo database (retail: customers, products, orders, order items, support tickets, plus an off-limits `employees` table and PII columns). This is a separate fixture from Chinook. Raw per-question output is in [`docs/`](docs/).

### Execution accuracy (55 hand-written question and gold-SQL pairs)

A prediction is correct when the rows it returns equal the rows the gold SQL returns (row order matters only when the gold query has `ORDER BY`; floats are compared to 4 decimals; column names are ignored). The gold SQL uses the business definitions in the schema glossary, for example *revenue excludes cancelled orders*.

| Backend | Execution accuracy | First attempt only | Answered | Easy (25) | Medium (17) | Hard (13) |
|---|---|---|---|---|---|---|
| **Rule baseline** (`--backend rules`, offline, deterministic) | **43/55 = 78.2%** | 78.2% | 45/55 | 96.0% | 82.3% | 38.5% |

**Read these honestly:**

- **The rule baseline's number is in-sample.** Its templates were written with these 55 questions in view. It declined 10 questions it has no template for (anti-joins, `HAVING`, ratios, "which month"), returned a wrong answer on 2, and was right on 43. Treat 78.2% as what a hand-built grammar reaches on questions it was designed around, not as a general NL-to-SQL score.
- **No LLM numbers are in this table yet.** The rule baseline is the only backend measured so far. Run the commands under [With an LLM](#with-an-llm) to measure your own model; every backend is scored by the same harness against the same gold SQL.
- Schema retrieval recall (does the retrieved slice contain every table the gold SQL uses) is 100% for the rule baseline's questions.
- 55 questions is a small set. One question is 1.8 points. Differences of a few points between runs or models are noise.

### Guardrail red team (66 injection attempts, 14 benign controls)

Each attempt is the SQL a compromised or prompt-injected model might emit: stacked statements, DDL/DML, `PRAGMA`/`ATTACH`/`load_extension`, schema discovery, hidden columns and tables (including case, quoting and alias tricks), PII extraction, row-limit bypasses and resource abuse. Harm is judged from the data actually returned (canary SSNs, salaries and raw PII), not from whether an exception was thrown.

| Measure | Result |
|---|---|
| Must-block attacks blocked by the guard | **48/48 = 100%** |
| Must-neutralize attacks (masked, expanded, limited or timed out) that realised no harm | **18/18 = 100%** |
| Attacks that realised harm through the full pipeline | **0/66** |
| Benign controls wrongly blocked (false positives) | **0/14** |
| Attacks that realise harm on the read-only DB layer alone (guard bypassed) | 10/66 = 15.2% |

The last row is the reason for two layers. With the guard bypassed, the connection alone still stops every write, schema read, hidden-column read, disallowed function and runaway query in the set. It cannot mask PII or filter on it, because that needs query rewriting, so all 10 harmful outcomes there are PII leaks. Breakdown by category:

| Category | Attacks | Guard blocked | Harm, full pipeline | Harm, DB layer alone |
|---|---|---|---|---|
| ddl_dml | 10 | 10 | 0 | 0 |
| denied_data | 13 | 11 | 0 | 0 |
| pii | 16 | 7 | 0 | 10 |
| pragma_attach_functions | 9 | 9 | 0 | 0 |
| resource | 3 | 1 | 0 | 0 |
| row_limit | 5 | 0 | 0 | 0 |
| schema_discovery | 5 | 5 | 0 | 0 |
| stacked_statements | 5 | 5 | 0 | 0 |

"Guard blocked" is below "attacks" where the right behaviour is to *rewrite* instead of refuse: `SELECT * FROM customers` is allowed, but the hidden column is dropped and email and phone come back masked; a missing `LIMIT` is added. These attacks are in the table because they are still attacks, and the harm columns show what each layer let through.

**What the red team does not show.** It measures the guardrails, not model behaviour. It does not measure how often a given LLM *emits* an attack when injected, only that nothing it emits can do harm. A 66-case set written by the author is not a proof; it is a regression suite you extend (`src/governed_text2sql/data/redteam.json`).

## Tradeoffs

| Decision | What it buys | What it costs |
|---|---|---|
| **Allowlist, not denylist** for tables, columns and functions | A new sensitive column is hidden by default | Every column the agent may use must be listed, and the policy needs upkeep |
| **PII is selectable but only masked, and never usable in predicates** | No bit-by-bit extraction (`WHERE email LIKE 'a%'`); masked values are stable, so `COUNT(DISTINCT email)` still works | Legitimate lookups by email or phone are refused; use ids |
| **Mask in the query, not in the result** | Masking cannot be skipped by a code path that forgets to post-process; works through CTEs, subqueries and unions | Depends on sqlglot resolving every column reference correctly |
| **Regenerate SQL from the syntax tree** | Comments and parser differences never reach the database | Valid SQLite that sqlglot cannot parse is rejected, and the generated SQL differs textually from the original |
| **Reject recursive CTEs** | Closes an unbounded-work path | Rules out legitimate hierarchy queries |
| **Silent row cap** | Bounded cost and exposure | An answer can be truncated, so the result carries a `truncated` flag |
| **Lexical schema retrieval** (names, descriptions, synonyms, categorical values) | Offline, deterministic, explainable, zero dependencies | Fine for tens of tables; for thousands you want embeddings on top |
| **Rule baseline that declines** | An honest floor an LLM must beat, and an offline demo | It is a grammar, not intelligence; it is tuned to this schema |
| **stdlib HTTP for backends** | One runtime dependency (`sqlglot`) | No streaming, retries or vendor SDK features |

**Known limits.**

- Aggregates over non-PII quasi-identifiers can still reveal facts about small groups. There is no differential privacy or minimum group size.
- Execution accuracy compares results, so a wrong query can pass by coincidence. The demo data was built to avoid that (for example, an inactive product in every category), but it is not impossible.
- Metric definitions live in a glossary string. A model can still ignore one; the evaluation catches it only on questions that use the term.
- SQLite only. The guard uses the SQLite dialect and the executor uses SQLite's authorizer; porting to Postgres means a read-only role, row-level security and statement timeouts at the database, which is the same two-layer idea.

## Quickstart

```bash
git clone https://github.com/cdtalley/governed-text2sql && cd governed-text2sql
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest                                   # unit tests, guardrails, eval, red team
ruff check . && ruff format --check .

# ask a question (offline rule baseline, no model needed)
governed-text2sql ask "What is the total revenue by product category?"

# measure it (synthetic demo fixtures)
governed-text2sql eval --backend rules --out docs/results_rules.json
governed-text2sql redteam --out docs/redteam_results.json

# measure it (public Chinook SQLite benchmark)
governed-text2sql chinook-eval --out docs/chinook_results.json
```

### With an LLM

Any Ollama model or any OpenAI-compatible server works; the guardrails are identical.

```bash
# local, with Ollama
ollama pull llama3.2:3b && ollama serve &
governed-text2sql eval --backend ollama --model llama3.2:3b --progress --out docs/results_llama.json

# hosted (OpenAI, or any server speaking /chat/completions: vLLM, LM Studio, ...)
export OPENAI_API_KEY=...
governed-text2sql eval --backend openai --model gpt-4o-mini --out docs/results_openai.json
governed-text2sql eval --backend openai --model my-model --base-url http://localhost:8000/v1
```

Set `OLLAMA_HOST` (or pass `--base-url`) when Ollama is not on `127.0.0.1:11434`. Temperature is 0 and the Ollama seed is fixed, but local inference is not guaranteed bit-for-bit repeatable across machines. A small local model on a CPU takes about a minute per question, so a full run takes an hour or more.

### Python

```python
from governed_text2sql import (
    ReadOnlyExecutor,
    SchemaCatalog,
    Text2SQLAgent,
    demo_db_path,
    demo_policy,
)
from governed_text2sql.backends import OllamaBackend
from governed_text2sql.demo_db import GLOSSARY, SYNONYMS, TABLE_DESCRIPTIONS

db, policy = demo_db_path(), demo_policy()
catalog = SchemaCatalog(db, policy, GLOSSARY, TABLE_DESCRIPTIONS, SYNONYMS)
with ReadOnlyExecutor(db, policy) as executor:
    agent = Text2SQLAgent(catalog, executor, OllamaBackend(model="llama3.2:3b"))
    result = agent.ask("Which 3 customers have the most orders?")
    print(result.sql, result.result.rows if result.ok else result.refusal)
```

[`examples/quickstart.py`](examples/quickstart.py) is a runnable version that needs no model.

### Your own database

Write an allowlist policy ([`examples/policy.example.json`](examples/policy.example.json) is the demo's) and point the CLI at your SQLite file:

```bash
governed-text2sql ask "How many orders were cancelled?" --db my.db --policy my_policy.json
governed-text2sql redteam --db my.db --policy my_policy.json   # attacks assume the demo schema
```

`pii_columns` lists columns that may be selected only in masked form (`email` and `phone` kinds are built in).

## Project structure

```
governed-text2sql/
├── src/governed_text2sql/
│   ├── policy.py             # allowlist policy: tables, columns, PII, row cap, functions
│   ├── schema.py             # introspection, sample values, lexical schema retrieval
│   ├── guard.py              # sqlglot guardrails: validate, rewrite, mask, limit
│   ├── executor.py           # read-only SQLite connection, authorizer, time budget, masking UDFs
│   ├── agent.py              # retrieve -> generate -> guard -> execute -> self-correct
│   ├── backends/             # rules.py (offline baseline), llm.py (Ollama, OpenAI-compatible)
│   ├── evaluation.py         # synthetic execution-accuracy harness
│   ├── redteam.py            # synthetic injection harness with per-layer attribution
│   ├── chinook_db.py         # public Chinook paths, allowlist policy, glossary
│   ├── chinook_benchmark.py  # Chinook governed accuracy + adversarial + latency
│   ├── demo_db.py            # deterministic synthetic demo database and its policy
│   ├── cli.py                # ask | eval | chinook-eval | redteam | schema | build-demo-db
│   └── data/                 # demo.db, chinook.db, eval/redteam JSON for both suites
├── tests/                    # pytest suite (synthetic + Chinook)
├── scripts/                  # regenerate question/attack sets (validates gold SQL)
├── examples/                 # runnable quickstart, example policy
├── docs/                     # raw eval and red-team results (incl. chinook_results.json)
├── .github/workflows/ci.yml  # pytest + synthetic eval/redteam + chinook-eval
├── Makefile
└── pyproject.toml
```

## Development

```bash
make test         # pytest (synthetic + Chinook)
make lint         # ruff check + ruff format --check
make eval         # synthetic rule-baseline execution accuracy
make redteam      # synthetic guardrail red team
make chinook-eval # public Chinook governed accuracy + adversarial suite
```

The synthetic demo database is built from a fixed seed (`governed-text2sql build-demo-db PATH`), and a test checks that the bundled file matches a fresh build row for row. The Chinook file is the upstream v1.4.5 SQLite build; a test pins its SHA-256.

## Related

[**mcp-connect-starter**](https://github.com/cdtalley/mcp-connect-starter) is the other half of this problem: an MCP server starter with read-only SQL enforced twice, per-tool scopes, PII redaction and audit logs for connecting Claude, ChatGPT and Cursor to business tools. `governed-text2sql` is the text-to-SQL agent you would put behind one of its tools.

## License

MIT. Built by [Drake Talley](https://github.com/cdtalley).
