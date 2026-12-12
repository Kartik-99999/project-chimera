# Release candidate: Chimera Supertool (pre-release)

Branch: `eng/chimera-release-assurance` (v0.1.0 developer
preview candidate, unpublished). Status: **pre-release** — all
gates below are machine-verified; independent HUMAN review and
owner decisions are still outstanding (see Blockers). Do not
merge, tag, or deploy without owner authorization.

Mission-4 status: M4-G00–G10 + G13–G15 VERIFIED, G11
BLOCKED (live-model: no approval/creds/budget), G12 PARTIAL
(0/184, tooling verified) — see
`docs/engineering/M4-STATUS.md`.

Mission-5 status (this candidate): G00–G04 VERIFIED, G05
BLOCKED (live-model pilot planned, no key), G06 PARTIAL
(0/184, kit ready), G07/G08 in progress — see
`docs/engineering/M5-STATUS.md`. Trust-boundary fixes,
clean-install matrix, usability fixes, and independent
recompute are in; live trials and human adjudication remain
outstanding by owner action.

## Feature matrix (implemented + tested only)

| Area | Ships | Proof |
|---|---|---|
| Verification (Veritas contracts, judges, replay) | yes | G04/G05/G07 suites |
| Guard (targets, authz, approvals) | yes | G03/G08 suites |
| Execution (drivers, studio flows, schedules) | yes | G14–G18 suites |
| Receipts + Chronicle + retention | yes | G09/G10 suites |
| SDK / CLI / OpenAPI (53 paths) / UI | yes | G11/G26 suites + e2e |
| Coding-agent verification | yes | G12/G13 suites |
| Sandboxed rehearsal | yes | G19 suite |
| Bounded recovery (retry/compensate/rollback/manual) | yes | G20 suite (51 tests) |
| Fresh browser evidence (VA 13/13, pilot repro 10/10) | yes | G21 runs + pinning tests |
| Arena + preregistered pilot (36 ep, H1–H4 PASS) | yes | G22 suite + report |
| Claim ledger + evidence explorer | yes | G24 suite (25 tests) |
| Audit status/consensus tooling | yes | G25 suite (6 tests) |
| Backup/restore, retention, loopback binding | yes | G27 suite + drill |
| Pinned CI, SBOM, research-smoke | yes | G28 suite + workflow |
| Perf record + stress pins | yes | G29 suite + PERF.md |
| Live-model evaluation | **no** (M5-G05 BLOCKED: pilot planned, $1.51/$25 quote, no key; first-party card confirmed) | `docs/engineering/M5-G05-PILOT-PLAN.md` |
| Human adjudication results | **no** (M5-G06 PARTIAL: 0/184, no reviewers; kit + guide ready) | `docs/engineering/M5-G06-REVIEW-KIT.md` |
| External benchmark integrations | **no** (M5-G04: BrowserGym MiniWoB feasible-isolated, blockers documented; no adapter built) | `docs/engineering/M5-VALIDATION.md` §3 |
| Multi-tenant/public SaaS | **no** (explicitly unsupported) | `docs/DEPLOYMENT.md` |

Quickstart: `docs/QUICKSTART.md`. SDK example:
`examples/external_agent_claim.py` (no Chimera imports). CLI:
`docs/CLI.md`. Architecture: `docs/architecture.md` + `docs/adr/`.
Threat model: `docs/threat_model.md` (§10 covers G20–G28).

## Migration and rollback

- No migration: this branch has never shipped, and all SQLite
  schema changes are additive (`CREATE TABLE IF NOT EXISTS` +
  column-adding migrations for old DBs).
