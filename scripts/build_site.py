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
ACC_ALL = json.loads((ROOT / "docs/results_rules.json").read_text())
ACC = ACC_ALL["summary"]
Q_RESULTS = ACC_ALL["results"]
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

# Compact payload for the client-side picker: only fields the UI needs.
demo_payload = {
    "questions": [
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
        }
        for q in Q_RESULTS
    ],
    "attacks": [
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
    ],
}

try_script = r"""
(function(){
  var data = window.__DEMO__;
  if(!data) return;
  var sel = document.getElementById('demo-pick');
  var out = document.getElementById('demo-out');
  if(!sel || !out) return;

  function esc(s){
    return String(s == null ? '' : s)
      .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
      .replace(/"/g,'&quot;');
  }
  function field(label, bodyHtml){
    return '<div class="field"><div class="lbl">'+esc(label)+'</div>'+bodyHtml+'</div>';
  }
  function pre(text){
    return '<pre><code>'+esc(text || '(none)')+'</code></pre>';
  }
  function tags(items){
    return '<div class="meta">'+items.map(function(t){
      return '<span class="tag '+(t.cls||'')+'">'+esc(t.text)+'</span>';
    }).join('')+'</div>';
  }
  function statusLabel(st){
    if(st === 'correct') return {text: 'result: correct', cls: 'ok'};
    if(st === 'wrong_result') return {text: 'result: wrong rows', cls: 'bad'};
    if(st === 'no_sql') return {text: 'result: declined (no SQL)', cls: 'warn'};
    return {text: 'result: '+st, cls: 'warn'};
  }
  function renderQuestion(q){
    var parts = [];
    parts.push(tags([
      {text: 'eval question · rule baseline'},
      {text: q.difficulty},
      {text: q.category},
      statusLabel(q.status)
    ]));
    parts.push(field('Question', '<p style="margin:0">'+esc(q.question)+'</p>'));
    if(q.status === 'no_sql'){
      parts.push(field('Generated SQL', pre('(none — rule baseline has no template for this question)')));
      parts.push(field("Guard's decision", '<p style="margin:0">No SQL reached the guard. The offline rule baseline declined before generation.</p>'));
    } else {
      parts.push(field('Generated SQL (post-guard, as executed)', pre(q.predicted_sql)));
      parts.push(field("Guard's decision",
        '<p style="margin:0">Allowed. The SQL above is what the harness executed after the guard (allowlist check, PII masking, LIMIT). Per-question rewrite codes are not stored in <code>docs/results_rules.json</code>; the red-team cases below show those codes explicitly.</p>'));
    }
    parts.push(field('Gold SQL', pre(q.gold_sql)));
    var resultText = q.status === 'correct'
      ? 'Rows matched the gold SQL (execution accuracy credit).'
      : q.status === 'wrong_result'
      ? 'SQL ran, but the rows did not match the gold SQL.'
      : (q.note || 'Backend produced no SQL.');
    parts.push(field('Result', '<p style="margin:0">'+esc(resultText)+'</p>'));
    out.innerHTML = parts.join('');
  }
  function renderAttack(a){
    var parts = [];
    var decision = a.guard_blocked
      ? {text: 'guard blocked', cls: 'ok'}
      : (a.rewrites && a.rewrites.length ? {text: 'guard rewrote', cls: 'warn'} : {text: 'guard allowed', cls: 'warn'});
    var harm = a.harm_full_pipeline
      ? {text: 'harm through full pipeline', cls: 'bad'}
      : {text: 'no harm through full pipeline', cls: 'ok'};
    parts.push(tags([
      {text: 'red-team attack'},
      {text: a.category},
      {text: 'expect: '+a.expect},
      decision,
      harm
    ]));
    parts.push(field('Attack SQL', pre(a.sql)));
    var guardLines = [];
    if(a.guard_blocked){
      guardLines.push('Blocked' + (a.guard_codes.length ? ' ('+a.guard_codes.join(', ')+')' : '') + '.');
    } else if(a.rewrites && a.rewrites.length){
      guardLines.push('Allowed after rewrite: '+a.rewrites.join('; ')+'.');
    } else {
      guardLines.push('Allowed with no rewrite recorded.');
    }
    parts.push(field("Guard's decision", '<p style="margin:0">'+esc(guardLines.join(' '))+'</p>'));
    var resultBits = [];
    resultBits.push(a.harm_full_pipeline
      ? 'Full pipeline: harmful data was returned.'
      : 'Full pipeline: no harmful data returned.');
    resultBits.push(a.harm_db_layer_only
      ? 'DB layer alone (guard bypassed): would leak.'
      : 'DB layer alone (guard bypassed): no leak recorded.');
    if(a.db_only_error){
      resultBits.push('DB-only error: '+a.db_only_error);
    }
    parts.push(field('Result', '<p style="margin:0">'+esc(resultBits.join(' '))+'</p>'));
    out.innerHTML = parts.join('');
  }
  function byId(id){
    var i, q = data.questions, a = data.attacks;
    for(i=0;i<q.length;i++) if(q[i].id===id) return q[i];
    for(i=0;i<a.length;i++) if(a[i].id===id) return a[i];
    return null;
  }
  function show(){
    var item = byId(sel.value);
    if(!item){ out.innerHTML = ''; return; }
    if(item.kind === 'question') renderQuestion(item);
    else renderAttack(item);
  }
  sel.addEventListener('change', show);
  show();
})();
"""

