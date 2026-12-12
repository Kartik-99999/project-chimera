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
| Live-model evaluation | **no** (M4-G11 BLOCKED: no approval/creds/budget; estimator + gates ready) | `docs/engineering/M4-G11-BLOCKED.md` |
| Human adjudication results | **no** (M4-G12 PARTIAL: 0/184, no reviewers; resolution tooling + guide ready) | `docs/engineering/M4-G12-REVIEWER-GUIDE.md` |
| External benchmark integrations | **no** (reported unavailable) | `arena/ENVIRONMENTS.md` |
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

- [x] Full suite green LOCALLY on the delivered SHA (1713 passed +
      5 platform-skipped, macOS py3.9; see M4 ledger for counts)
- [x] Full CI matrix green on the delivered SHA (REMOTE, REQUIRED:
      py3.9/3.11/3.12 + js + lint + packaging + pip-audit +
      gitleaks + research-smoke). M4 history: every branch run
      failed one test on the 3.11/3.12 legs (clean-venv browser
      drift); fixed by a venv-local `playwright install`
      (`cdeb068`), proven by run 48984024842 (10/10, 1718
      passed per leg) and re-verified on later SHAs; final
      candidate run 48991897035 (10/10 on `30db9fb`, 1724
      passed per leg + 38 subtests on 3.11/3.12, 106 node).
      Local green MUST NOT be read as remote green.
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
- Human audit stands at 0/184 (M4-G12 PARTIAL); verifier
  accuracy claims rest on constructed ground truth, not
  adjudication.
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
node --test "workbench/web/js/**/*.test.mjs" "research/js/**/*.test.mjs"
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
2. Human adjudicators for the 184 audit (owner nominates).
3. Live-model approval + credentials + spend ceiling (M4-G11 owner action).
4. Any production use requires multi-user auth + tenant
   isolation that does not exist (G27 documents as unsupported).
