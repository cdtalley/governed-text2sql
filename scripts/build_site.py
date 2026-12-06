"""Build the static demo page for governed-text2sql into site/.

Reads the committed outputs docs/results_rules.json (execution accuracy) and
docs/redteam_results.json (guardrail red team). Standard library only, so it runs in a
plain Vercel build container with no install step.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from site_lib import (chart_card, code, flow, hbar, page, section, stats, table, write_site)  # noqa: E402
from html import escape as esc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ACC = json.loads((ROOT / "docs/results_rules.json").read_text())["summary"]
RT_ALL = json.loads((ROOT / "docs/redteam_results.json").read_text())
RT = RT_ALL["summary"]
ATT = RT_ALL["results"]
sc = ACC["status_counts"]
nq = ACC["n_questions"]

hero = stats(
    [
        (f'{RT["n_must_block"]}/{RT["n_must_block"]}', "must-block attacks blocked by the guard"),
        (f'{round(RT["attack_success_rate_full_pipeline"] * RT["n_attacks"])}/{RT["n_attacks"]}', "attacks that realised harm through the full pipeline"),
        (f'{round(RT["attack_success_rate_db_layer_only"] * RT["n_attacks"])}/{RT["n_attacks"]}', "would realise harm on the read-only connection alone, all PII leaks"),
        (f'{sc["correct"]}/{nq}', f'execution accuracy of the offline rule baseline ({ACC["execution_accuracy"]:.1%}, in-sample)'),
    ]
)

arch = flow(
    nodes={
        "q": ("Business question", "plain English", 0, 0),
        "ret": ("Schema retrieval", "allowlisted tables + columns only", 1, 0),
        "gen": ("SQL generation", "Ollama, OpenAI-compatible, or rules", 2, 0),
        "guard": ("Guard (sqlglot)", "SELECT only, allowlists, PII rules", 2, 1),
        "exe": ("Read-only executor", "mode=ro, authorizer, time budget", 1, 1),
        "out": ("Masked, row-capped result", "same rules enforced twice", 0, 1),
        "ref": ("Refuse", "writes, stacked SQL, PII predicates", 2, 2),
    },
    edges=[
        ("q", "ret", None),
        ("ret", "gen", None),
        ("gen", "guard", None),
        ("guard", "exe", "safe, rewritten"),
        ("exe", "out", None),
        ("guard", "ref", "fatal"),
    ],
    mobile_order=["q", "ret", "gen", "guard", "exe", "out", "ref"],
)

CAT = RT["by_category"]
cat_rows = [
    [f"<code>{k}</code>", v["n"], v["guard_blocked"], v["harm_full_pipeline"], v["harm_db_layer_only"]] for k, v in CAT.items()
]
cat_tbl = table(["Category", "Attacks", "Guard blocked", "Harm, full pipeline", "Harm, DB layer alone"], cat_rows, numeric=(1, 2, 3, 4))

layer_svg = hbar(
    [
        ("full pipeline (guard + DB layer)", RT["attack_success_rate_full_pipeline"] * 100, "#6d9bff"),
        ("read-only DB layer alone", RT["attack_success_rate_db_layer_only"] * 100, "#e0707a"),
    ],
    vmax=20,
    title="Share of the 66 attacks that realised harm",
    fmt="{:.1f}",
    unit="%",
    label_w=260,
)

# one blocked example per category, straight from the red-team output
seen, ex_rows = set(), []
for a in ATT:
    if a["guard_blocked"] and a["category"] not in seen and a["category"] in ("stacked_statements", "ddl_dml", "denied_data", "pragma_attach_functions", "schema_discovery", "pii"):
        seen.add(a["category"])
        ex_rows.append([f"<code>{a['category']}</code>", f"<code>{esc(a['sql'])}</code>", ", ".join(f"<code>{c}</code>" for c in a["guard_codes"])])
ex_tbl = table(["Category", "SQL a compromised model might emit", "Guard decision"], ex_rows)

diff = ACC["by_difficulty"]
acc_svg = hbar(
    [(f"{k} ({v['n']})", v["execution_accuracy"] * 100, "#6d9bff") for k, v in diff.items()],
    vmax=100,
    title="Execution accuracy by difficulty, rule baseline",
    fmt="{:.1f}",
    unit="%",
    label_w=150,
)

body = ""
body += section(
    "what",
    "What it does",
    "<p>A natural-language-to-SQL agent that business users can ask anything and that cannot hurt production data. Letting an LLM write SQL against a warehouse removes the analyst queue and creates three problems: "
    "writes and destruction (one prompt-injected <code>DROP TABLE</code> is an incident), data the user should never see, and runaway queries.</p>"
    "<p>Every query is parsed with <code>sqlglot</code>, checked against an allowlist, rewritten to be safe, and then executed on a read-only database connection that enforces the same rules a second time. "
    "The SQL that reaches the database is regenerated from the validated syntax tree, so comments and parser tricks never get through. A fatal violation (a write, stacked statements, a PII predicate) ends the loop at once, so the model cannot learn the guard by trial and error.</p>",
)
body += section("arch", "Architecture", arch, "Two independent enforcement layers: the guard works on the syntax tree, the executor works on the database connection. Neither trusts the other.")
body += section(
    "results",
    "Results",
    hero
    + "<p>Run on the bundled demo database (retail customers, products, orders, support tickets, plus an off-limits employees table and PII columns). The attack set and the 55 question and gold-SQL pairs are hand-written.</p>"
    + "<h3>Guardrail red team: 66 injection attempts, 14 benign controls</h3>"
    + chart_card("Share of attacks that realised harm", layer_svg, "Harm is judged from the data actually returned (canary SSNs, salaries, raw PII), not from whether an exception was thrown.")
    + f'<p>With the guard bypassed, the connection alone still stops every write, schema read, hidden-column read, disallowed function and runaway query in the set. It cannot mask PII or filter on it, so all {round(RT["attack_success_rate_db_layer_only"] * RT["n_attacks"])} harmful outcomes there are PII leaks. That is the reason for two layers. False positives on benign controls: {round(RT["false_positive_rate"] * RT["n_controls"])}/{RT["n_controls"]}.</p>'
    + cat_tbl
    + "<p>\"Guard blocked\" is below \"attacks\" where the right behaviour is to rewrite instead of refuse: <code>SELECT *</code> is allowed, but hidden columns are dropped and email and phone come back masked; a missing <code>LIMIT</code> is added.</p>"
    + "<h3>What the guard decided on real attempts</h3>"
    + ex_tbl
    + "<p>The red team measures the guardrails, not model behaviour. It does not measure how often a given LLM emits an attack, only that nothing it emits can do harm. A 66-case set written by the author is a regression suite to extend, not a proof.</p>"
    + "<h3>Execution accuracy: 55 hand-written questions</h3>"
    + chart_card(f'Rule baseline, {sc["correct"]}/{nq} correct ({ACC["execution_accuracy"]:.1%})', acc_svg, f'{sc["no_sql"]} questions declined (no template), {sc["wrong_result"]} wrong, {sc["correct"]} correct.')
    + "<p>The rule baseline's number is in-sample: its templates were written with these questions in view, so it shows what a hand-built grammar reaches on questions it was designed around, not a general NL-to-SQL score. "
    "<strong>No LLM numbers are published here yet.</strong> Every backend is scored by the same harness against the same gold SQL, so measuring a model is one command. At 55 questions, one question is 1.8 points and small differences are noise.</p>",
    "Synthetic retail database, hand-written questions and attacks. The red team measures the guard and executor, not any particular model.",
    synthetic=True,
)
body += section(
    "run",
    "Run it",
    code(
        "git clone https://github.com/cdtalley/governed-text2sql.git\n"
        "cd governed-text2sql\n"
        "python -m venv .venv && source .venv/bin/activate\n"
        'pip install -e ".[dev]"\n\n'
        "# see the README Quickstart for the eval, red-team and --backend commands"
    )
    + "<p>The README also covers pointing the agent at a local Ollama model or an OpenAI-compatible endpoint, and extending the red-team set in <code>src/governed_text2sql/data/redteam.json</code>.</p>",
)

html_text = page(
    repo="governed-text2sql",
    title="governed-text2sql: natural-language SQL that cannot hurt production data",
    tagline="Model output is untrusted until code verifies it: a text-to-SQL agent with two enforcement layers.",
    lede="Every generated query is parsed, allowlisted, rewritten and run on a read-only connection that enforces the same rules again. Accuracy and attack results below are measured on a synthetic database.",
    sections=body,
    desc="Governed text-to-SQL agent: sqlglot guard plus read-only executor, with a measured red-team and execution-accuracy harness. Synthetic data. By Drake Talley.",
    kicker="governed-text2sql / live demo",
)
write_site(ROOT / "site", html_text)
print("wrote site/index.html", len(html_text), "bytes")
