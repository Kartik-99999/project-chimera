/* Chronicle renderer tests: missing evidence renders explicit
 * markers (never throws, never blanks), malicious page-derived
 * text is escaped. Run: node --test workbench/web/js/*.test.mjs
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { failurePanel, eventRow, chronicleTimeline, graphList, compareTable, compareInner, replayBadge } from './format.js';

const X = '"><script>alert(1)</script>';

test('failure panel names the failed check', () => {
  const html = failurePanel({ stage: 'verification', check_id: 'S3', reason: 'check failed' });
  assert.match(html, /verification/);
  assert.match(html, /S3/);
  assert.match(html, /id="run-failure"/);
});

test('failure panel covers action errors and undecided evidence', () => {
  const a = failurePanel({ stage: 'execution', action_seq: 4, action_type: 'click', error_type: 'TimeoutError', reason: 'action errored' });
  assert.match(a, /action #4/);
  assert.match(a, /TimeoutError/);
  const e = failurePanel({ stage: 'evidence', undecided: ['S1', 'S2'], reason: 'no decisive evidence' });
  assert.match(e, /S1/);
  assert.match(e, /undecided/);
});

test('failure panel escapes malicious detail and tolerates null', () => {
  const html = failurePanel({ stage: 'verification', check_id: X, reason: X });
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /&lt;script&gt;/);
  assert.equal(failurePanel(null), '');
  assert.equal(failurePanel(undefined), '');
  assert.equal(failurePanel('nope'), '');
});

test('event rows escape summaries and mark redaction', () => {
  const html = eventRow({ seq: 2, kind: 'observation', source: 'agent', summary: X, redacted: 1, ts_wall: 't' });
  assert.match(html, /#2/);
  assert.match(html, /observation/);
  assert.match(html, /redacted/);
  assert.doesNotMatch(html, /<script>/);
});

test('event rows tolerate missing shapes', () => {
  assert.match(eventRow({}), /#\?/);
  assert.match(eventRow({}), /no summary/);
  assert.equal(eventRow(null), '');
  assert.equal(eventRow('x'), '');
});

test('timeline filters by kind and keeps state honest', () => {
  const rows = [
    { seq: 1, kind: 'submit', source: 'executor', summary: 'a' },
    { seq: 2, kind: 'observation', source: 'agent', summary: 'b' },
  ];
  const all = chronicleTimeline(rows, 'all');
  assert.match(all, /— a /);
  assert.match(all, /— b /);
  const one = chronicleTimeline(rows, 'observation');
  assert.doesNotMatch(one, /— a /);
  assert.match(one, /— b /);
  assert.match(one, /aria-pressed="true"/);
  const empty = chronicleTimeline(rows, 'verdict');
  assert.match(empty, /No events match/);
});

test('timeline tolerates missing or malformed lists', () => {
  assert.match(chronicleTimeline(null, 'all'), /No events match/);
  assert.match(chronicleTimeline([null, 'x', {}], 'all'), /#\?/);
});

test('graph lists nodes with edge annotations', () => {
  const g = {
    nodes: [
      { id: 'run', kind: 'run', label: 'sauce-order (chromium)' },
      { id: 'event:3', kind: 'event', label: 'verdict recorded' },
      { id: 'check:S1', kind: 'check', label: 'S1' },
    ],
    edges: [
      { from: 'run', to: 'event:3', rel: 'starts' },
      { from: 'event:3', to: 'check:S1', rel: 'about' },
    ],
  };
  const html = graphList(g);
  assert.match(html, /id="run-graph"/);
  assert.match(html, /sauce-order/);
  assert.match(html, /starts → <code>event:3<\/code>/);
  assert.match(html, /about → <code>check:S1<\/code>/);
});

test('graph escapes labels and tolerates missing shapes', () => {
  const html = graphList({ nodes: [{ id: X, kind: 'event', label: X }], edges: [{ from: X, to: X }] });
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /&lt;script&gt;/);
  assert.match(graphList(null), /No graph nodes/);
  assert.match(graphList({}), /No graph nodes/);
  assert.match(graphList({ nodes: [null], edges: [null] }), /graph-nodes/);
});

test('compare table marks changed checks and missing sides', () => {
  const cmp = {
    base: { id: 'b1', verdict: 'verified-success' },
    current: { id: 'c1', verdict: 'verified-failure' },
    checks: {
      S1: { base: true, current: true, changed: false },
      S2: { base: true, current: false, changed: true },
      S3: { base: '<absent>', current: null, changed: true },
    },
  };
  const html = compareTable(cmp);
  assert.match(html, /id="run-compare"/);
  assert.match(html, /b1/);
  assert.match(html, /c1/);
  assert.match(html, /changed/);
  assert.match(html, /&lt;absent&gt;/);
  assert.match(html, /—/);
});

test('compare inner has no panel wrapper (embeds in the shell)', () => {
  const html = compareInner({ base: {}, current: {}, checks: {} });
  assert.doesNotMatch(html, /id="run-compare"/);
  assert.match(html, /No checks on either side/);
  assert.equal(compareTable(null), '');
  assert.equal(compareInner(X), '');
});

test('compare escapes malicious ids and verdicts', () => {
  const html = compareTable({ base: { id: X, verdict: X }, current: {}, checks: { [X]: { base: X, current: X } } });
  assert.doesNotMatch(html, /<script>/);
});

test('replay badge distinguishes agree, disagree, unavailable', () => {
  assert.match(replayBadge({ status: 'verified', agree: true }), /agrees/);
  const bad = replayBadge({ status: 'verified', agree: false });
  assert.match(bad, /disagrees/);
  assert.match(bad, /pill bad/);
  const na = replayBadge({ status: 'unavailable', agree: null });
  assert.match(na, /unavailable/);
  assert.match(na, /pill warn/);
  assert.equal(replayBadge(null), '');
});
