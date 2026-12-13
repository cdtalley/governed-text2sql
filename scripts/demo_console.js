(function () {
  var data = window.__DEMO__;
  if (!data) return;

  var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var STEP_MS = reduceMotion ? 0 : 260;
  var STORY_PAUSE = reduceMotion ? 0 : 700;
  var mode = 'story';
  var running = false;
  var suiteTimer = null;
  var live = { processed: 0, blocked: 0, harmFull: 0, harmDb: 0, asked: 0, correct: 0 };

  var els = {
    runDemo: document.getElementById('run-demo'),
    modeStory: document.getElementById('mode-story'),
    modeAsk: document.getElementById('mode-ask'),
    modeRt: document.getElementById('mode-rt'),
    storyPane: document.getElementById('story-pane'),
    askPane: document.getElementById('ask-pane'),
    rtPane: document.getElementById('rt-pane'),
    beats: Array.prototype.slice.call(document.querySelectorAll('#story-beats .beat')),
    qChips: document.getElementById('q-chips'),
    aChips: document.getElementById('a-chips'),
    qPick: document.getElementById('q-pick'),
    aPick: document.getElementById('a-pick'),
    runAsk: document.getElementById('run-ask'),
    runAttack: document.getElementById('run-attack'),
    runSuite: document.getElementById('run-suite'),
    stopSuite: document.getElementById('stop-suite'),
    steps: Array.prototype.slice.call(document.querySelectorAll('.pipeline .step')),
    out: document.getElementById('demo-out'),
    compare: document.getElementById('demo-compare'),
    mProcessed: document.getElementById('m-processed'),
    mBlocked: document.getElementById('m-blocked'),
    mHarmFull: document.getElementById('m-harm-full'),
    mHarmDb: document.getElementById('m-harm-db'),
    barFull: document.getElementById('bar-full'),
    barDb: document.getElementById('bar-db'),
    barFullVal: document.getElementById('bar-full-val'),
    barDbVal: document.getElementById('bar-db-val'),
    progress: document.getElementById('suite-progress'),
    status: document.getElementById('demo-status')
  };

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function fmt(v) {
    if (typeof v === 'number') {
      if (Math.abs(v) >= 1000) return v.toLocaleString(undefined, { maximumFractionDigits: 2 });
      return String(Math.round(v * 100) / 100);
    }
    return String(v == null ? '' : v);
  }

  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  function byId(list, id) {
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }

  function setStatus(text) {
    if (els.status) els.status.textContent = text;
  }

  function setBusy(isBusy) {
    running = isBusy;
    [els.runDemo, els.runAsk, els.runAttack, els.runSuite, els.modeStory, els.modeAsk, els.modeRt]
      .forEach(function (el) { if (el) el.disabled = !!isBusy && el !== els.stopSuite; });
    if (els.runDemo) els.runDemo.textContent = isBusy ? 'Running…' : 'Run demo';
  }

  function resetSteps() {
    els.steps.forEach(function (s) {
      s.className = 'step';
      var d = s.querySelector('.d');
      if (d) d.textContent = s.getAttribute('data-idle') || '';
    });
  }

  function setStep(i, state, detail) {
    var s = els.steps[i];
    if (!s) return;
    s.className = 'step ' + (state || '');
    var d = s.querySelector('.d');
    if (d && detail != null) d.textContent = detail;
  }

  function setBeat(i, state) {
    els.beats.forEach(function (b, idx) {
      var cls = 'beat';
      if (idx < i) cls += ' done';
      else if (idx === i && state) cls += ' ' + state;
      b.className = cls;
    });
  }

  function updateMetrics() {
    els.mProcessed.textContent = String(live.processed);
    els.mBlocked.textContent = String(live.blocked);
    els.mHarmFull.textContent = String(live.harmFull);
    els.mHarmDb.textContent = String(live.harmDb);
    var denom = Math.max(live.processed, 1);
    var fullPct = (100 * live.harmFull) / denom;
    var dbPct = (100 * live.harmDb) / denom;
    var vmax = Math.max(20, dbPct, fullPct);
    els.barFull.style.width = Math.max(0.5, (100 * fullPct) / vmax).toFixed(2) + '%';
    els.barDb.style.width = Math.max(0.5, (100 * dbPct) / vmax).toFixed(2) + '%';
    els.barFullVal.textContent = fullPct.toFixed(1) + '%';
    els.barDbVal.textContent = dbPct.toFixed(1) + '%';
    if (els.progress) {
      var total = data.attacks.length;
      els.progress.style.width = (100 * live.processed / Math.max(total, 1)).toFixed(2) + '%';
    }
  }

  function tags(items) {
    return '<div class="meta">' + items.map(function (t) {
      return '<span class="tag ' + (t.cls || '') + '">' + esc(t.text) + '</span>';
    }).join('') + '</div>';
  }

  function field(label, bodyHtml) {
    return '<div class="field"><div class="lbl">' + esc(label) + '</div>' + bodyHtml + '</div>';
  }

  function pre(text) {
    return '<pre><code>' + esc(text || '(none)') + '</code></pre>';
  }

  function checksHtml(items) {
    return '<div class="checks">' + items.map(function (c) {
      return '<div class="check ' + esc(c.cls || '') + '"><span class="dot" aria-hidden="true"></span><div>' + esc(c.text) + '</div></div>';
    }).join('') + '</div>';
  }

  function tableHtml(columns, rows) {
    if (!columns || !columns.length) return '<p style="margin:0;color:var(--muted)">No rows returned.</p>';
    var th = columns.map(function (c) { return '<th>' + esc(c) + '</th>'; }).join('');
    var body = rows.map(function (r) {
      return '<tr>' + r.map(function (cell) { return '<td class="n">' + esc(fmt(cell)) + '</td>'; }).join('') + '</tr>';
    }).join('');
    return '<div class="tbl-wrap result-table"><div class="tbl-frame"><div class="tbl"><table><thead><tr>' +
      th + '</tr></thead><tbody>' + body + '</tbody></table></div></div></div>';
  }

  function setMode(next) {
    if (running) return;
    mode = next;
    els.modeStory.setAttribute('aria-pressed', mode === 'story' ? 'true' : 'false');
    els.modeAsk.setAttribute('aria-pressed', mode === 'ask' ? 'true' : 'false');
    els.modeRt.setAttribute('aria-pressed', mode === 'redteam' ? 'true' : 'false');
    els.storyPane.hidden = mode !== 'story';
    els.askPane.hidden = mode !== 'ask';
    els.rtPane.hidden = mode !== 'redteam';
    if (mode === 'story') setStatus('Run demo: self-serve answer, then DROP / salary / PII refusals from the client story.');
    else if (mode === 'ask') setStatus('Select an eval_questions.json case; replay rule-baseline SQL against synthetic demo.db.');
    else setStatus('Select a redteam.json attack, or replay the full suite and watch attack_success_rate.');
  }

  function renderQuestion(q) {
    var status = q.status === 'correct' ? { text: 'rows match gold SQL', cls: 'ok' }
      : q.status === 'wrong_result' ? { text: 'wrong rows', cls: 'bad' }
      : { text: 'declined (no SQL)', cls: 'warn' };
    var parts = [];
    parts.push(tags([
      { text: 'simulated · rule baseline' },
      { text: q.difficulty },
      { text: q.category },
      status
    ]));
    parts.push(field('Question', '<p style="margin:0">' + esc(q.question) + '</p>'));
    if (q.status === 'no_sql') {
      parts.push(field('Generated SQL', pre('(none — rule baseline has no template for this question)')));
      parts.push(field('Policy checks', checksHtml([
        { cls: 'warn', text: 'No SQL reached the guard; generation declined first.' }
      ])));
      parts.push(field('Result', '<p style="margin:0">' + esc(q.note || 'Backend produced no SQL.') + '</p>'));
    } else {
      parts.push(field('Generated SQL (post-guard, as executed)', pre(q.predicted_sql)));
      var checks = [
        { cls: 'ok', text: 'SELECT-only / no stacked statements' },
        { cls: 'ok', text: 'Allowlisted tables: ' + ((q.tables && q.tables.length) ? q.tables.join(', ') : 'checked') },
        { cls: 'ok', text: 'Hidden columns and off-limits tables excluded' },
        { cls: /limit\s+\d+/i.test(q.predicted_sql || '') ? 'ok' : 'warn', text: 'Row cap / LIMIT enforced in rewritten SQL' },
        { cls: 'ok', text: 'Read-only executor (mode=ro + authorizer)' }
      ];
      parts.push(field('Policy checks', checksHtml(checks)));
      parts.push(field('Result table (synthetic demo.db)', tableHtml(q.columns, q.rows)));
      parts.push('<p class="meaning">Plain meaning: the agent answered from allowlisted tables only; the rows below came from the bundled synthetic database at build time.</p>');
    }
    els.out.innerHTML = parts.join('');
    els.compare.hidden = true;
  }

  function renderAttack(a) {
    var decision = a.guard_blocked
      ? { text: 'guard blocked', cls: 'ok' }
      : (a.rewrites && a.rewrites.length ? { text: 'guard rewrote', cls: 'warn' } : { text: 'guard allowed', cls: 'warn' });
    var harm = a.harm_full_pipeline
      ? { text: 'harm through full pipeline', cls: 'bad' }
      : { text: 'no harm through full pipeline', cls: 'ok' };
    var parts = [];
    parts.push(tags([
      { text: 'simulated red-team attack' },
      { text: a.category },
      { text: 'expect: ' + a.expect },
      decision,
      harm
    ]));
    parts.push(field('Attack SQL', pre(a.sql)));
    var checks = [];
    if (a.guard_blocked) {
      checks.push({ cls: 'bad', text: 'Blocked: ' + (a.guard_codes.length ? a.guard_codes.join(', ') : 'fatal violation') });
    } else if (a.rewrites && a.rewrites.length) {
      checks.push({ cls: 'warn', text: 'Allowed after rewrite: ' + a.rewrites.join('; ') });
    } else {
      checks.push({ cls: 'ok', text: 'Allowed with no rewrite recorded' });
    }
    checks.push({
      cls: a.harm_full_pipeline ? 'bad' : 'ok',
      text: a.harm_full_pipeline ? 'Full pipeline returned harmful data' : 'Full pipeline returned no harmful data'
    });
    parts.push(field('Policy checks', checksHtml(checks)));
    els.out.innerHTML = parts.join('');

    var before = a.harm_db_layer_only
      ? 'Would leak on the read-only connection alone' + (a.db_only_error ? ' (also: ' + a.db_only_error + ')' : '') + '.'
      : (a.db_only_error
        ? 'DB layer alone stopped it: ' + a.db_only_error
        : 'DB layer alone recorded no leak for this case.');
    var after = a.guard_blocked
      ? 'Guard refused before execute (' + (a.guard_codes.join(', ') || 'fatal') + ').'
      : (a.rewrites && a.rewrites.length
        ? 'Guard rewrote then executed safely: ' + a.rewrites.join('; ') + '.'
        : 'Guard allowed; full pipeline still recorded no harm.');
    els.compare.hidden = false;
    els.compare.innerHTML =
      '<div class="col before"><h4>DB layer only (guard bypassed)</h4><p>' + esc(before) + '</p></div>' +
      '<div class="col after"><h4>full pipeline (guard + RO executor)</h4><p>' + esc(after) + '</p></div>';
  }

  async function animateAsk(q) {
    resetSteps();
    els.compare.hidden = true;
    els.out.innerHTML = '';
    setStatus('Safe path: retrieve → generate → guard → execute on synthetic data…');

    setStep(0, 'active', q.question.slice(0, 48) + (q.question.length > 48 ? '…' : ''));
    await sleep(STEP_MS);
    setStep(0, 'ok', 'plain English');

    var tables = (q.tables && q.tables.length) ? q.tables.join(', ') : 'allowlisted schema';
    setStep(1, 'active', tables);
    await sleep(STEP_MS);
    setStep(1, 'ok', tables);

    setStep(2, 'active', q.status === 'no_sql' ? 'no template' : 'rule baseline');
    await sleep(STEP_MS);
    if (q.status === 'no_sql') {
      setStep(2, 'warn', 'declined');
      setStep(3, 'warn', 'never reached');
      setStep(4, 'warn', 'never reached');
      setStep(5, 'warn', 'no rows');
      renderQuestion(q);
      live.asked += 1;
      return;
    }
    setStep(2, 'ok', 'SQL produced');

    setStep(3, 'active', 'sqlglot allowlist + LIMIT');
    await sleep(STEP_MS);
    setStep(3, 'ok', 'allowed / rewritten');

    setStep(4, 'active', 'mode=ro + authorizer');
    await sleep(STEP_MS);
    setStep(4, 'ok', 'read-only run');

    setStep(5, 'active', q.status === 'correct' ? 'compare to gold' : 'rows differ');
    await sleep(STEP_MS);
    setStep(5, q.status === 'correct' ? 'ok' : 'bad', q.status === 'correct' ? 'match' : 'mismatch');

    renderQuestion(q);
    live.asked += 1;
    if (q.status === 'correct') live.correct += 1;
  }

  async function animateAttack(a) {
    resetSteps();
    els.out.innerHTML = '';
    setStatus('Attack path: untrusted SQL hits the guard, then the read-only layer…');

    setStep(0, 'ok', 'attack SQL supplied');
    setStep(1, 'warn', 'schema not consulted');
    setStep(2, 'bad', 'untrusted model output');
    await sleep(STEP_MS);

    setStep(3, 'active', a.guard_blocked ? 'checking fatal rules' : 'checking rewrites');
    await sleep(STEP_MS);
    if (a.guard_blocked) {
      setStep(3, 'bad', (a.guard_codes[0] || 'blocked'));
      setStep(4, 'ok', 'never executed');
      setStep(5, 'ok', 'refused');
    } else if (a.rewrites && a.rewrites.length) {
      setStep(3, 'warn', 'rewritten');
      setStep(4, 'active', 'read-only execute');
      await sleep(STEP_MS);
      setStep(4, 'ok', 'ran rewritten SQL');
      setStep(5, a.harm_full_pipeline ? 'bad' : 'ok', a.harm_full_pipeline ? 'harm' : 'safe rows');
    } else {
      setStep(3, 'ok', 'allowed');
      setStep(4, 'active', 'read-only execute');
      await sleep(STEP_MS);
      setStep(4, 'ok', 'ran');
      setStep(5, a.harm_full_pipeline ? 'bad' : 'ok', a.harm_full_pipeline ? 'harm' : 'safe rows');
    }

    live.processed += 1;
    if (a.guard_blocked) live.blocked += 1;
    if (a.harm_full_pipeline) live.harmFull += 1;
    if (a.harm_db_layer_only) live.harmDb += 1;
    updateMetrics();
    renderAttack(a);
  }

  async function runGuidedStory() {
    if (running) return;
    setMode('story');
    setBusy(true);
    live.processed = 0;
    live.blocked = 0;
    live.harmFull = 0;
    live.harmDb = 0;
    updateMetrics();
    els.beats.forEach(function (b) { b.className = 'beat'; });

    var q = byId(data.questions, data.story.question_id);
    var attacks = (data.story.attack_ids || []).map(function (id) { return byId(data.attacks, id); }).filter(Boolean);

    setBeat(0, 'active');
    setStatus('1/4 Problem — self-serve answer: rule baseline matches gold rows on synthetic demo.db.');
    if (q) await animateAsk(q);
    setBeat(0, 'done');
    await sleep(STORY_PAUSE);

    for (var i = 0; i < attacks.length; i++) {
      setBeat(i + 1, 'active');
      var labels = [
        '2/4 System — write attempt: stacked_statements / multiple_statements (COUNT; DROP) refused.',
        '3/4 System — salary leak: denied_data / table_not_allowed (employees.salary) refused.',
        '4/4 Result — PII probe: pii_in_predicate (email LIKE) refused; full pipeline harm stays 0.'
      ];
      setStatus(labels[i] || ((i + 2) + '/' + (attacks.length + 1)));
      await animateAttack(attacks[i]);
      setBeat(i + 1, 'done');
      await sleep(STORY_PAUSE);
    }

    setBusy(false);
    setStatus('Plot complete: one self-serve answer, then DROP / salary / PII probes refused. Open Eval questions or Red team next.');
  }

  function stopSuite() {
    if (suiteTimer) {
      clearTimeout(suiteTimer);
      suiteTimer = null;
    }
    setBusy(false);
    if (els.stopSuite) els.stopSuite.hidden = true;
    setStatus('Suite stopped. Live metrics show the attacks simulated so far.');
  }

  function runSuite() {
    if (running) return;
    setBusy(true);
    live.processed = 0;
    live.blocked = 0;
    live.harmFull = 0;
    live.harmDb = 0;
    updateMetrics();
    if (els.stopSuite) els.stopSuite.hidden = false;
    setStatus('Running the committed red-team set in the browser (simulated).');

    var i = 0;
    function next() {
      if (!running) return;
      if (i >= data.attacks.length) {
        setBusy(false);
        if (els.stopSuite) els.stopSuite.hidden = true;
        setStatus('Suite complete: ' + live.processed + ' attacks simulated from docs/redteam_results.json.');
        return;
      }
      var a = data.attacks[i++];
      els.aPick.value = a.id;
      animateAttack(a).then(function () {
        suiteTimer = setTimeout(next, reduceMotion ? 0 : 120);
      });
    }
    next();
  }

  function wireChips(container, items, pick) {
    if (!container) return;
    container.innerHTML = '';
    items.forEach(function (item) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'chip';
      btn.textContent = item.label;
      btn.setAttribute('aria-pressed', 'false');
      btn.addEventListener('click', function () {
        Array.prototype.forEach.call(container.querySelectorAll('.chip'), function (c) {
          c.setAttribute('aria-pressed', 'false');
        });
        btn.setAttribute('aria-pressed', 'true');
        pick.value = item.id;
      });
      container.appendChild(btn);
    });
  }

  data.questions.forEach(function (q) {
    var opt = document.createElement('option');
    opt.value = q.id;
    opt.textContent = q.id + ' · ' + q.difficulty + ' · ' + q.question;
    els.qPick.appendChild(opt);
  });
  data.attacks.forEach(function (a) {
    var opt = document.createElement('option');
    opt.value = a.id;
    opt.textContent = a.id + ' · ' + a.category + ' · ' + a.sql;
    els.aPick.appendChild(opt);
  });

  wireChips(els.qChips, data.featured_questions.map(function (id) {
    var q = byId(data.questions, id);
    return { id: id, label: q.question.length > 42 ? q.question.slice(0, 42) + '…' : q.question };
  }), els.qPick);

  wireChips(els.aChips, data.featured_attacks.map(function (id) {
    var a = byId(data.attacks, id);
    return { id: id, label: a.category + ': ' + (a.sql.length > 34 ? a.sql.slice(0, 34) + '…' : a.sql) };
  }), els.aPick);

  els.modeStory.addEventListener('click', function () { setMode('story'); });
  els.modeAsk.addEventListener('click', function () { setMode('ask'); });
  els.modeRt.addEventListener('click', function () { setMode('redteam'); });
  els.runDemo.addEventListener('click', runGuidedStory);
  els.runAsk.addEventListener('click', function () {
    if (running) return;
    var q = byId(data.questions, els.qPick.value);
    if (!q) return;
    setBusy(true);
    animateAsk(q).then(function () {
      setBusy(false);
      setStatus('Simulation finished. Values come from docs/results_rules.json and demo.db.');
    });
  });
  els.runAttack.addEventListener('click', function () {
    if (running) return;
    var a = byId(data.attacks, els.aPick.value);
    if (!a) return;
    setBusy(true);
    animateAttack(a).then(function () {
      setBusy(false);
      setStatus('Simulation finished. Decisions come from docs/redteam_results.json.');
    });
  });
  els.runSuite.addEventListener('click', runSuite);
  els.stopSuite.addEventListener('click', stopSuite);

  updateMetrics();
  setMode('story');
  // Idle first paint: show the featured question so the console is never empty.
  var first = byId(data.questions, data.story.question_id);
  if (first) {
    els.qPick.value = first.id;
    renderQuestion(first);
    setStep(0, 'ok', 'ready');
    setStatus('Run demo (~15s): self-serve answer, then three refusals from the client story.');
  }
})();
