/* Workflow Studio: compose, validate, run, and inspect browser workflows.
 * Definitions live server-side with versions; runs reuse the standard
 * execution pipeline, so history and analytics treat studio trials
 * like any other execution. */
import { api, queryString } from '../api.js';
import { esc, fmtMs, fmtWhen, fmtInt, fmtPct, verdictPill, statusPill, driverLabel, banner, emptyState, hero, heroField, navySection } from '../format.js';
import { C, hbars, latencySvg, coverageSvg } from './analytics.js';

const TYPE_HELP = {
  navigate: 'Open a page in the workflow environment.',
  click: 'Click an element. Non-idempotent by default: retried only with an observable effect.',
  fill: 'Type into a field. Supports {{variables}}.',
  select: 'Choose an option in a dropdown.',
  wait: 'Wait for a page condition (Chimera polls; replay reads once).',
  'verify-text': 'Assert text presence or absence.',
  'verify-count': 'Assert how many elements match.',
  capture: 'Save a screenshot as evidence.',
  'verify-state': 'Terminal step: assert final application state.',
  branch: 'Conditional: take the then or else step by comparing {{variables}} or step outputs.',
  loop: 'Bounded repeat: run body steps count times (max 10).',
  approval: 'Operator gate: the run needs an approval token for this step before it starts.',
  'verify-contract': 'Judge step outputs against an inline Veritas contract.',
};

const ENV_LABEL = { demo: 'Demo Task Manager (bundled, local)', saucedemo: 'SauceDemo practice store (external)' };

export async function viewStudio(el, badges, extra) {
  const id = extra && extra.param ? decodeURIComponent(extra.param) : null;
  if (id) return viewDetail(el, badges, id);
  return viewList(el);
}

async function viewList(el) {
  let rows = [];
  try {
    ({ workflows: rows } = await api.studioList());
  } catch { /* form shows the error */ }
  el.innerHTML = hero({
    kicker: 'Build · workflows',
    head: '<h1 id="page-h1">Workflow Studio</h1>',
    lede: `Compose <strong>configurable browser workflows</strong> from explicit steps — `
      + `navigate, click, fill, select, wait, verify, capture — each with its own timeout, retry policy, `
      + `and evidence contract. Runs execute in real Chromium under either driver and are judged from `
      + `recorded step evidence, never from driver claims. Supported environments: the bundled Demo Task `
      + `Manager and the SauceDemo practice store only.`,
    ctas: '<a class="btn primary" href="#st-new">Create workflow</a>',
    field: heroField('st', ['#f9a8d4', '.42', '.2'], ['#93c5fd', '.45', '.18'], [320, 300, 150, 162]),
  })
    + `<div id="st-msg"></div>`
    + `<div class="panel flush float art-top float-lift"><div class="panel-head"><h2>Workflows</h2></div><div id="st-list"></div></div>`
    + `<div class="panel"><h2>New workflow</h2><form id="st-new">`
    + `<div class="split"><div class="field"><label for="st-name">Name</label>`
    + `<input type="text" id="st-name" name="name" maxlength="120" required></div>`
    + `<div class="field"><label for="st-env">Environment</label>`
    + `<select id="st-env" name="environment">`
    + `<option value="demo">${esc(ENV_LABEL.demo)}</option>`
    + `<option value="saucedemo">${esc(ENV_LABEL.saucedemo)}</option>`
    + `</select></div></div>`
    + `<div class="field"><label for="st-desc">Description</label>`
    + `<input type="text" id="st-desc" name="description" maxlength="300"></div>`
    + `<div class="btn-row"><button class="btn primary" type="submit">Create workflow</button></div>`
    + `</form></div>`;
  const box = el.querySelector('#st-list');
  if (!rows.length) {
    box.innerHTML = `<div class="empty"><svg class="empty-mark" aria-hidden="true"><use href="#empty-layers"/></svg><div><h2>No studio workflows yet</h2>`
      + `<p>Create one above — steps, variables, and versions are saved per workflow.</p></div></div>`;
  } else {
    box.innerHTML = `<div class="table-wrap"><table class="data"><thead><tr>`
      + `<th>Workflow</th><th>Environment</th><th>Version</th><th>Updated</th></tr></thead><tbody>`
      + rows.map((w) => `<tr><td><a href="#/studio/${encodeURIComponent(w.id)}">${esc(w.name)}</a></td>`
        + `<td>${esc(ENV_LABEL[w.environment] || w.environment)}</td>`
        + `<td class="mono">${w.current_version ? `v${w.current_version}` : 'no saved version'}</td>`
        + `<td class="mono">${esc(fmtWhen(w.updated_at))}</td></tr>`).join('')
      + `</tbody></table></div>`;
  }
  el.querySelector('#st-new').addEventListener('submit', async (e) => {
    e.preventDefault();
    const msg = el.querySelector('#st-msg');
    const form = e.target;
    try {
      const { id } = await api.studioCreate({
        name: form.name.value, environment: form.environment.value,
        description: form.description.value,
      });
      window.location.hash = `#/studio/${encodeURIComponent(id)}`;
    } catch (err) {
      msg.innerHTML = banner('bad', `<strong>Could not create:</strong> ${esc(err.message)}`);
    }
  });
}

function blankStep(type) {
  const step = { key: `s${Date.now().toString(36)}`, type, label: '' };
  if (!['branch', 'loop', 'approval', 'verify-contract'].includes(type)) {
    step.timeout_ms = 5000;
    step.max_attempts = 3;
  }
  if (type === 'navigate') step.url = '';
  if (['click', 'fill', 'select'].includes(type)) step.selector = '';
  if (['fill', 'select'].includes(type)) step.value = '';
  if (type === 'wait') { step.condition = 'visible'; step.selector = ''; step.text = ''; }
  if (type === 'verify-text') { step.text = ''; step.expect = 'present'; step.selector = ''; }
  if (type === 'verify-count') { step.selector = ''; step.op = 'eq'; step.count = 1; }
  if (type === 'verify-state') step.assertions = [{ kind: 'visible', selector: '' }];
  if (type === 'branch') { step.condition = { left: '', op: 'eq', right: '' }; step.then = ''; step.else = ''; }
  if (type === 'loop') { step.count = 2; step.body = []; step.index_var = ''; }
  if (type === 'approval') { step.action = ''; step.reason = ''; }
  if (type === 'verify-contract') { step.contract = { name: '', version: 1, input: {}, witnesses: [], predicates: [] }; step.inputs = {}; }
  return step;
}

