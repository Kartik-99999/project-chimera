# M5-FINAL-REPORT — Mission 5 developer preview (machine-verified)

Date: 2026-12-12. Branch `eng/chimera-release-assurance`, PR
#3 (draft, open, unmerged). No merge, tag, release, or deploy
occurred. `main` untouched. All counts below are observed,
not carried forward.

## 1. Ledger (reconciled — 9 goals)

- VERIFIED (7): M5-G00 (baseline), M5-G01 (trust fixes),
  M5-G02 (review package + install matrix), M5-G03 (usability),
  M5-G04 (recompute + benchmark feasibility), M5-G07
  (release candidate), M5-G08 (final challenge + decision).
- PARTIAL (1): M5-G06 (packet + tooling re-verified; review
  BLOCKED on nominations, 0/184).
- BLOCKED (1): M5-G05 (pilot planned; no approval/creds).
- Publication: BLOCKED (no human review, no authorization).

7 + 1 + 1 = 9. Zero live-model calls. Zero spend. Zero human
adjudication votes. Zero manufactured adjudications.

## 2. Final SHAs + remote equality

- Candidate tree: `9a7e3acaa338c3c6603890112f802118ace4a54b`
  (remote-verified equal).
- Docs finalize: this commit (HEAD at handoff; docs-only delta
  on the candidate). CI re-runs on it; code identical to the
  candidate tree.
- Goal SHAs: G00 `9cb6597`→docs `d32be0c`; G01 code
  `d8089d4`→docs `f3636eb`; G02 `35ccd55`→`60cb1d5`; G03
  `5ccca93`→`49ba45e`; G04 `c7946d7`→flip `413adff`; G05
  `a1eab27`→`3b6fd81`; G06 `7e33897`; G07/G08 `7b313a5` →
  `153fd33` (test hardening) → `9a7e3ac` (review fixes) →
  finalize (this report). All remote-verified equal at push
  time (see M5-STATUS).

## 3. CI + tests (exact runs, per-environment)

- Candidate CI: push 49013979059 10/10 green; PR 49013983520
  10/10 green after same-SHA rerun of one 3.9-leg browser
  flake. Per-leg: 1749 passed × 3 (38 subtests 3.11/3.12),
  106 node, all scans green.
- Local candidate tree: pytest 1744 passed + 5 skipped
  (4 no-container-runtime, 1 macOS rlimit — each confirmed),
  0 failures; node 106/106 (CI-exact command); ruff 0.8.6
  clean; frozen evidence unchanged (3001 files).
- Matrix history: G02 cells A/B 7/7 demo + 21/21 golden;
  M4-era 1718/leg superseded by 1749-collected tree.
- Flake: one 3.9-leg test race on `7b313a5` (push
  49012554673), same-SHA PR 49012559799 10/10 green;
  root-caused + hardened test-only. Log retained in /tmp.

## 4. Artifacts + reproducibility

- Wheel content-hash: `e8a8e8ec…22daf` (173 files).
- Sdist content-hash: `d50c6588…81053` (271 files).
- Byte-hashes are clock-fragile (proven by rebuild);
  content-hash is the verify-by (M5-G07 §3 procedure).
- SBOM 39 packages (playwright present); install +
  min-demo + uninstall verified in fresh venvs.

## 5. Reviews + findings

- G01 review SHIP (6 follow-ups dispositioned); G02 review
  FIX→nits fixed; M4-G12 review SHIP (2 nits fixed).
- G08 final challenge (`m5g08-final-challenge`): SHIP, no
  blockers. R1/R2/N1 reproduced first-hand and fixed
  (doc-only); N2 filled at gate. Full disposition in
  M5-SKILLS-AND-REVIEWS.md. Machine review, not human
  sign-off.
- Release-critical defects resolved in M5: 5 trust-boundary
  defects (G01), 5 a11y/UX defects (G03), 1 test race (G07),
  3 record-accuracy issues (G08). Residuals: DOM-spoof blind
  spot, unmediated live drivers, aggregate scratch
  operator-managed, 3.9-EOL, AT/touch untested.

## 6. Research results (honest scope)

- Recompute RECOMPUTE-OK (all H-numbers, gap CIs, ordering);
  fresh 42-ep replication 42/42; no new study (unjustified).
- Task-level shuffle p=0.125 stands — weak evidence, no
  generality claim (stated in user docs).
- BrowserGym MiniWoB: feasible-isolated with documented
  blockers; no adapter built, no downloads.
- Live trials: none. Human votes: none.

## 7. Release status + owner decisions

- Status: pre-release. Publication BLOCKED (see
  M5-RELEASE-DECISION.md: GO for local preview scope,
  NO-GO for publication).
- Owner actions: (1) Python 3.9 retire-vs-keep, (2) human
  release review nomination, (3) 184-audit nominations,
  (4) live-model approval/creds/ceiling, (5) merge
  authorization for the exact SHA, (6) separate
  tag/release/publication authorization.
