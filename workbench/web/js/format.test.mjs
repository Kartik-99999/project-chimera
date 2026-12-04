/* sealBadge tests: the seal badge reflects live seal status,
// never decorates. Run: node --test workbench/web/js/*.test.mjs
*/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { sealBadge } from './format.js';

test('sealed run shows counts with per-file detail', () => {
  const html = sealBadge({ status: 'sealed', files: {
    trace: { ok: true }, snapshot: { ok: true },
  } }, false);
  assert.match(html, /sealed 2\/2/);
  assert.match(html, /trace: ok, snapshot: ok/);
  assert.match(html, /class="seal"/);
});

test('live run shows no badge (nothing sealed yet)', () => {
  assert.equal(sealBadge({ status: 'sealed', files: {} }, true), '');
  assert.equal(sealBadge(null, true), '');
});

test('broken seal warns with the reason', () => {
  const html = sealBadge({ status: 'broken',
    reason: 'snapshot differs', files: {} }, false);
  assert.match(html, /seal broken/);
  assert.match(html, /snapshot differs/);
  assert.match(html, /pill bad/);
});

test('missing or unsealed status says unsealed, not sealed', () => {
  for (const seal of [null, undefined, {}, { status: 'unsealed' }]) {
    const html = sealBadge(seal, false);
    assert.match(html, /unsealed/);
    assert.doesNotMatch(html, /sealed \d/);
  }
});

test('seal reason text is escaped', () => {
  const html = sealBadge({ status: 'broken',
    reason: '"><script>alert(1)</script>', files: {} }, false);
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /&lt;script&gt;/);
});
