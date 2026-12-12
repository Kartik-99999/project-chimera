# M5-RELEASE-DECISION — v0.1.0 developer preview (single-user loopback)

Date: 2026-12-12. This record is the release decision for the
M5 candidate. No merge, tag, release, or deploy has occurred;
none occurs without explicit owner authorization for the exact
revision and action.

## 1. Proposed release (exact)

- Branch: `eng/chimera-release-assurance` (PR #3, draft, unmerged).
- Candidate tree: `9a7e3acaa338c3c6603890112f802118ace4a54b`
  (remote-verified equal).
- Docs finalize: this commit (HEAD at handoff; docs-only delta
  on the candidate: this decision + final report + ledger
  flips). CI re-runs on it; code identical to §1 tree.
- Version: 0.1.0, unpublished. No 0.1.0 tag/release exists.
- Scope: single-user loopback developer preview ONLY. No
  production, multi-tenant, SaaS, or public-API claims.

## 2. Verification (exact)

- Candidate CI: push run 49013979059 10/10 green; PR run
  49013983520 10/10 green after a same-SHA rerun of one
  flaky 3.9-leg browser test (log retained; 3 sibling legs
  green on the identical tree). Per-leg: 1749 passed × 3
  (38 subtests on 3.11/3.12), 106 node, ruff/pip-audit/
  SBOM/gitleaks/research-smoke green.
- Prior same-tree evidence: local 1744 passed + 5
  platform-skipped (skips confirmed), node 106/106
  (CI-exact command), ruff 0.8.6 clean, frozen bytes
  unchanged (3001 files).
- Flake history: one 3.9-leg test race on prior gate SHA
  `7b313a5` (push run 49012554673), same-SHA PR run
  49012559799 10/10 green; root-caused to a test-side race,
  hardened test-only (`153fd33`). No product change since.
- Wheel content-hash (sorted name+bytes, 173 files):
  `e8a8e8ec150da096d0dae90a874e8960d470efd78b28cf67365e710143d22daf`.
- Sdist content-hash (sorted name+bytes, 271 files):
  `d50c6588b9f79cf02f21fe17eedb12bba921c54243292ced416acb13d4e81053`.
  Byte-hashes are clock-fragile for both artifacts — verify
  ONLY by content-hash (procedure in M5-G07 §3).
- SBOM: 39 packages, playwright present (CI regenerates on
  the candidate; local hash `b77c30ff…`).

## 3. Review disposition

- M5-G08 final independent challenge (separate subagent,
  `m5g08-final-challenge`): verdict SHIP, no blockers. All
  bypass/forgery/refusal probes held; install parity verified
  in fresh venvs (incl. Host-spoof 403 + clean uninstall).
- Findings disposed: R1 demo-needs-pytest (reproduced,
  fixed), R2 wheel-clock-fragile (reproduced, record
  corrected to content-hash), N1 stale counts (fixed),
  N2 gate TBDs (filled here). Deltas since the reviewed tree
  are test-only + doc-only; no product change.
- MACHINE REVIEW ONLY — not human sign-off. No independent
  human release review exists (blocker 2 below).

## 4. Known limitations (carried, not waived)

- Live-model evaluation: zero trials, zero spend (M5-G05
  BLOCKED; pilot planned, $1.51/$25 quote, no key).
- Human adjudication: 0/184, no reviewers (M5-G06 PARTIAL;
  kit ready, packet byte-stable).
- Research statistics: p=0.125 stands (weak, no generality);
  DOM-spoof blind spot (6/6 missed); unmediated live
  drivers; aggregate scratch operator-managed.
- Python 3.9: upstream-EOL, retained pending owner decision
  (retire recommended); sole waiver PYSEC-2026-1845 is
  3.9-leg-only.

## 5. Recommendation

- GO: the candidate is an honest, reproducible,
  narrowly-scoped developer preview for local use. All
  machine-verifiable M5 gates are satisfied (pending final
  CI confirmation in §2).
- NO-GO for publication: independent human release review is
  absent and no owner authorization exists. Publication is
  BLOCKED; the draft PR stays open and unmerged.

## 6. Remaining owner choices (one action each)

1. Python 3.9: approve retire (recommended) or keep with
   documented risk — reply with the decision.
2. Independent human release review: nominate reviewer(s)
   before any publication.
3. 184-audit reviewers: nominate ≥2 reviewers (M5-G06 kit).
4. Live-model pilot: approve/decline + provide `MODEL_API_KEY`
   (Standard) + confirm $25 ceiling (M5-G05 plan).
5. Merge: authorize PR #3 for the exact SHA (recorded above).
6. Tag/release/publication: authorize separately after 1–5;
   assets verified by content-hash before upload.