function outputsText(outputs) {
  if (!outputs || typeof outputs !== 'object') return '';
  return Object.entries(outputs).map(([k, v]) => `${k}:${v}`).join(', ');
}

function parseOutputs(text) {
  const out = {};
  for (const part of String(text || '').split(',')) {
    const [name, kind] = part.split(':').map((s) => s.trim());
    if (name) out[name] = kind || 'str';
  }
  return out;
}

function stepSummary(step) {
  const bits = [];
  if (step.url) bits.push(step.url);
  if (step.selector) bits.push(step.selector);
  if (step.value !== undefined && step.value !== '') bits.push(`= ${step.value}`);
  if (step.text) bits.push(`“${step.text}”`);
  if (step.type === 'verify-count') bits.push(`${step.op || 'eq'} ${step.count ?? '?'}`);
  if (step.condition && typeof step.condition === 'string') bits.push(step.condition);
  if (step.type === 'verify-state') bits.push(`${(step.assertions || []).length} assertions`);
  if (step.type === 'branch') bits.push(`→ ${step.then || '?'} / ${step.else || '?'}`);
  if (step.type === 'loop') bits.push(`×${step.count ?? '?'} ${(step.body || []).join(',')}`);
  if (step.type === 'approval') bits.push(`gate: ${step.action || '?'}`);
  if (step.type === 'verify-contract') bits.push('contract');
  if (step.next) bits.push(`next → ${step.next}`);
  if (step.on_failure === 'continue') bits.push('continue-on-failure');
  if (['navigate', 'click', 'fill', 'select', 'wait', 'verify-text', 'verify-count', 'capture', 'verify-state'].includes(step.type)) {
    bits.push(`${step.timeout_ms || 5000}ms`, `×${step.max_attempts || 3}`);
  }
  if (step.idempotent === false) bits.push('non-idempotent');
  if (step.effect) bits.push('effect-gated');
  return bits.join(' · ');
}