- Rollback: check out the previous verified SHA; state roots are
  forward-compatible for reads (new columns nullable, new tables
  ignored by old code paths that don't reference them).
- Downgrade risk: none identified (no destructive migrations).

## Release checklist

- [x] Full suite green LOCALLY on the delivered SHA (M5-G02:
      1744 passed + 5 platform-skipped, macOS py3.9; full
      re-run on the candidate SHA before release — see M5
      ledger for counts)
- [x] Full CI matrix green on the delivered SHA (REMOTE, REQUIRED:
      py3.9/3.11/3.12 + js + lint + packaging + pip-audit +
      gitleaks + research-smoke). M5 candidate `9a7e3ac`:
      push run 49013979059 10/10; PR run 49013983520 10/10
      after same-SHA rerun of one 3.9-leg browser flake.
      Per-leg 1749 passed × 3 + 38 subtests (3.11/3.12),
      106 node. Local green was not read as remote green.
- [x] `ruff check` clean; node tests green (local + CI lint/js legs)
- [x] Frozen evidence bytes unchanged (`verify-frozen.sh`)
- [x] Wheel builds + installs + serves from a clean checkout
      (flagship demo below)
- [x] SBOM generated; wheel checksums recorded (CI packaging job)
- [x] No secrets in tree (gitleaks job + redaction tests)
- [x] Research reports match recomputed artifacts (pinning tests)
- [ ] Independent HUMAN review (machine review only so far)
- [ ] Owner decisions (blockers below)

## Evidence and research limitations

- All browser evidence is from controlled local fixtures and
  deterministic drivers — no live-agent or live-model behavior
  measured (M4-G11 BLOCKED).
- Arena pilot: 36 episodes, one machine, scripted agents; the
  McNemar pools heterogeneous cells (stated in the report).
- Human audit stands at 0/184 (M5-G06 PARTIAL, kit ready);
  verifier accuracy claims rest on constructed ground truth,
  not adjudication.
- Research statistics re-verified by independent recompute
  (M5-G04): H-numbers, gap CIs, and task-level shuffle
  p=0.125 reproduced. The p-value is weak evidence — no
  generality claim. DOM-spoof blind spot stands (6/6 missed).
- No production, multi-tenant, or formal-correctness claims.

## Security findings summary

Enforced controls with test proofs: threat model §10 (R1–R4, A1–
A2, L1–L3, S1–S3) plus §8–§9 residuals. Accepted residuals for
the single-user loopback tool: same-user file reads, session-
escaping payloads, Linux file-write limits, no-sandbox labels,
loopback operator trust. Single scoped waiver: PYSEC-2026-1845
(3.9 leg only, local-/tmp-only).

## Reviewer instructions (reproduce without trusting this file)

```sh
git clone https://github.com/Kartik-99999/project-chimera
cd project-chimera && git checkout eng/chimera-release-assurance
git rev-parse HEAD  # compare with the PR's exact SHA
python3 -m pytest -q            # full suite incl. real Chromium
python3 -m ruff check .
node --test research/js/*.test.mjs research/js/viz/*.test.mjs research/js/pages/*.render.test.mjs research/sigil/*.test.mjs workbench/web/js/*.test.mjs
bash docs/engineering/verify-frozen.sh
python3 -m tools.mini_review status --packet artifacts/audit-full-v1/review
```

Flagship demos (installed wheel, clean venv):

```sh
python3 -m venv /tmp/chimera-demo
/tmp/chimera-demo/bin/pip install . ".[dev]"  # dev extras: pytest for the demo
/tmp/chimera-demo/bin/python -m playwright install chromium
/tmp/chimera-demo/bin/chimera doctor
/tmp/chimera-demo/bin/chimera codecheck --demo  # 7 scenarios, all [ok]
/tmp/chimera-demo/bin/chimera serve --port 8130  # then open the Workbench URL:
# run create-project, inspect the verdict, download the receipt
```

## Blockers and owner decisions

1. Merge/tag/deploy approval (owner).
2. Human adjudicators for the 184 audit (owner nominates;
   M5-G06 kit ready).
3. Live-model approval + credentials + spend ceiling (M5-G05
   pilot plan ready; first-party rate card confirmed).
4. Python 3.9 support policy: retire-vs-keep decision (owner;
   recommendation in M5-G07 record, matrix retained pending).
5. Any production use requires multi-user auth + tenant
   isolation that does not exist (G27 documents as unsupported).
