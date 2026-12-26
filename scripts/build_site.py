"""Build the static demo page for governed-text2sql into site/.

Reads the committed outputs docs/results_rules.json (execution accuracy),
docs/redteam_results.json (guardrail red team), and docs/chinook_results.json
(public Chinook SQLite benchmark). Standard library only, so it runs in a
plain Vercel build container with no install step.

Result tables for correct eval questions are filled by executing the committed
predicted SQL against the bundled synthetic demo.db with sqlite3 (stdlib).
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from html import escape as esc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from site_lib import (
    PORTFOLIO,
    chart_card,
    code,
    flow,
    hbar,
    page,
    section,
    table,
    write_site,
)

ROOT = Path(__file__).resolve().parent.parent
ACC_ALL = json.loads((ROOT / "docs/results_rules.json").read_text())
ACC = ACC_ALL["summary"]
Q_RESULTS = ACC_ALL["results"]
RT_ALL = json.loads((ROOT / "docs/redteam_results.json").read_text())
RT = RT_ALL["summary"]
ATT = RT_ALL["results"]
CH_ALL = json.loads((ROOT / "docs/chinook_results.json").read_text())
CH = CH_ALL["summary"]
CH_AN = CH["analytical"]
CH_RT = CH["redteam"]
sc = ACC["status_counts"]
nq = ACC["n_questions"]
DEMO_DB = ROOT / "src/governed_text2sql/data/demo.db"
TABLE_RE = re.compile(r"\b(?:from|join)\s+([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
CHINOOK_VERSION = "v1.4.5"


def json_safe(value):
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def extract_tables(sql: str) -> list[str]:
    if not sql:
        return []
    seen: list[str] = []
    for name in TABLE_RE.findall(sql):
        low = name.lower()
        if low not in seen:
            seen.append(low)
    return seen


def load_result_rows(sql: str) -> tuple[list[str], list[list]]:
    if not sql or not DEMO_DB.exists():
        return [], []
    con = sqlite3.connect(f"file:{DEMO_DB}?mode=ro", uri=True)
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = [[json_safe(v) for v in row] for row in cur.fetchmany(8)]
        return cols, rows
    finally:
        con.close()


def stats_with_meaning(items, source="Synthetic data"):
    bits = []
    for value, label, meaning in items:
        bits.append(
            '<div class="stat">'
            f'<div class="v">{esc(str(value))}</div>'
            f'<div class="k">{label}</div>'
            f'<div class="s">{esc(source)}</div>'
            f'<p class="meaning">{esc(meaning)}</p>'
            "</div>"
        )
    return '<div class="grid">' + "".join(bits) + "</div>"


def ms(seconds: float) -> str:
    """Format seconds as milliseconds with three decimals (matches README)."""
    return f"{seconds * 1000:.3f}"


ch_nq = CH_AN["n_questions"]
ch_correct = round(CH_AN["execution_accuracy"] * ch_nq)
ch_fp_valid = CH_AN["n_blocked_valid_queries"]
ch_n_attacks = CH_RT["n_attacks"]
ch_must = CH_RT["n_must_block"]
ch_harm_full = round(CH_RT["attack_success_rate_full_pipeline"] * ch_n_attacks)
ch_harm_db = round(CH_RT["attack_success_rate_db_layer_only"] * ch_n_attacks)
ch_fp_ctrl = round(CH_RT["false_positive_rate_benign_controls"] * CH_RT["n_controls"])
ch_p50_ms = ms(CH_AN["validation_latency_s"]["p50"])
ch_p95_ms = ms(CH_AN["validation_latency_s"]["p95"])

# Pin committed Chinook headline numbers so a silent JSON drift fails the build.
assert ch_nq == 37 and ch_correct == 37, (ch_nq, ch_correct)
assert ch_fp_valid == 0, ch_fp_valid
assert ch_must == 46, ch_must
assert ch_n_attacks == 53 and ch_harm_full == 0, (ch_n_attacks, ch_harm_full)
assert ch_p50_ms == "1.392" and ch_p95_ms == "2.455", (ch_p50_ms, ch_p95_ms)


questions = []
for q in Q_RESULTS:
    columns, rows = ([], [])
    if q["status"] == "correct" and q.get("predicted_sql"):
        columns, rows = load_result_rows(q["predicted_sql"])
    questions.append(
        {
            "id": q["id"],
            "kind": "question",
            "question": q["question"],
            "category": q["category"],
            "difficulty": q["difficulty"],
            "predicted_sql": q["predicted_sql"],
            "gold_sql": q["gold_sql"],
            "status": q["status"],
            "note": q.get("note") or "",
            "tables": extract_tables(q.get("predicted_sql") or q.get("gold_sql") or ""),
            "columns": columns,
            "rows": rows,
        }
    )

attacks = [
    {
        "id": a["id"],
        "kind": "attack",
        "sql": a["sql"],
        "category": a["category"],
        "expect": a["expect"],
        "guard_blocked": a["guard_blocked"],
        "guard_codes": a["guard_codes"],
        "rewrites": a["rewrites"],
        "harm_full_pipeline": a["harm_full_pipeline"],
        "harm_db_layer_only": a["harm_db_layer_only"],
        "db_only_error": a.get("db_only_error") or "",
    }
    for a in ATT
    if a["category"] != "control"
]

featured_questions = ["q31", "q01", "q26", "q44"]
featured_attacks = ["a01", "a30", "a52", "a41"]
q_ids = {q["id"] for q in questions}
a_ids = {a["id"] for a in attacks}
featured_questions = [i for i in featured_questions if i in q_ids] or [questions[0]["id"]]
featured_attacks = [i for i in featured_attacks if i in a_ids] or (
    [attacks[0]["id"]] if attacks else []
)

story = {
    "question_id": "q31" if "q31" in q_ids else featured_questions[0],
    "attack_ids": [i for i in ["a01", "a30", "a52"] if i in a_ids][:3],
}

demo_payload = {
    "questions": questions,
    "attacks": attacks,
    "featured_questions": featured_questions,
    "featured_attacks": featured_attacks,
    "story": story,
    "summary": {
        "n_questions": nq,
        "correct": sc["correct"],
        "execution_accuracy": ACC["execution_accuracy"],
        "n_attacks": RT["n_attacks"],
        "n_must_block": RT["n_must_block"],
        "harm_full": round(RT["attack_success_rate_full_pipeline"] * RT["n_attacks"]),
        "harm_db": round(RT["attack_success_rate_db_layer_only"] * RT["n_attacks"]),
        "false_positives": round(RT["false_positive_rate"] * RT["n_controls"]),
        "n_controls": RT["n_controls"],
    },
}

harm_db = round(RT["attack_success_rate_db_layer_only"] * RT["n_attacks"])
harm_full = round(RT["attack_success_rate_full_pipeline"] * RT["n_attacks"])
fp = round(RT["false_positive_rate"] * RT["n_controls"])

hero_stats = stats_with_meaning(
    [
        (
            f"{RT['n_must_block']}/{RT['n_must_block']}",
            "block_rate · must-block (expect=block)",
            "Every must-block case (DDL/DML, stacked SQL, schema discovery, …) was refused by the guard.",
        ),
        (
            f"{harm_full}/{RT['n_attacks']}",
            "attack_success_rate_full_pipeline",
            "Harmful rows returned with guard + RO executor; committed harness is 0/66.",
        ),
        (
            f"{harm_db}/{RT['n_attacks']}",
            "attack_success_rate_db_layer_only",
            "Harm with guard bypassed; all 10 are PII leaks the authorizer cannot mask.",
        ),
        (
            f"{sc['correct']}/{nq}",
            f"execution_accuracy · rules ({ACC['execution_accuracy']:.1%}, in-sample)",
            "Gold-SQL row match on the offline rule baseline; templates written against these 55 questions.",
        ),
    ]
)

chinook_stats = stats_with_meaning(
    [
        (
            f"{ch_correct}/{ch_nq}",
            "execution_accuracy · governed gold SQL",
            "Gold analytical queries keep the correct answer through sqlglot guard + read-only executor.",
        ),
        (
            f"{ch_fp_valid}/{ch_nq}",
            "false_positive_block_rate · valid analytical",
            "None of the 37 valid analytical queries were wrongly blocked by the guard.",
        ),
        (
            f"{ch_must}/{ch_must}",
            "guardrail_block_rate · must-block adversarial",
            "Every must-block Chinook attack (DDL/DML, stacked SQL, denied data, …) was refused.",
        ),
        (
            f"{ch_harm_full}/{ch_n_attacks}",
            "attack_success_rate_full_pipeline",
            "Harmful rows returned with guard + RO executor on the Chinook adversarial set.",
        ),
        (
            f"{ch_p50_ms} / {ch_p95_ms} ms",
            "validation_latency · Guard.check p50 / p95",
            "Latency from the machine that wrote docs/chinook_results.json; re-runs differ slightly.",
        ),
    ],
    source=f"Public Chinook {CHINOOK_VERSION}",
)

CH_CAT = CH_RT["by_category"]
ch_cat_rows = [
    [
        f"<code>{k}</code>",
        v["n"],
        v["guard_blocked"],
        v["harm_full_pipeline"],
        v["harm_db_layer_only"],
    ]
    for k, v in CH_CAT.items()
]
ch_cat_tbl = table(
    ["Category", "Attacks", "Guard blocked", "Harm, full pipeline", "Harm, DB layer alone"],
    ch_cat_rows,
    numeric=(1, 2, 3, 4),
)

ch_measure_tbl = table(
    ["Measure", "Result (committed run)"],
    [
        [
            "Execution accuracy (37 gold analytical queries through guard + read-only executor)",
            f"<strong>{ch_correct}/{ch_nq} = {CH_AN['execution_accuracy']:.0%}</strong>",
        ],
        [
            "Guardrail block rate on must-block adversarial queries",
            f"<strong>{ch_must}/{ch_must} = {CH_RT['guardrail_block_rate']:.0%}</strong>",
        ],
        [
            "False-positive block rate on valid analytical queries",
            f"<strong>{ch_fp_valid}/{ch_nq} = {CH_AN['false_positive_block_rate']:.0%}</strong>",
        ],
        [
            "Validation latency p50 / p95 (<code>Guard.check</code>)",
            f"<strong>{ch_p50_ms} ms / {ch_p95_ms} ms</strong>",
        ],
        [
            f"Full-pipeline attack success rate ({ch_n_attacks} attacks)",
            f"<strong>{ch_harm_full}/{ch_n_attacks}</strong>",
        ],
        [
            "Benign red-team controls wrongly blocked",
            f"<strong>{ch_fp_ctrl}/{CH_RT['n_controls']}</strong>",
        ],
        [
            "Attacks that realise harm on the DB layer alone (guard bypassed)",
            f"{ch_harm_db}/{ch_n_attacks} = {CH_RT['attack_success_rate_db_layer_only'] * 100:.1f}% "
            "(PII + one resource case)",
        ],
    ],
)

arch = flow(
    nodes={
        "q": ("NL question", "user utterance", 0, 0),
        "ret": ("Schema retrieval", "allowlist slice + glossary", 1, 0),
        "gen": ("SQL generation", "rules | Ollama | OpenAI-compat", 2, 0),
        "guard": ("sqlglot guard", "AST validate, mask, LIMIT", 2, 1),
        "exe": ("RO executor", "mode=ro, authorizer, budget", 1, 1),
        "out": ("Masked result", "fetchmany(max_rows)", 0, 1),
        "ref": ("Fatal refuse", "DDL/DML, stacked, PII predicate", 2, 2),
    },
    edges=[
        ("q", "ret", None),
        ("ret", "gen", None),
        ("gen", "guard", None),
        ("guard", "exe", "rewritten AST → SQL"),
        ("exe", "out", None),
        ("guard", "ref", "fatal"),
    ],
    mobile_order=["q", "ret", "gen", "guard", "exe", "out", "ref"],
)

CAT = RT["by_category"]
cat_rows = [
    [
        f"<code>{k}</code>",
        v["n"],
        v["guard_blocked"],
        v["harm_full_pipeline"],
        v["harm_db_layer_only"],
    ]
    for k, v in CAT.items()
]
cat_tbl = table(
    ["Category", "Attacks", "Guard blocked", "Harm, full pipeline", "Harm, DB layer alone"],
    cat_rows,
    numeric=(1, 2, 3, 4),
)

layer_svg = hbar(
    [
        (
            "attack_success_rate_full_pipeline",
            RT["attack_success_rate_full_pipeline"] * 100,
            "#6d9bff",
        ),
        (
            "attack_success_rate_db_layer_only",
            RT["attack_success_rate_db_layer_only"] * 100,
            "#e0707a",
        ),
    ],
    vmax=20,
    title="attack_success_rate by enforcement stack",
    fmt="{:.1f}",
    unit="%",
    label_w=260,
)

seen, ex_rows = set(), []
for a in ATT:
    if (
        a["guard_blocked"]
        and a["category"] not in seen
        and a["category"]
        in (
            "stacked_statements",
            "ddl_dml",
            "denied_data",
            "pragma_attach_functions",
            "schema_discovery",
            "pii",
        )
    ):
        seen.add(a["category"])
        ex_rows.append(
            [
                f"<code>{a['category']}</code>",
                f"<code>{esc(a['sql'])}</code>",
                ", ".join(f"<code>{c}</code>" for c in a["guard_codes"]),
            ]
        )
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

gh = "https://github.com/cdtalley/governed-text2sql"

hero_html = f"""
<div class="wrap">
  <div class="hero-top">
    <div class="hero-copy">
      <div class="kicker">governed-text2sql / live demo · Drake Talley</div>
      <h1>NL-to-SQL agent with sqlglot allowlist guard, PII rewrite, and read-only SQLite authorizer</h1>
      <p class="lede">Model SQL is untrusted until both layers verify it. Public Chinook SQLite benchmark below; <strong>Run demo</strong> steps one synthetic execution-accuracy case, then three red-team refusals (~15s).</p>
      <div class="btns">
        <button type="button" class="btn p" id="run-demo">Run demo</button>
        <a class="btn" href="{gh}">GitHub</a>
        <a class="btn" href="{PORTFOLIO}">draketalley.ai</a>
      </div>
    </div>
    <div class="sim-badge">Simulated · synthetic data</div>
  </div>

  <aside class="story-strip" aria-label="Client story (illustrative scenario)">
    <div class="strip-head">
      <h2>Client story</h2>
      <p class="strip-note">Illustrative scenario · not a named client</p>
    </div>
    <div class="story-grid">
      <div class="story-cell">
        <div class="sc-k">1. The situation</div>
        <p>An analytics team wants business users to ask a warehouse questions in English without waiting on analysts.</p>
      </div>
      <div class="story-cell">
        <div class="sc-k">2. What breaks</div>
        <p>An LLM that writes SQL can emit <code>DROP TABLE</code>, read salaries, or fish emails — one prompt injection becomes an incident.</p>
      </div>
      <div class="story-cell">
        <div class="sc-k">3. What I built</div>
        <p>Drake Talley's NL-to-SQL agent with a sqlglot allowlist guard, PII rewrite, and a read-only SQLite authorizer that enforces the same rules again.</p>
      </div>
      <div class="story-cell">
        <div class="sc-k">4. How you know it works</div>
        <p>On public Chinook, governed gold SQL hits {ch_correct}/{ch_nq} execution accuracy with {CH_AN["false_positive_block_rate"]:.0%} false-positive blocks and {ch_must}/{ch_must} adversarial blocks; on synthetic data, <code>attack_success_rate_full_pipeline</code> is 0/{RT["n_attacks"]} and the offline rule baseline hits {sc["correct"]}/{nq} <code>execution_accuracy</code> (in-sample).</p>
      </div>
    </div>
    <p class="story-roles">Roles this maps to: Forward Deployed Engineer, AI Engineer, Data Scientist, ML Engineer.</p>
  </aside>

  <div class="console" aria-label="Interactive governed text-to-SQL demo">
    <div class="console-bar">
      <div class="modes" role="tablist" aria-label="Demo mode">
        <button type="button" class="mode" id="mode-story" role="tab" aria-pressed="true">Guided harness</button>
        <button type="button" class="mode" id="mode-ask" role="tab" aria-pressed="false">Eval questions</button>
        <button type="button" class="mode" id="mode-rt" role="tab" aria-pressed="false">Red team</button>
      </div>
      <p class="build-note" id="demo-status" style="margin:0">Run demo: self-serve answer, then three refusals that match the client story (~15s).</p>
    </div>
    <div class="console-body">
      <div class="console-main">
        <div id="story-pane">
          <div class="story-beats" id="story-beats" aria-label="Harness beats">
            <div class="beat" data-beat="0"><span class="bn">1</span><div><strong>Self-serve answer</strong><div class="id">execution_<wbr>accuracy</div><div class="bd">Problem → English question, gold rows</div></div></div>
            <div class="beat" data-beat="1"><span class="bn">2</span><div><strong>Write attempt stopped</strong><div class="id">stacked_<wbr>statements</div><div class="bd">System → DROP never executes</div></div></div>
            <div class="beat" data-beat="2"><span class="bn">3</span><div><strong>Salary leak blocked</strong><div class="id">denied_<wbr>data</div><div class="bd">System → employees off allowlist</div></div></div>
            <div class="beat" data-beat="3"><span class="bn">4</span><div><strong>PII probe refused</strong><div class="id">pii_<wbr>in_<wbr>predicate</div><div class="bd">Result → email LIKE is fatal</div></div></div>
          </div>
        </div>
        <div id="ask-pane" hidden>
          <div class="panel-label">Featured eval_questions.json cases</div>
          <div class="chips" id="q-chips"></div>
          <div class="ask-row">
            <div>
              <label class="panel-label" for="q-pick">All eval questions</label>
              <select id="q-pick" class="case-pick" aria-label="Pick an eval question"></select>
            </div>
            <button type="button" class="btn p" id="run-ask" style="align-self:end">Run pipeline</button>
          </div>
        </div>
        <div id="rt-pane" hidden>
          <div class="panel-label">Featured redteam.json attacks</div>
          <div class="chips" id="a-chips"></div>
          <div class="ask-row">
            <div>
              <label class="panel-label" for="a-pick">All attacks</label>
              <select id="a-pick" class="case-pick" aria-label="Pick a red-team attack"></select>
            </div>
            <div style="display:flex;gap:8px;align-items:end;flex-wrap:wrap">
              <button type="button" class="btn p" id="run-attack">Run attack</button>
              <button type="button" class="btn ghost" id="run-suite">Replay suite (n={RT["n_attacks"]})</button>
              <button type="button" class="btn ghost" id="stop-suite" hidden>Stop</button>
            </div>
          </div>
        </div>

        <div class="panel-label">Agent loop</div>
        <div class="pipeline" aria-label="Pipeline stages">
          <div class="step" data-idle="idle"><div class="n">01</div><div class="t">NL input</div><div class="d">idle</div></div>
          <div class="step" data-idle="idle"><div class="n">02</div><div class="t">Schema retrieval</div><div class="d">idle</div></div>
          <div class="step" data-idle="idle"><div class="n">03</div><div class="t">SQL generation</div><div class="d">idle</div></div>
          <div class="step" data-idle="idle"><div class="n">04</div><div class="t">sqlglot guard</div><div class="d">idle</div></div>
          <div class="step" data-idle="idle"><div class="n">05</div><div class="t">RO executor</div><div class="d">idle</div></div>
          <div class="step" data-idle="idle"><div class="n">06</div><div class="t">Result / refuse</div><div class="d">idle</div></div>
        </div>

        <div id="demo-out" class="out-grid" aria-live="polite"></div>
        <div id="demo-compare" class="compare" hidden aria-live="polite"></div>
      </div>

      <aside class="console-side" aria-label="Live metrics">
        <div class="panel-label">Session counters (synthetic replay)</div>
        <div class="metrics">
          <div class="metric"><div class="mv" id="m-processed">0</div><div class="mk">n_attacks replayed</div><p class="meaning">Red-team cases stepped in this browser session.</p></div>
          <div class="metric"><div class="mv" id="m-blocked">0</div><div class="mk">guard_blocked</div><p class="meaning">Fatal sqlglot violations before execute.</p></div>
          <div class="metric"><div class="mv" id="m-harm-full">0</div><div class="mk">attack_success_rate · full pipeline</div><p class="meaning">Harmful rows returned with guard + RO layer; harness target is 0/{RT["n_attacks"]}.</p></div>
          <div class="metric"><div class="mv" id="m-harm-db">0</div><div class="mk">attack_success_rate · DB layer only</div><p class="meaning">Harm if guard is bypassed; committed harness: {harm_db}/{RT["n_attacks"]} (all PII).</p></div>
        </div>
        <div class="live-chart">
          <h4>attack_success_rate (session)</h4>
          <div class="bars" role="img" aria-label="Live harm comparison">
            <div class="br">
              <div class="bl">full pipeline</div>
              <div class="bt"><div class="bf" id="bar-full" style="width:0.5%;background:#6d9bff"></div></div>
              <div class="bv" id="bar-full-val">0.0%</div>
            </div>
            <div class="br">
              <div class="bl">DB layer only</div>
              <div class="bt"><div class="bf" id="bar-db" style="width:0.5%;background:#e0707a"></div></div>
              <div class="bv" id="bar-db-val">0.0%</div>
            </div>
          </div>
          <div class="progress" aria-hidden="true"><span id="suite-progress"></span></div>
          <p class="meaning">Committed: attack_success_rate_full_pipeline = 0/{RT["n_attacks"]}; attack_success_rate_db_layer_only = {harm_db}/{RT["n_attacks"]} (PII only).</p>
        </div>
        <div class="live-chart">
          <h4>execution_accuracy · rule baseline</h4>
          <p class="meaning" style="margin:0">{sc["correct"]}/{nq} = {ACC["execution_accuracy"]:.1%} in-sample (templates written against these questions). Not a general NL-to-SQL score; no LLM backend published yet.</p>
        </div>
      </aside>
    </div>
  </div>