async function viewDetail(el, badges, id) {
  const S = {
    id, record: null, meta: null,
    doc: { steps: [], variables: [] },
    editing: -1, errors: [], versionSel: null, dirty: false,
  };
  try {
    const [got, meta] = await Promise.all([api.studioGet(id), api.studioMeta()]);
    S.record = got.workflow;
    S.meta = meta;
  } catch (err) {
    el.innerHTML = banner('bad', `<strong>Workflow unavailable:</strong> ${esc(err.message)}`);
    return;
  }
  S.versionSel = S.record.version;
  if (S.record.definition) {
    S.doc = {
      steps: structuredClone(S.record.definition.steps || []),
      variables: structuredClone(S.record.definition.variables || []),
    };
  }

  function params(extra) {
    return queryString({ workflow_id: `studio:${id}`, ...(extra || {}) });
  }

  function render() {
    const r = S.record;
    const vlist = (r.versions || []).map((v) =>
      `<option value="${v}"${String(v) === String(S.versionSel) ? ' selected' : ''}>v${v}</option>`).join('');
    const nSteps = S.doc.steps.length;
    el.innerHTML = `<div class="section-split" id="st-detail"><h2>One workflow, ${nSteps} judged step${nSteps === 1 ? '' : 's'}.</h2>`
      + `<p>Definitions live server-side with versions; runs reuse the standard execution pipeline, so history and analytics treat studio trials like any other execution.</p></div>`
      + `<p><a href="#/studio">← All studio workflows</a></p>`
      + `<div class="runhead"><div><h1>${esc(r.name)}</h1><span class="id">${esc(r.id)}</span></div></div>`
      + `<div style="margin:10px 0 18px;display:flex;gap:8px;flex-wrap:wrap;align-items:center}>`
      + `<span class="pill">${esc(ENV_LABEL[r.environment] || r.environment)}</span>`
      + `<span class="dim">${esc(r.description || 'No description')}</span></div>`
      + `<div id="st-msg"></div>`
      + `<div class="panel"><h2>1 · Steps</h2><ol class="st-steps" id="st-steps"></ol>`
      + `<h3>Add a step</h3><div class="st-palette" id="st-palette">`
      + S.meta.step_types.map((t) =>
        `<button class="btn" data-add="${esc(t)}" title="${esc(TYPE_HELP[t] || '')}">+ ${esc(t)}</button>`).join('')
      + `</div></div>`
      + `<div class="panel"><h2>2 · Variables</h2><div id="st-vars"></div>`
      + `<p class="caption">Reference as <code>{{name}}</code> in urls, selectors, values, and texts. `
      + `Secrets accept no saved default — supply them at run time; <code>***</code> is recorded instead of the value, everywhere.</p></div>`
      + `<div class="panel"><h2>3 · Validation</h2><div id="st-validation"></div>`
      + `<div class="btn-row" style="margin-top:8px"><button class="btn primary" id="st-save">Save as new version</button>`
      + `<button class="btn" id="st-clone">Clone workflow</button>`
      + `<button class="btn" id="st-export">Export JSON</button>`
      + `<button class="btn" id="st-import-btn" type="button">Import JSON</button>`
      + `<input type="file" id="st-import-file" accept="application/json" hidden aria-hidden="true" tabindex="-1">`
      + `<span class="dim">viewing <select id="st-version" aria-label="Version">${vlist || '<option value="">no versions</option>'}</select></span></div></div>`
      + `<div class="panel"><h2>Dry run</h2><div id="st-dryrun"><p class="dim">Inspect approvals, preview order, and resolved variables without executing.</p></div>`
      + `<div class="btn-row" style="margin-top:8px"><button class="btn" id="st-dryrun-btn">Dry-run saved version</button></div></div>`
      + navySection('Run workflow', `<h2>4 · Run</h2><div id="st-run"></div>`)
      + `<div class="panel"><h2>Schedules</h2><div id="st-sched"></div></div>`
      + `<div id="st-figures"><p class="dim">Computing figures…</p></div>`
      + `<div class="panel flush"><div class="panel-head"><h2>Execution history</h2></div><div id="st-history"></div></div>`;
    renderSteps();
    renderVars();
    renderValidation();
    renderRun();
    renderSched();
    loadFigures();
    loadHistory();
    wire();
  }

  function renderSteps() {
    const box = el.querySelector('#st-steps');
    if (!S.doc.steps.length) {
      box.innerHTML = `<div class="empty"><svg class="empty-mark" aria-hidden="true"><use href="#empty-layers"/></svg><div><h2>No steps yet</h2><p>Add the first step below — a workflow usually opens with a navigate step.</p></div></div>`;
      return;
    }
    box.innerHTML = S.doc.steps.map((s, i) => {
      const open = S.editing === i;
      return `<li class="st-step${open ? ' open' : ''}"><div class="st-num">${i + 1}</div>`
        + `<div class="st-card"><div class="st-card-top">`
        + `<span class="st-type t-${esc(s.type)}">${esc(s.type)}</span>`
        + `<span class="st-label">${esc(s.label || '(no label)')}</span>`
        + `<span class="st-ops">`
        + `<button class="btn" data-up="${i}"${i === 0 ? ' disabled' : ''} aria-label="Move up">↑</button>`
        + `<button class="btn" data-down="${i}"${i === S.doc.steps.length - 1 ? ' disabled' : ''} aria-label="Move down">↓</button>`
        + `<button class="btn" data-edit="${i}">${open ? 'Done' : 'Edit'}</button>`
        + `<button class="btn danger" data-del="${i}" aria-label="Delete step">✕</button>`
        + `</span></div>`
        + `<div class="st-sum">${esc(stepSummary(s))}</div>`
        + (open ? stepForm(s, i) : '')
        + `</div></li>`;
    }).join('');
    box.querySelectorAll('[data-up]').forEach((b) => b.addEventListener('click', () => moveStep(+b.dataset.up, -1)));
    box.querySelectorAll('[data-down]').forEach((b) => b.addEventListener('click', () => moveStep(+b.dataset.down, 1)));
    box.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', () => {
      S.doc.steps.splice(+b.dataset.del, 1);
      S.editing = -1;
      changed();
    }));
    box.querySelectorAll('[data-edit]').forEach((b) => b.addEventListener('click', () => {
      const i = +b.dataset.edit;
      if (S.editing === i) { readStepForm(i); S.editing = -1; }
      else { if (S.editing >= 0) readStepForm(S.editing); S.editing = i; }
      changed(false);
    }));
    box.querySelectorAll('[data-assert-add]').forEach((b) => b.addEventListener('click', () => {
      const i = +b.dataset.assertAdd;
      readStepForm(i, true);
      S.doc.steps[i].assertions.push({ kind: 'visible', selector: '' });
      changed(false);
    }));
    box.querySelectorAll('[data-assert-del]').forEach((b) => b.addEventListener('click', () => {
      const [i, j] = b.dataset.assertDel.split(':').map(Number);
      readStepForm(i, true);
      S.doc.steps[i].assertions.splice(j, 1);
      changed(false);
    }));
  }

  function field(name, label, inner, wide) {
    return `<div class="field${wide ? ' wide' : ''}"><label>${esc(label)}${inner}</label></div>`;
  }

  function stepForm(s, i) {
    const t = s.type;
    const num = (name, label, value, min, max) =>
      field(name, label, `<input type="number" data-f="${name}" value="${esc(String(value ?? ''))}" min="${min}" max="${max}">`);
    const txt = (name, label, value, wide, ph) =>
      field(name, label, `<input type="text" data-f="${name}" value="${esc(value || '')}" spellcheck="false"${ph ? ` placeholder="${esc(ph)}"` : ''}>`, wide);
    const sel = (name, label, value, options) =>
      field(name, label, `<select data-f="${name}">` + options.map(([v, l]) =>
        `<option value="${esc(v)}"${String(value) === String(v) ? ' selected' : ''}>${esc(l)}</option>`).join('') + `</select>`);
    const chk = (name, label, value) =>
      field(name, label, `<input type="checkbox" data-f="${name}"${value ? ' checked' : ''}>`);
    let h = `<div class="st-form" data-form="${i}">`
      + txt('label', 'Label', s.label, true, 'Human-readable purpose')
      + txt('key', 'Step key', s.key, false, 'unique id');
    if (t === 'navigate') h += txt('url', 'URL (demo/contact, /path, or full URL)', s.url, true);
    if (['click', 'fill', 'select', 'verify-count'].includes(t)) h += txt('selector', 'Selector', s.selector, true);
    if (['fill', 'select'].includes(t)) h += txt('value', 'Value ({{variables}} allowed)', s.value, true);
    if (t === 'wait') {
      h += sel('condition', 'Condition', s.condition || 'visible',
        [['visible', 'Element visible'], ['hidden', 'Element hidden'], ['text-present', 'Text present']]);
      h += txt('selector', 'Selector', s.selector, false);
      h += txt('text', 'Text', s.text, false);
    }
    if (t === 'verify-text') {
      h += txt('text', 'Expected text', s.text, true);
      h += sel('expect', 'Expect', s.expect || 'present', [['present', 'Present'], ['absent', 'Absent']]);
      h += txt('selector', 'Within selector (blank = page)', s.selector, false);
    }
    if (t === 'verify-count') {
      h += sel('op', 'Comparison', s.op || 'eq', [['eq', '='], ['gte', '≥'], ['lte', '≤']]);
      h += num('count', 'Count', s.count ?? 1, 0, 100000);
    }
    if (t === 'verify-state') {
      h += `<div class="field wide"><span class="lbl">Assertions</span><div data-asserts>`
        + (s.assertions || []).map((a, j) => assertionRow(a, j)).join('') + `</div>`
        + `<div class="btn-row" style="margin-top:6px"><button class="btn" data-assert-add="${i}">Add assertion</button></div></div>`;
    }
    if (t === 'branch') {
      const c = s.condition || {};
      h += txt('condition.left', 'Condition left ({{var}} or {{steps.k.n}})', c.left || '', true);
      h += sel('condition.op', 'Comparison', c.op || 'eq',
        [['eq', '='], ['neq', '≠'], ['contains', 'contains'], ['gt', '>'], ['lt', '<'], ['gte', '≥'], ['lte', '≤']]);
      h += txt('condition.right', 'Condition right', c.right ?? '', false);
      h += txt('then', 'Then step key', s.then || '', false);
      h += txt('else', 'Else step key', s.else || '', false);
    }
    if (t === 'loop') {
      h += num('count', 'Iterations (1–10)', s.count ?? 2, 1, 10);
      h += txt('body', 'Body step keys (comma-separated)', (s.body || []).join(', '), true);
      h += txt('index_var', 'Index variable (blank = none)', s.index_var || '', false);
    }
    if (t === 'approval') {
      h += txt('action', 'Action name', s.action || '', false);
      h += txt('reason', 'Why an operator must approve', s.reason || '', true);
    }
    if (t === 'verify-contract') {
      h += `<div class="field wide"><label>Contract JSON<span class="dim"> (Veritas spec: name, version, input, witnesses, predicates)</span>`
        + `<textarea data-f="contract" rows="6" spellcheck="false">${esc(JSON.stringify(s.contract || {}, null, 1))}</textarea></label></div>`;
      h += `<div class="field wide"><label>Inputs (contract field → {{steps.key.name}})<textarea data-f="inputs" rows="3" spellcheck="false">${esc(JSON.stringify(s.inputs || {}, null, 1))}</textarea></label></div>`;
    }
    h += txt('next', 'Next step key (blank = next in list)', s.next || '', false);
    h += sel('on_failure', 'On failure', s.on_failure || 'abort', [['abort', 'Abort the run'], ['continue', 'Record and continue']]);
    h += txt('outputs', 'Outputs (name:type, comma-separated)', outputsText(s.outputs), true,
      'e.g. value:str — consumable as {{steps.KEY.NAME}} downstream');
    if (['click', 'fill', 'select'].includes(t)) {
      const idemDefault = t !== 'click';
      h += chk('idempotent', `Safe to repeat (default ${idemDefault ? 'yes' : 'no'})`,
        s.idempotent === undefined ? idemDefault : !!s.idempotent);
      const e = s.effect || {};
      h += sel('effect.kind', 'Effect check (for safe retry)', e.kind || '',
        [['', 'None'], ['visible', 'Visible'], ['hidden', 'Hidden'],
         ['text-present', 'Text present'], ['text-absent', 'Text absent'], ['count', 'Count']]);
      h += txt('effect.selector', 'Effect selector', e.selector || '', false);
      h += txt('effect.text', 'Effect text', e.text || '', false);
      h += num('effect.count', 'Effect count', e.count ?? '', 0, 100000);
      const p = s.precondition || {};
      h += sel('precondition.kind', 'Precondition', p.kind || '',
        [['', 'None'], ['visible', 'Visible'], ['hidden', 'Hidden']]);
      h += txt('precondition.selector', 'Precondition selector', p.selector || '', true);
    }
    const isControl = ['branch', 'loop', 'approval', 'verify-contract'].includes(t);
    if (!isControl) {
      h += num('timeout_ms', 'Timeout (ms)', s.timeout_ms ?? 5000,
        S.meta.bounds.timeout_ms[0], S.meta.bounds.timeout_ms[1]);
      h += num('max_attempts', 'Max attempts (Chimera)', s.max_attempts ?? 3,
        S.meta.bounds.max_attempts[0], S.meta.bounds.max_attempts[1]);
      h += `<p class="caption wide">Execution contract: precondition → action → postcondition/effect, `
        + `with evidence on every attempt. Non-idempotent steps without an observable effect run once — `
        + `retries are refused, never repeated blindly.</p>`;
    } else {
      h += `<p class="caption wide">Control step: no page effects, no retries. Branches route on live values; `
        + `loops iterate at most 10 times; approvals bind operator tokens before the run; contracts are judged `
        + `from recorded step outputs.</p>`;
    }
    return h + `</div>`;
  }

  function assertionRow(a, j) {
    return `<div class="cond-row" data-assert="${j}">`
      + `<div class="field"><label>Kind<select data-a="kind">`
      + ['visible', 'hidden', 'text-present', 'text-absent', 'count'].map((k) =>
        `<option value="${k}"${a.kind === k ? ' selected' : ''}>${k}</option>`).join('')
      + `</select></label></div>`
      + `<div class="field grow"><label>Selector<input type="text" data-a="selector" value="${esc(a.selector || '')}" spellcheck="false"></label></div>`
      + `<div class="field grow"><label>Text<input type="text" data-a="text" value="${esc(a.text || '')}" spellcheck="false"></label></div>`
      + `<div class="field"><label>Count<input type="number" data-a="count" value="${esc(String(a.count ?? ''))}" min="0"></label></div>`
      + `<button class="btn danger" data-assert-del="${S.editing}:${j}" aria-label="Remove assertion">✕</button></div>`;
  }

  function readStepForm(i, keep) {
    const form = el.querySelector(`[data-form="${i}"]`);
    if (!form) return;
    const s = S.doc.steps[i];
    const val = (name) => {
      const input = form.querySelector(`[data-f="${name}"]`);
      if (!input) return undefined;
      if (input.type === 'checkbox') return input.checked;
      if (input.type === 'number') return input.value === '' ? undefined : +input.value;
      return input.value;
    };
    for (const name of ['label', 'key', 'url', 'selector', 'value', 'text', 'expect', 'op']) {
      const v = val(name);
      if (v !== undefined) s[name] = v;
    }
    if (s.type === 'wait') {
      const v = val('condition');
      if (v !== undefined) s.condition = v;
    }
    for (const name of ['count', 'timeout_ms', 'max_attempts']) {
      const v = val(name);
      if (v !== undefined) s[name] = v;
    }
    for (const name of ['next', 'on_failure', 'then', 'else', 'action', 'reason', 'index_var']) {
      const v = val(name);
      if (v === undefined) continue;
      if (v === '' && (name === 'next' || name === 'index_var')) delete s[name];
      else if (name === 'on_failure' && v === 'abort') delete s.on_failure;
      else s[name] = v;
    }
    if (s.type === 'branch') {
      s.condition = {
        left: val('condition.left') || '',
        op: val('condition.op') || 'eq',
        right: val('condition.right') || '',
      };
    }
    if (s.type === 'loop') {
      const raw = val('body');
      if (raw !== undefined) {
        s.body = String(raw).split(',').map((k) => k.trim()).filter(Boolean);
      }
    }
    const outs = val('outputs');
    if (outs !== undefined) {
      const parsed = parseOutputs(outs);
      if (Object.keys(parsed).length) s.outputs = parsed;
      else delete s.outputs;
    }
    for (const name of ['contract', 'inputs']) {
      const input = form.querySelector(`[data-f="${name}"]`);
      if (!input) continue;
      try {
        s[name] = JSON.parse(input.value || '{}');
      } catch {
        s[name] = { __invalid_json: input.value };
      }
    }
    const idem = val('idempotent');
    if (idem !== undefined) {
      const def = s.type !== 'click';
      if (idem === def) delete s.idempotent;
      else s.idempotent = idem;
    }
    const ekind = val('effect.kind');
    if (ekind !== undefined) {
      if (!ekind) delete s.effect;
      else {
        s.effect = { kind: ekind };
        const es = val('effect.selector'), et = val('effect.text'), ec = val('effect.count');
        if (es) s.effect.selector = es;
        if (et) s.effect.text = et;
        if (ec !== undefined) s.effect.count = ec;
      }
    }
    const pkind = val('precondition.kind');
    if (pkind !== undefined) {
      if (!pkind) delete s.precondition;
      else s.precondition = { kind: pkind, selector: val('precondition.selector') || '' };
    }
    const rows = form.querySelectorAll('[data-assert]');
    if (rows.length || (s.assertions && s.type === 'verify-state')) {
      s.assertions = [...rows].map((row) => {
        const get = (n) => row.querySelector(`[data-a="${n}"]`).value;
        const a = { kind: get('kind') };
        if (get('selector')) a.selector = get('selector');
        if (get('text')) a.text = get('text');
        if (get('count') !== '') a.count = +get('count');
        return a;
      });
    }
    if (!keep) S.dirty = true;
  }

  function moveStep(i, dir) {
    if (S.editing >= 0) readStepForm(S.editing);
    S.editing = -1;
    const j = i + dir;
    const [s] = S.doc.steps.splice(i, 1);
    S.doc.steps.splice(j, 0, s);
    changed();
  }

  function renderVars() {
    const box = el.querySelector('#st-vars');
    box.innerHTML = (S.doc.variables.length ? '' : `<p class="dim">No variables — add one if steps need user-supplied data.</p>`)
      + S.doc.variables.map((v, i) => `<div class="cond-row" data-var="${i}">`
        + `<div class="field"><label>Name<input type="text" data-v="name" value="${esc(v.name || '')}" spellcheck="false"></label></div>`
        + `<div class="field"><label>Label<input type="text" data-v="label" value="${esc(v.label || '')}" spellcheck="false"></label></div>`
        + `<div class="field grow"><label>Default<input type="text" data-v="default" value="${esc(v.default || '')}" spellcheck="false"></label></div>`
        + `<div class="field"><label>Secret<input type="checkbox" data-v="secret"${v.secret ? ' checked' : ''}></label></div>`
        + `<button class="btn danger" data-var-del="${i}" aria-label="Remove variable">✕</button></div>`).join('')
      + `<div class="btn-row"><button class="btn" id="st-var-add">Add variable</button></div>`;
    box.querySelector('#st-var-add').addEventListener('click', () => {
      readVars();
      S.doc.variables.push({ name: '', label: '', secret: false, default: '' });
      changed(false);
    });
    box.querySelectorAll('[data-var-del]').forEach((b) => b.addEventListener('click', () => {
      readVars();
      S.doc.variables.splice(+b.dataset.varDel, 1);
      changed();
    }));
    box.querySelectorAll('input').forEach((input) => input.addEventListener('change', () => {
      readVars();
      changed(false);
    }));
  }

  function readVars() {
    el.querySelectorAll('[data-var]').forEach((row) => {
      const i = +row.dataset.var;
      const get = (n) => row.querySelector(`[data-v="${n}"]`);
      S.doc.variables[i] = {
        name: get('name').value, label: get('label').value,
        secret: get('secret').checked, default: get('default').value,
      };
    });
    S.dirty = true;
  }

  let validateTimer = null;
  function changed(validate = true) {
    S.dirty = true;
    renderSteps();
    renderVars();
    if (!validate) return;
    clearTimeout(validateTimer);
    validateTimer = setTimeout(runValidation, 350);
  }

  async function runValidation() {
    const box = el.querySelector('#st-validation');
    if (S.editing >= 0) readStepForm(S.editing, true);
    readVarsSilent();
    try {
      const { errors } = await api.studioValidate(
        { steps: S.doc.steps, variables: S.doc.variables }, S.record.environment);
      S.errors = errors || [];
    } catch (err) {
      box.innerHTML = banner('bad', `<strong>Validation failed:</strong> ${esc(err.message)}`);
      return;
    }
    renderValidation();
  }

  function readVarsSilent() {
    el.querySelectorAll('[data-var]').forEach((row) => {
      const i = +row.dataset.var;
      const get = (n) => row.querySelector(`[data-v="${n}"]`);
      if (S.doc.variables[i]) {
        S.doc.variables[i].name = get('name').value;
        S.doc.variables[i].label = get('label').value;
        S.doc.variables[i].secret = get('secret').checked;
        S.doc.variables[i].default = get('default').value;
      }
    });
  }

  function renderValidation() {
    const box = el.querySelector('#st-validation');
    if (!box) return;
    if (!S.errors.length) {
      box.innerHTML = `<p class="st-ok" style="margin:0">✓ Definition valid — ${S.doc.steps.length} steps, `
        + `${S.doc.variables.length} variables. Saving creates v${(S.record.current_version || 0) + 1}.</p>`;
      return;
    }
    box.innerHTML = `<ul class="st-errs">` + S.errors.map((e) =>
      `<li><code>${esc(e.code)}</code> ${esc(e.step ? `${e.step}: ` : '')}${esc(e.message)}</li>`).join('')
      + `</ul><p class="caption">Saving is blocked until every error is resolved.</p>`;
  }

  function renderRun() {
    const box = el.querySelector('#st-run');
    const vars = S.doc.variables || [];
    box.innerHTML = (S.record.current_version
      ? `<div class="split">`
        + vars.map((v) => `<div class="field"><label>${esc(v.label || v.name)}${v.secret ? ' (secret)' : ''}`
          + `<input type="${v.secret ? 'password' : 'text'}" data-runvar="${esc(v.name)}" `
          + `value="${esc(v.secret ? '' : (v.default || ''))}" autocomplete="off" spellcheck="false"></label></div>`).join('')
        + `<div class="field"><label>Driver<select id="st-driver">`
        + `<option value="chimera">Chimera (retries + recovery)</option>`
        + `<option value="baseline-a">Baseline A (single attempt)</option>`
        + `</select></label></div></div>`
        + `<div id="st-gates"></div>`
        + `<div class="btn-row"><button class="btn primary" id="st-execute">Execute v${esc(String(S.versionSel || S.record.current_version))} in a real browser</button>`
        + `<span class="dim" id="st-run-status"></span></div>`
        + `<div id="st-run-result" style="margin-top:8px"></div>`
      : `<p class="dim">Save a valid version before executing.</p>`);
    S.tokens = S.tokens || {};
    renderGates();
    const btn = box.querySelector('#st-execute');
    if (btn) btn.addEventListener('click', executeRun);
  }

  async function renderGates() {
    const box = el.querySelector('#st-gates');
    if (!box || !S.record.current_version) return;
    let gates = [];
    try {
      const dry = await api.studioDryrun(S.id, runVariables());
      gates = dry.approvals_needed || [];
    } catch {
      return;
    }
    if (!gates.length) {
      box.innerHTML = '';
      return;
    }
    box.innerHTML = `<p><strong>${gates.length} approval gate${gates.length === 1 ? '' : 's'}:</strong> `
      + `each needs an operator token bound to this exact version and variables before the run starts.</p>`
      + gates.map((g) => `<div class="cond-row" data-gate="${esc(g.key)}">`
        + `<div class="field grow"><span><code>${esc(g.key)}</code> — ${esc(g.action)}`
        + `<span class="dim"> (${esc(g.reason)})</span></span></div>`
        + `<span data-gate-state>${S.tokens[g.key] ? '<span class="pill ok">token bound</span>' : ''}</span>`
        + `<button class="btn" data-gate-approve="${esc(g.key)}">Request + approve</button></div>`).join('');
    box.querySelectorAll('[data-gate-approve]').forEach((b) => b.addEventListener('click', async () => {
      const key = b.dataset.gateApprove;
      const state = box.querySelector(`[data-gate="${key}"] [data-gate-state]`);
      b.disabled = true;
      try {
        const binding = await api.studioApprovalBinding(S.id, {
          key, variables: runVariables(),
          version: S.versionSel ? +S.versionSel : undefined,
        });
        const { id: reqId } = await api.approvalRequest({
          action: binding.action, scope: binding.scope, params: binding.params,
        });
        const { token } = await api.approvalApprove(reqId);
        S.tokens[key] = token;
        state.innerHTML = '<span class="pill ok">token bound</span>';
      } catch (err) {
        state.innerHTML = `<span class="pill bad">${esc(err.message)}</span>`;
        b.disabled = false;
      }
    }));
  }

  async function executeRun() {
    const status = el.querySelector('#st-run-status');
    const out = el.querySelector('#st-run-result');
    const btn = el.querySelector('#st-execute');
    const variables = runVariables();
    const driver = el.querySelector('#st-driver').value;
    btn.disabled = true;
    status.textContent = 'starting…';
    try {
      const { id: execId } = await api.start({
        workflow_id: `studio:${S.id}`, driver,
        params: {
          variables,
          version: S.versionSel ? +S.versionSel : undefined,
          approvals: { ...(S.tokens || {}) },
        },
      });
      status.innerHTML = `running — <a href="#/run/${encodeURIComponent(execId)}">watch live</a>`;
      const rec = await pollRun(execId);
      out.innerHTML = `<p style="margin:0">${verdictPill(rec.verdict)} ${statusPill(rec.status)} `
        + `<a href="#/run/${encodeURIComponent(execId)}">open execution</a> `
        + `<span class="dim">${esc(fmtMs(rec.duration_ms))}${rec.error ? ` · ${esc(String(rec.error).slice(0, 120))}` : ''}</span></p>`;
      loadFigures();
      loadHistory();
    } catch (err) {
      out.innerHTML = banner('bad', `<strong>Execution failed to start:</strong> ${esc(err.message)}`);
    } finally {
      btn.disabled = false;
      status.textContent = '';
    }
  }

  async function pollRun(execId) {
    for (;;) {
      const { execution } = await api.get(execId);
      if (execution.status !== 'queued' && execution.status !== 'running') return execution;
      await new Promise((r) => setTimeout(r, 1000));
    }
  }

  async function renderSched() {
    const box = el.querySelector('#st-sched');
    if (!box) return;
    let rows = [];
    try {
      ({ schedules: rows } = await api.studioSchedules());
    } catch { /* empty state shows the error */ }
    const mine = rows.filter((s) => s.workflow_id === S.id);
    box.innerHTML = (mine.length
      ? `<div class="table-wrap"><table class="data"><thead><tr><th>Schedule</th><th>Status</th><th>Fired</th><th>Next</th><th>Expires</th><th></th></tr></thead><tbody>`
        + mine.map((s) => `<tr><td class="mono">${esc(s.id.slice(0, 8))}</td><td>${statusPill(s.status)}</td>`
          + `<td class="mono">${esc(String(s.runs_fired))}/${esc(String(s.max_runs))}</td>`
          + `<td class="mono">${esc(fmtWhen(s.next_run_at))}</td><td class="mono">${esc(fmtWhen(s.expires_at))}</td>`
          + `<td>${s.status === 'active' ? `<button class="btn danger" data-sched-stop="${esc(s.id)}">Stop</button>` : ''}</td></tr>`).join('')
        + `</tbody></table></div>`
      : `<p class="dim">No schedules for this workflow. Schedules fire saved demo versions with pinned variables — bounded runs, required expiry, explicit stop.</p>`)
      + (S.record.environment === 'demo' && S.record.current_version
        ? `<div class="btn-row" style="margin-top:8px"><button class="btn" id="st-sched-new">Schedule v${esc(String(S.versionSel || S.record.current_version))}</button></div>`
          + `<div id="st-sched-form" style="margin-top:8px"></div>`
        : `<p class="caption">Schedules run demo workflows only.</p>`);
    box.querySelectorAll('[data-sched-stop]').forEach((b) => b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        await api.studioScheduleStop(b.dataset.schedStop);
        renderSched();
      } catch (err) {
        box.insertAdjacentHTML('beforeend',
          banner('bad', `<strong>Stop failed:</strong> ${esc(err.message)}`));
        b.disabled = false;
      }
    }));
    const nw = box.querySelector('#st-sched-new');
    if (nw) nw.addEventListener('click', () => {
      const form = box.querySelector('#st-sched-form');
      form.innerHTML = `<div class="split">`
        + `<div class="field"><label>Max runs (1–100)<input type="number" id="st-sched-max" value="1" min="1" max="100"></label></div>`
        + `<div class="field"><label>Every (seconds, blank = once)<input type="number" id="st-sched-every" value="" min="5"></label></div>`
        + `<div class="field"><label>Expires in (seconds)<input type="number" id="st-sched-exp" value="3600" min="1"></label></div></div>`
        + `<div class="btn-row"><button class="btn primary" id="st-sched-create">Create schedule (I confirm)</button></div>`;
      form.querySelector('#st-sched-create').addEventListener('click', async (e) => {
        e.target.disabled = true;
        try {
          await api.studioScheduleCreate({
            workflow_id: S.id,
            version: S.versionSel ? +S.versionSel : undefined,
            variables: runVariables(),
            driver: (el.querySelector('#st-driver') || {}).value || 'chimera',
            max_runs: +form.querySelector('#st-sched-max').value,
            interval_s: form.querySelector('#st-sched-every').value === ''
              ? undefined : +form.querySelector('#st-sched-every').value,
            expires_in_s: +form.querySelector('#st-sched-exp').value,
            confirm: true,
          });
          renderSched();
        } catch (err) {
          form.insertAdjacentHTML('beforeend',
            banner('bad', `<strong>Schedule refused:</strong> ${esc(err.message)}`));
          e.target.disabled = false;
        }
      });
    });
  }

  function runVariables() {
    const variables = {};
    el.querySelectorAll('[data-runvar]').forEach((input) => {
      variables[input.dataset.runvar] = input.value;
    });
    return variables;
  }

  async function loadFigures() {
    const box = el.querySelector('#st-figures');
    if (!box) return;
    try {
      const [ov, lat, dr, vc, fail] = await Promise.all([
        api.analytics('overview', params()),
        api.analytics('latency', params()),
        api.analytics('drivers', params()),
        api.analytics('verification', params()),
        api.analytics('failures', params()),
      ]);
      if (!ov.total) {
        box.innerHTML = `<div class="panel"><h2>5 · Results</h2>`
          + `<p class="dim" style="margin:0">No executions yet — run the workflow to populate success rates, latency, and coverage.</p></div>`;
        return;
      }
      const failLine = (fail.by_category || []).map((c) => `${esc(c.name)} ${fmtInt(c.n)}`).join(' · ') || 'no failures';
      box.innerHTML = `<div class="panel"><h2>5 · Results</h2>`
        + `<div class="kv">`
        + `<div class="cell"><div class="k">Executions</div><div class="v mono">${fmtInt(ov.total)}</div></div>`
        + `<div class="cell"><div class="k">Verified success rate</div><div class="v mono">${fmtPct(ov.verified_success_rate)} <span class="dim">n=${fmtInt(ov.verified_denominator)}</span></div></div>`
        + `<div class="cell"><div class="k">Duration p50 / p95</div><div class="v mono">${fmtMs(ov.durations.p50)} / ${fmtMs(ov.durations.p95)}</div></div>`
        + `</div>`
        + `<h3>Driver duel</h3><figure class="viz">${hbars(
          dr.drivers.map((d) => ({ label: driverLabel(d.driver), rate: d.success_rate, d })),
          'rate', 'Driver success rates', () => C.cyan,
          (r) => `${fmtPct(r.rate)} · n=${r.d.verified} verified · p50 ${fmtMs(r.d.p50)}`)}</figure>`
        + `<h3>Latency distribution</h3><figure class="viz">${latencySvg(lat)}</figure>`
        + `<h3>Verification coverage per step</h3><figure class="viz">${coverageSvg(vc.checks || [])}</figure>`
        + `<p class="caption">Failures by category: <strong>${failLine}</strong>. `
        + `Each bar segments per-step satisfied / failed / unavailable counts with exact denominators.</p></div>`;
    } catch {
      box.innerHTML = '';
    }
  }

  async function loadHistory() {
    const box = el.querySelector('#st-history');
    if (!box) return;
    try {
      const page = await api.list(queryString({
        workflow_id: `studio:${S.id}`, page_size: 20, sort: '-created_at',
      }));
      if (!page.rows.length) {
        box.innerHTML = `<div class="empty"><svg class="empty-mark" aria-hidden="true"><use href="#empty-runs"/></svg><div><h2>No executions yet</h2></div></div>`;
        return;
      }
      box.innerHTML = `<div class="table-wrap"><table class="data"><thead><tr>`
        + `<th>Run</th><th>Driver</th><th>Condition</th><th>Status</th><th>Verdict</th><th>Duration</th></tr></thead><tbody>`
        + page.rows.map((r) => `<tr><td><a href="#/run/${encodeURIComponent(r.id)}">${esc(r.id.slice(0, 8))}</a></td>`
          + `<td>${esc(driverLabel(r.driver))}</td>`
          + `<td class="mono">${esc(r.scenario_id || '—')}</td>`
          + `<td>${statusPill(r.status)}</td><td>${verdictPill(r.verdict)}</td>`
          + `<td class="mono">${esc(fmtMs(r.duration_ms))}</td></tr>`).join('')
        + `</tbody></table></div>`;
    } catch {
      box.innerHTML = `<div class="empty"><svg class="empty-mark" aria-hidden="true"><use href="#empty-server"/></svg><div><h2>History unavailable</h2></div></div>`;
    }
  }

  function wire() {
    el.querySelector('#st-palette').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-add]');
      if (!btn) return;
      if (S.editing >= 0) readStepForm(S.editing);
      S.doc.steps.push(blankStep(btn.dataset.add));
      S.editing = S.doc.steps.length - 1;
      changed();
    });
    el.querySelector('#st-save').addEventListener('click', async () => {
      const msg = el.querySelector('#st-msg');
      if (S.editing >= 0) { readStepForm(S.editing); S.editing = -1; }
      readVarsSilent();
      renderSteps();
      renderVars();
      await runValidation();
      if (S.errors.length) {
        msg.innerHTML = banner('bad', `<strong>Cannot save:</strong> resolve the ${S.errors.length} validation error(s) first.`);
        return;
      }
      try {
        const { version } = await api.studioSave(S.id, {
          steps: S.doc.steps, variables: S.doc.variables,
        });
        const got = await api.studioGet(S.id);
        S.record = got.workflow;
        S.versionSel = version;
        S.dirty = false;
        render();
        el.querySelector('#st-msg').innerHTML = banner('info', `<strong>Saved as v${version}.</strong> Earlier versions stay pinned to their runs.`);
      } catch (err) {
        const errs = (err.data && err.data.errors) || [];
        S.errors = errs;
        renderValidation();
        msg.innerHTML = banner('bad', `<strong>Save refused:</strong> ${esc(err.message)}`);
      }
    });
    el.querySelector('#st-clone').addEventListener('click', async () => {
      const msg = el.querySelector('#st-msg');
      try {
        const { id: nid } = await api.studioClone(S.id);
        window.location.hash = `#/studio/${encodeURIComponent(nid)}`;
      } catch (err) {
        msg.innerHTML = banner('bad', `<strong>Clone failed:</strong> ${esc(err.message)}`);
      }
    });
    el.querySelector('#st-dryrun-btn').addEventListener('click', async () => {
      const box = el.querySelector('#st-dryrun');
      box.innerHTML = '<p class="dim">Inspecting…</p>';
      try {
        const dry = await api.studioDryrun(S.id, runVariables());
        if ((dry.errors || []).length) {
          box.innerHTML = `<ul class="st-errs">` + dry.errors.map((e) =>
            `<li><code>${esc(e.code)}</code> ${esc(e.step ? `${e.step}: ` : '')}${esc(e.message)}</li>`).join('') + `</ul>`;
          return;
        }
        box.innerHTML = `<p class="st-ok" style="margin:0">✓ Valid — first pass: `
          + `<code>${(dry.preview || []).map(esc).join(' → ') || '(empty)'}</code></p>`
          + ((dry.approvals_needed || []).length
            ? `<p>Approvals required: ` + dry.approvals_needed.map((g) =>
              `<code>${esc(g.key)}</code> (${esc(g.action)})`).join(', ') + `</p>`
            : `<p class="dim">No approval gates on this version.</p>`);
      } catch (err) {
        box.innerHTML = banner('bad', `<strong>Dry-run failed:</strong> ${esc(err.message)}`);
      }
    });
    el.querySelector('#st-export').addEventListener('click', async () => {
      const msg = el.querySelector('#st-msg');
      try {
        const doc = await api.studioExport(S.id);
        const blob = new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = `${S.record.name || 'workflow'}.studio.json`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      } catch (err) {
        msg.innerHTML = banner('bad', `<strong>Export failed:</strong> ${esc(err.message)}`);
      }
    });
    el.querySelector('#st-import-btn').addEventListener('click', () => {
      el.querySelector('#st-import-file').click();
    });
    el.querySelector('#st-import-file').addEventListener('change', async (e) => {
      const msg = el.querySelector('#st-msg');
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      try {
        const payload = JSON.parse(await file.text());
        const { id: nid } = await api.studioImport(payload);
        window.location.hash = `#/studio/${encodeURIComponent(nid)}`;
      } catch (err) {
        msg.innerHTML = banner('bad', `<strong>Import refused:</strong> ${esc(err.message)}`);
      } finally {
        e.target.value = '';
      }
    });
    el.querySelector('#st-version').addEventListener('change', async (e) => {
      S.versionSel = e.target.value || null;
      if (!S.versionSel) return;
      const got = await api.studioGet(S.id, S.versionSel);
      S.record = await (await api.studioGet(S.id)).workflow;
      const pinned = got.workflow;
      if (pinned.definition) {
        S.doc = {
          steps: structuredClone(pinned.definition.steps || []),
          variables: structuredClone(pinned.definition.variables || []),
        };
        S.editing = -1;
        render();
      }
    });
  }

  render();
  runValidation();
}
