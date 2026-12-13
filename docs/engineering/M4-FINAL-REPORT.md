# M4-FINAL-REPORT — Mission 4 delivery record

Branch: `eng/chimera-release-assurance`.
Audited SHA: `3e38214` (G14 flip; updated to the final head
before handoff — see footer).
Date: 2026-12-12. Author: Muse Code (machine implementation);
reviewers: separate machine subagents per goal (see
M4-SKILLS-AND-REVIEWS.md). No human review yet — that is an
owner call, not a claim.

## Status counts (reconciled with M4-STATUS.md)

14 VERIFIED (G00–G10, G13–G15) / 1 PARTIAL (G12: tooling
verified, 0/184, no reviewers) / 1 BLOCKED (G11: no
approval/creds/budget) / 0 remaining. Ledger, skills log,
and findings file agree on these counts.

## What was delivered (before → after)

- Security: G01 matrix (2 high-latent/13 med/15 low/2 doc)
  investigated; confirmed defects fixed with tests across
  G02–G08 (network policy, isolation, target integrity, tool/
  MCP/workflow, evidence integrity, Veritas, installed UX).
  Residuals documented in M4-SECURITY-FINDINGS.md.
- Research: G09 reproduced all browser research (one cosmetic
  erratum, frozen files intact); G10 ran a preregistered
  3-arm benchmark (H1–H7 pass, independent recompute green,
  one recorded deviation); G11 prepared-but-blocked;
  G12 tooling ready at 0/184 with reviewer guide + replication
  instructions.
- Release: G13 green CI (10/10, 1718×3 tests) + supply-chain
  review + stress numbers; G14 rewritten README (every command
  executed), CHANGELOG, SECURITY, current RELEASE, v0.1.0
  preview candidate built with checksums (unpublished).

## Verification evidence (commands, exits, CI)

- Local full suite: 1713 passed + 5 platform-skipped
  (4 no-container-runtime, 1 no-OS-sandbox), 0 failed
  (macOS arm64, CPython 3.9.6).
- Remote CI run 48985378184 (SHA `68015b5`): 10/10 green —
  1718 passed per leg × 3, userns OK × 3, ruff/pip-audit/
  SBOM/gitleaks/research-smoke green. CI URL:
  https://github.com/Kartik-99999/project-chimera/actions/runs/48985378184
- Frozen evidence: `verify-frozen.sh` green (3000 files;
  manifest extended additive-only with 0 modifications).
- Recomputes: G09 scripts (22/22 + tables), G10 script
  (26/26) — all PASS, committed with hashes.

## Findings and residual risks

All per-goal reviews are SHIP (G05/G07/G14 went FIX→fixed
first); every finding was addressed with tests. No
release-blocking findings are open. Accepted residuals
(single-user loopback tool): same-user reads, session-escape
payloads, Linux write limits, no-sandbox labels, loopback
operator trust, PYSEC-2026-1845 (3.9-only waiver), 3.9-EOL
with triggers, plus the trust-boundary notes in
M4-SECURITY-FINDINGS.md (DOM-consistent spoof, unmediated
live drivers, DNS race, unbounded scratch, shadow swaps,
etc.). G15's final review verdict is appended below.

## Scope limits (explicitly NOT established)

No live-model results, no human adjudication results, no
external-benchmark standing, no production/multi-tenant
readiness, no formal correctness, no field accuracy beyond
constructed fixtures. The keyless preview is useful; broader
claims await the blocked/partial prerequisites.

## Research results (honest summary)

Verifier beats self-report and a naive baseline on
constructed browser tasks under matched conditions
(G10: b=24/c=0 both pairings, gap 0.364 [0.333, 0.444]);
abstains honestly on missing evidence; misses DOM-consistent
lies by construction. Details + limits in the G10 REPORT.

## Owner decisions required

1. Merge/tag/deploy approval (none done).
2. Human adjudicator nominations (184 audit).
3. Live-model approval + creds + ceiling (G11 template ready).
4. 3.9 drop or continued EOL support (triggers documented).
5. Independent human review of this report.

## Release recommendation

**Local developer preview candidate** (v0.1.0, unpublished):
supported for single-user loopback use with the documented
limits. NOT recommended for production, multi-tenant, or
public serving. No 95+ self-certification is made or implied;
any rating belongs to an independent assessor.

## G15 final review disposition

Commissioned separate review @ `3e38214` (machine subagent
`m4g15-final-review`): SHIP-WITH-NOTES. Isolation SOUND
(26/26 smuggling matrix + live proxy + sandbox probes),
policy SOUND (20 gateway edges + live 403s), evidence WEAK
(1 MAJOR demonstrated forgery + 1 stale doc), research SOUND
(prereg order, frozen logic, 26/26 recompute, stats
challenged), supply chain SOUND (pins re-verified live,
gitleaks clean, no secrets). All 6 findings fixed with tests
in this goal (see findings F-G15-1–6); 197 affected tests
re-run green.

## Footer (final head)

- Final code HEAD: `26194dd` (remote verified equal;
  includes the G15 fixes + cancel/slot race fix).
- Final CI: run 48990535937, 10/10 jobs green on `26194dd`:
  https://github.com/Kartik-99999/project-chimera/actions/runs/48990535937
- Draft PR: https://github.com/Kartik-99999/project-chimera/pull/3
  (DO NOT MERGE without owner approval).
- Docs flip on top (ledger lines only, no code changes):
  `30db9fb` (remote verified equal). Final CI: run
  48991897035, 10/10 jobs green on `30db9fb` (1724 passed
  per leg × 3, 38 subtests on 3.11/3.12, 106 node, ruff /
  pip-audit / SBOM / gitleaks / research-smoke green):
  https://github.com/Kartik-99999/project-chimera/actions/runs/48991897035
  (Amended M5-G00: the "see handoff message" pointer is
  resolved to the exact SHA + run above; audited SHA and
  G13-era figures elsewhere in this file are historical.)