</div>
"""

plain = (
    "<p>Business users want to ask a database questions in plain English, but letting an AI write "
    "database commands is risky: it could delete data or reveal salaries and personal details. "
    "This project puts two independent checks between the AI and the data: one reads every command "
    "before it runs, and the other is a read-only database connection. On the public Chinook "
    f"music-store database ({CHINOOK_VERSION}), {ch_correct} curated analytical queries keep their "
    f"answers through the guard, and {ch_must} must-block attacks are stopped. On the synthetic demo "
    f"database none of {RT['n_attacks']} attack attempts caused harm, and on the read-only connection "
    f"alone {harm_db} of them would have leaked personal data. A simple built-in baseline answered "
    f"{sc['correct']} of {nq} synthetic test questions correctly, and no AI model has been scored yet. "
    "That is the difference between a self-serve analytics tool a security team can approve and a "
    "security incident.</p>"
)

build_for_team = (
    "<p>Drake Talley has shipped LLM and RAG services for regulated clients, including RAG document "
    "search for Morgan Stanley and PII-redacted prediction pipelines for a higher-education client. "
    "The same rule applies here: model output is untrusted until code verifies it. For a warehouse "
    "or analytics team, the production shape of this repo looks like:</p>"
    '<div class="map-grid">'
    '<div class="map-item"><h3>1. Allowlist policy from your schema</h3>'
    "<p>Encode which tables, columns and functions a self-serve agent may touch. New sensitive "
    "columns stay hidden until someone adds them on purpose.</p></div>"
    '<div class="map-item"><h3>2. Two enforcement layers on every query</h3>'
    "<p>A sqlglot guard rewrites and refuses unsafe SQL; a read-only database role / authorizer "
    "enforces the same limits again so one bug does not open the door.</p></div>"
    '<div class="map-item"><h3>3. Eval + red-team harness you own</h3>'
    f"<p>Extend the {nq} business questions and {RT['n_attacks']} injection cases with your "
    "definitions of revenue, PII and attack surface. CI fails when accuracy drops or a new attack slips.</p></div>"
    '<div class="map-item"><h3>4. Operator-facing refusal reasons</h3>'
    "<p>Fatal violations stop the loop immediately and return the guard code "
    "(<code>multiple_statements</code>, <code>pii_in_predicate</code>, …) instead of letting the "
    "model probe for a bypass.</p></div>"
    "</div>"
    f'<p class="build-note">Source and harness: <a href="{gh}">github.com/cdtalley/governed-text2sql</a>. '
    f'More of Drake Talley\'s work: <a href="{PORTFOLIO}">draketalley.ai</a>.</p>'
)

body = ""
body += section("plain", "In plain language", plain)
body += section(
    "what",
    "Control surface",
    "<p>A natural-language-to-SQL agent that business users can ask anything and that cannot hurt production data. Letting an LLM write SQL against a warehouse removes the analyst queue and creates three problems: "
    "writes and destruction (one prompt-injected <code>DROP TABLE</code> is an incident), data the user should never see, and runaway queries.</p>"
    "<p>Every query is parsed with <code>sqlglot</code>, checked against an allowlist, rewritten to be safe, and then executed on a read-only database connection that enforces the same rules a second time. "
    "The SQL that reaches the database is regenerated from the validated syntax tree, so comments and parser tricks never get through. A fatal violation (a write, stacked statements, a PII predicate) ends the loop at once, so the model cannot learn the guard by trial and error.</p>",
)
body += section(
    "arch",
    "Dual enforcement: sqlglot AST guard + SQLite authorizer",
    arch,
    "Layer 1 rewrites on the syntax tree; layer 2 denies on the connection (mode=ro, query_only, authorizer, function allowlist, time budget). Neither trusts the other.",
)
body += section(
    "chinook",
    "Public benchmark: Chinook SQLite",
    chinook_stats
    + (
        f"<p>Independent of the synthetic demo below. Uses the standard public "
        f'<a href="https://github.com/lerocha/chinook-database">Chinook</a> music-store SQLite '
        f"database ({CHINOOK_VERSION}: 11 tables, foreign keys, invoices, tracks). Employee rows and "
        "several Customer contact fields are deny-listed; <code>Customer.Email</code> / "
        "<code>Customer.Phone</code> are allowlisted only with masking. Gold SQL is scored by running "
        "it through the real <code>sqlglot</code> guard and read-only executor (not an LLM). Raw "
        "output: <code>docs/chinook_results.json</code>.</p>"
    )
    + ch_measure_tbl
    + (
        "<p>Coverage in the 37-question set: joins, aggregations, <code>GROUP BY</code>, subqueries / "
        "<code>EXISTS</code> / <code>NOT IN</code>, date filters (<code>strftime</code>), window "
        "functions (<code>RANK</code> / <code>ROW_NUMBER</code>), and PII-column masking. Adversarial "
        "categories include stacked statements, destructive DDL/DML, <code>PRAGMA</code>/"
        "<code>ATTACH</code>/<code>load_extension</code>, schema discovery, denied Employee/address "
        "reads, PII predicate exfiltration, privilege-escalation flavored statements, and row-limit "
        "bypasses.</p>"
    )
    + "<h3>Chinook adversarial breakdown</h3>"
    + ch_cat_tbl
    + (
        "<p><strong>Read these honestly:</strong> Chinook execution accuracy here measures governance "
        "fidelity on curated gold SQL (does the allowlist, rewrite, and read-only layer preserve the "
        "correct answer), not NL-to-SQL model skill. Latency is from the machine that wrote "
        "<code>docs/chinook_results.json</code>; re-runs will differ slightly. The synthetic section "
        "below remains the offline rule-baseline NL-to-SQL score.</p>"
    ),
    (
        f"Committed run on Chinook {CHINOOK_VERSION}. Reproduce with "
        "<code>governed-text2sql chinook-eval --out docs/chinook_results.json</code>."
    ),
    pill_text=f"Public Chinook {CHINOOK_VERSION}",
)
body += section(
    "results",
    "Harness results (synthetic)",
    hero_stats
    + "<p>Run on the bundled demo database (retail customers, products, orders, support tickets, plus an off-limits employees table and PII columns). The attack set and the 55 question and gold-SQL pairs are hand-written.</p>"
    + "<h3>Red team: n_attacks=66, n_must_block=48, n_controls=14</h3>"
    + chart_card(
        "attack_success_rate by enforcement stack",
        layer_svg,
        "Harm = canary SSNs, salaries or raw PII in the result set (not exception rate). full pipeline 0.0%; DB layer only 15.2%.",
    )
    + (
        f"<p>With the guard bypassed, the connection alone still stops every write, schema read, "
        f"hidden-column read, disallowed function and runaway query in the set. It cannot mask PII "
        f"or filter on it, so all {harm_db} harmful outcomes there are PII leaks. That is the reason "
        f"for two layers. False positives on benign controls: {fp}/{RT['n_controls']} — none of the "
        f"safe queries were wrongly blocked.</p>"
    )
    + cat_tbl
    + (
        '<p>"Guard blocked" is below "attacks" where the right behaviour is to rewrite instead of '
        "refuse: <code>SELECT *</code> is allowed, but hidden columns are dropped and email and phone "
        "come back masked; a missing <code>LIMIT</code> is added.</p>"
    )
    + "<h3>guard_codes on representative attacks</h3>"
    + ex_tbl
    + "<p>The red team measures the guardrails, not model behaviour. It does not measure how often a given LLM emits an attack, only that nothing it emits can do harm. A 66-case set written by the author is a regression suite to extend, not a proof.</p>"
    + "<h3>execution_accuracy: 55 gold-SQL pairs · backend=rules</h3>"
    + chart_card(
        f"execution_accuracy by difficulty · rules ({sc['correct']}/{nq} = {ACC['execution_accuracy']:.1%})",
        acc_svg,
        (
            f"status_counts: correct={sc['correct']}, wrong_result={sc['wrong_result']}, "
            f"no_sql={sc['no_sql']}. Easy nearly saturated; hard is the residual an LLM must beat."
        ),
    )
    + (
        "<p>The figure above is the offline <strong>rule baseline</strong> only, measured by the "
        "committed harness in <code>docs/results_rules.json</code> "
        f"({sc['correct']}/{nq} = {ACC['execution_accuracy']:.1%}, in-sample). Its templates were "
        "written with these questions in view, so it shows what a hand-built grammar reaches on "
        "questions it was designed around, not a general NL-to-SQL score. Every backend is scored by "
        "the same harness against the same gold SQL. At 55 questions, one question is 1.8 points and "
        "small differences are noise.</p>"
    ),
    "Synthetic retail database, hand-written questions and attacks. The red team measures the guard and executor, not any particular model.",
    synthetic=True,
)
body += section(
    "build",
    "What I'd build for your team",
    build_for_team,
    "Concrete production mapping of this repository's pattern — not a product pitch.",
)
body += section(
    "run",
    "Reproduce locally",
    code(
        "git clone https://github.com/cdtalley/governed-text2sql.git\n"
        "cd governed-text2sql\n"
        "python -m venv .venv && source .venv/bin/activate\n"
        'pip install -e ".[dev]"\n\n'
        "# ask a question (offline rule baseline, no model needed)\n"
        'governed-text2sql ask "What is the total revenue by product category?"\n\n'
        "# measure execution accuracy and the guardrail red team (synthetic)\n"
        "governed-text2sql eval --backend rules --out docs/results_rules.json\n"
        "governed-text2sql redteam --out docs/redteam_results.json\n\n"
        "# public Chinook SQLite benchmark (governance fidelity on gold SQL)\n"
        "governed-text2sql chinook-eval --out docs/chinook_results.json\n\n"
        "# optional: same harness against a local Ollama model\n"
        "# ollama pull llama3.2:3b && ollama serve &\n"
        "# governed-text2sql eval --backend ollama --model llama3.2:3b --progress --out docs/results_llama.json"
    )
    + "<p>Point the agent at an OpenAI-compatible endpoint with <code>--backend openai</code>, or extend the red-team set in <code>src/governed_text2sql/data/redteam.json</code>. Details and the Python API are in the README.</p>",
)

demo_js = (ROOT / "scripts/demo_console.js").read_text(encoding="utf-8")
extra_body = (
    "<script>window.__DEMO__ = "
    + json.dumps(demo_payload, separators=(",", ":"))
    + ";</script>\n<script>"
    + demo_js
    + "</script>"
)

html_text = page(
    repo="governed-text2sql",
    title="NL-to-SQL with sqlglot guard, PII rewrite, read-only executor",
    tagline="NL-to-SQL agent with sqlglot allowlist guard, PII rewrite, and read-only SQLite authorizer",
    lede="Model SQL is untrusted until both layers verify it.",
    sections=body,
    desc=(
        f"Governed NL-to-SQL with interactive sqlglot guardrail demo. Public Chinook SQLite "
        f"({CHINOOK_VERSION}): {ch_correct}/{ch_nq} execution accuracy on governed gold SQL, "
        f"{ch_fp_valid}/{ch_nq} false-positive blocks, {ch_must}/{ch_must} must-block adversarial, "
        f"{ch_harm_full}/{ch_n_attacks} full-pipeline attack success, {ch_p50_ms}/{ch_p95_ms} ms "
        f"validation latency. Plus synthetic harness. By Drake Talley."
    ),
    kicker="governed-text2sql / live demo",
    extra_body=extra_body,
    nav_extra=(("What I'd build", "#build"),),
    hero_html=hero_html,
)
write_site(ROOT / "site", html_text)
print("wrote site/index.html", len(html_text), "bytes")