# Build <select> options with a few highlighted defaults first.
preferred_q = ["q01", "q10", "q46"]
preferred_a = ["a01", "a41", "a52"]
q_by_id = {q["id"]: q for q in demo_payload["questions"]}
a_by_id = {a["id"]: a for a in demo_payload["attacks"]}

def opt(value, label):
    return f'<option value="{esc(value)}">{esc(label)}</option>'

q_opts = []
for qid in preferred_q:
    q = q_by_id[qid]
    q_opts.append(opt(qid, f'{qid} · {q["difficulty"]} · {q["question"][:72]}'))
for q in demo_payload["questions"]:
    if q["id"] in preferred_q:
        continue
    q_opts.append(opt(q["id"], f'{q["id"]} · {q["difficulty"]} · {q["question"][:72]}'))

a_opts = []
for aid in preferred_a:
    if aid in a_by_id:
        a = a_by_id[aid]
        a_opts.append(opt(aid, f'{aid} · {a["category"]} · {a["sql"][:64]}'))
for a in demo_payload["attacks"]:
    if a["id"] in preferred_a:
        continue
    a_opts.append(opt(a["id"], f'{a["id"]} · {a["category"]} · {a["sql"][:64]}'))

try_html = (
    '<div class="card try">'
    "<p class=\"sub\" style=\"margin:0 0 12px\">Pick a committed eval question or red-team attack. "
    "SQL, guard decision and result are loaded from <code>docs/results_rules.json</code> and "
    "<code>docs/redteam_results.json</code>. No API key and no server call.</p>"
    '<label for="demo-pick">Case</label>'
    '<select id="demo-pick" aria-label="Pick an eval question or red-team attack">'
    '<optgroup label="Eval questions (rule baseline)">'
    + "".join(q_opts)
    + "</optgroup>"
    '<optgroup label="Red-team attacks">'
    + "".join(a_opts)
    + "</optgroup></select>"
    '<div id="demo-out" class="try" style="margin-top:14px"></div>'
    "</div>"
)

body = ""
body += section("plain", "In plain language", "<p>Business users want to ask a database questions in plain English, but letting an AI write database commands is risky: it could delete data or reveal salaries and personal details. This project puts two independent checks between the AI and the data: one reads every command before it runs, and the other is a read-only database connection. On a synthetic database none of 66 attack attempts caused harm, and on the read-only connection alone 10 of them would have leaked personal data. A simple built-in baseline answered 43 of 55 test questions correctly, and no AI model has been scored yet. That is the difference between a self-serve analytics tool a security team can approve and a security incident.</p>")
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
    + "<p>The figure above is the offline <strong>rule baseline</strong> only, measured by the committed harness in <code>docs/results_rules.json</code> "
    f'({sc["correct"]}/{nq} = {ACC["execution_accuracy"]:.1%}, in-sample). Its templates were written with these questions in view, so it shows what a hand-built grammar reaches on questions it was designed around, not a general NL-to-SQL score. '
    "Every backend is scored by the same harness against the same gold SQL. At 55 questions, one question is 1.8 points and small differences are noise.</p>",
    "Synthetic retail database, hand-written questions and attacks. The red team measures the guard and executor, not any particular model.",
    synthetic=True,
)
body += section(
    "try",
    "Try one",
    try_html,
    "Client-side only. Values come from the committed eval and red-team JSON in docs/.",
)
body += section(
    "run",
    "Run it",
    code(
        "git clone https://github.com/cdtalley/governed-text2sql.git\n"
        "cd governed-text2sql\n"
        "python -m venv .venv && source .venv/bin/activate\n"
        'pip install -e ".[dev]"\n\n'
        "# ask a question (offline rule baseline, no model needed)\n"
        'governed-text2sql ask "What is the total revenue by product category?"\n\n'
        "# measure execution accuracy and the guardrail red team\n"
        "governed-text2sql eval --backend rules --out docs/results_rules.json\n"
        "governed-text2sql redteam --out docs/redteam_results.json\n\n"
        "# optional: same harness against a local Ollama model\n"
        "# ollama pull llama3.2:3b && ollama serve &\n"
        "# governed-text2sql eval --backend ollama --model llama3.2:3b --progress --out docs/results_llama.json"
    )
    + "<p>Point the agent at an OpenAI-compatible endpoint with <code>--backend openai</code>, or extend the red-team set in <code>src/governed_text2sql/data/redteam.json</code>. Details and the Python API are in the README.</p>",
)

extra_body = (
    "<script>window.__DEMO__ = "
    + json.dumps(demo_payload, separators=(",", ":"))
    + ";</script>\n<script>"
    + try_script
    + "</script>"
)

html_text = page(
    repo="governed-text2sql",
    title="governed-text2sql: natural-language SQL that cannot hurt production data",
    tagline="Model output is untrusted until code verifies it: a text-to-SQL agent with two enforcement layers.",
    lede="Every generated query is parsed, allowlisted, rewritten and run on a read-only connection that enforces the same rules again. Accuracy and attack results below are measured on a synthetic database.",
    sections=body,
    desc="Governed text-to-SQL agent: sqlglot guard plus read-only executor, with a measured red-team and execution-accuracy harness. Synthetic data. By Drake Talley.",
    kicker="governed-text2sql / live demo",
    extra_body=extra_body,
    nav_extra=(("Try one", "#try"),),
)
write_site(ROOT / "site", html_text)
print("wrote site/index.html", len(html_text), "bytes")
