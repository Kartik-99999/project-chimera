# M5-BASELINE — reconciled repository and release state (M5-G00)

Date: 2026-12-12. Agent: Muse Code (machine). All refs below
were read live from the remote on 2026-12-12; nothing here is
copied from cached PR prose or the M4 handoff without
re-verification.

## Remote refs (verified via `git fetch` + `git rev-parse`)

- `origin/main` = `c6fb4c4c9a54268ad471899b0b255c6aee2023a0`
  ("Merge pull request #2 …", 2026-12-05). Unchanged since the
  M4 baseline: no owner commits on main during or after M4.
- `origin/eng/chimera-release-assurance` =
  `30db9fbdd2ff7c9cf6d36c9e0501e020af01e832` ("M4-G15: status
  flip to VERIFIED (26194dd) + final report footer").
  Local checkout on this branch is clean and equal to remote.
- Merge-base(origin/main, origin/eng/…) = `c6fb4c4` — the
  branch contains no foreign ancestry; owner delta `ee72776`
  remains cherry-picked as `8b725f2` (no code delta).
- Local stale `main` = `1ed94f5` — left untouched per policy.
- Other remote branches unchanged since Dec 4–6 (pre-M4):
  `eng/chimera-mission` @ `cb13dba`, `eng/chimera-supertool` @
  `ee72776`, `review/independent-verification` @ `06f2391`.
  No owner changes found anywhere.

## PR #3 (live `gh pr view`, 2026-12-12)

- URL: https://github.com/Kartik-99999/project-chimera/pull/3
- State: OPEN, draft, MERGEABLE, merge-state CLEAN.
- head `30db9fb` / base `c6fb4c4` — tracks the final M4 head.
- Title: "Mission 4: release assurance (DO NOT MERGE — owner
  decisions pending)".
- STALE TEXT FOUND: body says "13 VERIFIED / … / 1 in review
  (G15)"; truth is 14 VERIFIED / 1 PARTIAL / 1 BLOCKED / 0
  remaining. Corrected by `gh pr edit` in the M5-G00
  follow-up (body text only; no merge/tag/release action).

## Tags and releases (none new)

- Tags: `v1.0-demo` only (`3a2cec0`). No M4/M5 tags exist.
- Releases: "Baseline B demo (94s, captioned)" only. No
  preview release has been published.

## Candidate CI (run 48991897035, head `30db9fb`)

- Status: completed, conclusion success — 10/10 jobs green.
  URL: https://github.com/Kartik-99999/project-chimera/actions/runs/48991897035
- Job IDs: lint 150688144761, py3.9 150688145004, py3.11
  150688145022, gitleaks 150688145053, py3.12 150688145063,
  packaging 150688145072, research-smoke 150688145102,
  js-tests 150688145162, pip-audit-3.11 150688145165,
  pip-audit-3.9 150688145191.
- Python (exact log lines): 3.9 `1724 passed in 522.87s`;
  3.11 `1724 passed, 38 subtests passed in 503.86s`; 3.12
  `1724 passed, 38 subtests passed in 473.51s`. Zero
  failed/skipped on every leg. The earlier report count
  "1718" refers to revision `68015b5`/`26194dd`-era runs,
  not this run — logs govern.
- Node: `# tests 106 / # pass 106 / # fail 0`.
- Namespace control: `userns OK` printed on all three
  python legs (verified in the 3.11 log; same step all legs).
- pip-audit: 3.11 `No known vulnerabilities found`; 3.9
  `No known vulnerabilities found, 1 ignored` with
  `--ignore-vuln PYSEC-2026-1845` on that leg only (waiver
  scope confirmed live, matches M4-G13 record).
- research-smoke: `RESULT: ALL LABELS MATCH`; H1/H2/H3
  PASS; precision/recall 1.000 (6/6).
- packaging: wheel `chimera-0.1.0-py3-none-any.whl`
  builds + SBOM step runs (checksums printed in log).
- lint (ruff 0.8.6) and gitleaks: success, no findings.
- No CI run exists after 2026-12-12T15:31:11Z on this
  branch — the candidate run is the latest remote evidence.

## M4 ledger reconciliation (16 goals)

M4-STATUS.md counts — 14 VERIFIED (G00–G10, G13–G15) /
1 PARTIAL (G12) / 1 BLOCKED (G11) — match the final tree
and the commit history (flip commits `3e38214` for G14
and `30db9fb` for G15 present on the remote branch).
STALE TEXT FOUND and corrected in the M5-G00 follow-up:

- `docs/RELEASE.md`: "G14/G15 in progress" → VERIFIED;
  CI history cites only run 48984024842 / 1718 per leg →
  final run 48991897035 / 1724 per leg appended; old-goal
  refs `(G23 BLOCKED)` / `(G25 PARTIAL)` → `(M4-G11
  BLOCKED)` / `(M4-G12 PARTIAL)`.
- `docs/engineering/M4-FINAL-REPORT.md` footer: pointed at
  run 48990535937 on `26194dd` with "see handoff message
  for its SHA + run" → amended to record docs SHA
  `30db9fb` + run 48991897035 + final counts. The audited
  SHA (`3e38214`) and G13-era 1718 figure are historical
  and left intact.

## Frozen evidence

`bash docs/engineering/verify-frozen.sh` → `frozen
evidence unchanged (3001 files)` (local, 2026-12-12).
Manifest policy for M5: additive-only extension, original
hashes independently re-verified before any extension.

## Branch decision for M5

PR #3 remains open → M5 work continues on
`eng/chimera-release-assurance` with tightly scoped
pre-merge changes, per M5-G00. No new branch, no merge,
no tag, no release, no spend in this goal.
