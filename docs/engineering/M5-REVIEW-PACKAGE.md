# M5 independent review package (M5-G02)

Reviewer bundle for the Chimera developer-preview candidate.
No secrets or private evidence inside. This package describes
the tree at M5-G02 close (code `d8089d4`, docs `f3636eb`); it
is RE-ISSUED on the exact final code revision (the SHA below
is then replaced, with the CI run that proves it).

## 1. Candidate

- Repo: https://github.com/Kartik-99999/project-chimera
- Branch: `eng/chimera-release-assurance`
  (PR [#3](https://github.com/Kartik-99999/project-chimera/pull/3),
  draft, mergeable at last check 2026-12-12)
- Base: `origin/main` @ `c6fb4c4` (unchanged; no owner drift)
- Code: `d8089d4` / docs: `f3636eb` (both remote-verified)
- CI: run 49000167728 (10/10 green on `f3636eb`):
  https://github.com/Kartik-99999/project-chimera/actions/runs/49000167728
  (1749×3 python, 38 subtests, 106 node, lint, audits,
  packaging/SBOM, gitleaks, research-smoke)
- Frozen evidence: `docs/engineering/verify-frozen.sh` green
  (3001 files)

## 2. Diff inventory (base...candidate)

529 files, +27634/−726. By directory: experiments 426
(frozen benchmark evidence), docs 30, tests 25, arena 10,
tools 9, workbench 8, benchmarks 6, chimera 3, root 3
(README/CHANGELOG/SECURITY), nexus 2, mcp 2, guard 2,
veritas 1, recovery 1, .github 1. Full list:
`git diff --name-only origin/main...HEAD` at the candidate;
reviewable per-commit on PR #3 (one commit per M-goal step,
no merges, no force-pushes).

## 3. What to read

- Threat model: `docs/threat_model.md` (§14 = M5-G01 scope)
- Findings: `docs/engineering/M4-SECURITY-FINDINGS.md`
  (2 HIGH / 14 MED / 20 LOW / 2 doc, all dispositioned) +
  `docs/engineering/M5-SECURITY-FINDINGS.md` (5 fixed, JSON
  finding-to-test matrix, machine review verdict)
- Baselines: `docs/engineering/M5-BASELINE.md`,
  `M5-STATUS.md`, `M5-VALIDATION.md` (this package's
  evidence companion)
- Limits: `docs/RELEASE.md` (evidence + research
  limitations), `docs/DEPLOYMENT.md` (single-user loopback
  only; no SaaS), `docs/ISOLATION.md`

## 4. Reproducer commands (all executed 2026-12-12)

```sh
git clone https://github.com/Kartik-99999/project-chimera
git checkout f3636eb          # or the re-issued final SHA
python3 -m venv /tmp/rev && /tmp/rev/bin/pip install -e ".[dev]"
```

The wheel path (no repo import):
`pip wheel . --no-deps -w /tmp/b`, fresh venv, `pip
install /tmp/b/chimera-0.1.0-py3-none-any.whl pytest`,
`playwright install chromium`, then `chimera doctor`
(expect 10/10 + chromium ready + sandbox label) and
`chimera codecheck --demo` (expect 7/7 `[ok]`). Golden
path: serve + submit + verdict + export + replay per
`docs/engineering/M5-VALIDATION.md` §1 (21 checks).

Negative controls to re-run: `trust=mallory` → 400;
untrusted codecheck with `PATH` neutered of sandbox
binaries → "refusing to execute untrusted" (exit 3);
`--trust-local` → runs labeled `none(...)`; tampered
receipt → `signed-invalid`; wrong key → `signed-invalid`;
unsigned → `valid: false`; stale recovery key →
single-winner takeover + orphan marked (see
`tests/test_m5g01_trust.py`, 25 tests).

## 5. Capability → code/test map (abridged)

| Claimed capability | Code | Tests | NOT claimed |
|---|---|---|---|
| Local browser task runs + deterministic verdict | workbench/executor.py, chimera/ | full suite | Live-site generality |
| External code-claim check, sandbox-first | veritas/codecheck.py, workbench/codeclaim.py | test_g12, test_g13, test_m5g01 | Sandbox on hosts without one (refuses) |
| Policy denial + approvals | guard/authz.py | test_g04, test_g20 | Multi-user auth |
| Evidence export + offline replay | workbench/chronicle.py, benchmarks/bundles.py | test_m4g06, test_g05 | Authenticity of unsigned bundles |
| Signed receipts (HMAC, shared key) | benchmarks/receipts.py | test_g09 | Truth of observations; public-key identity |
| Read-only MCP/SDK verification | mcp/server.py, chimera/sdk.py | test_m4g05, test_m4g07 | MCP write tools |
| Recovery with fencing | recovery/plans.py, workbench/store.py | test_g20, test_m5g01 | Auto-repeat of unknown effects |

Unsupported by design: public/multi-tenant SaaS,
Windows, Python >3.12 / 3.9-EOL promise (policy pending),
live-model trials (0 run), human adjudication (0/184).

## 6. Review checklist

1. Trust default: any untrusted execution without sandbox?
2. Fencing: any key completion/release that can clobber?
3. DNS: any re-resolution after the guard?
4. Receipts: any consumer treating unsigned as trusted?
5. Docs vs behavior: CLI/HTTP/SDK/OpenAPI drift?
6. Tests genuine: would each negative fail pre-fix?
7. Secrets: none in tree, logs, or wheel?
8. Frozen bytes: `docs/engineering/verify-frozen.sh` green?

## 7. Human review instructions (PREPARED, NOT PERFORMED)

No independent human review has occurred; the machine
reviews in M4/M5-SKILLS-AND-REVIEWS.md are not human
sign-off. To run one: owner nominates 1–2 reviewers with
no implementation role (conflict disclosure: all code to
date is single-agent authored; reviewers must be
independent of the authoring loop), grants read access to
this package + the candidate tree, and records scope,
time spent, findings, and disposition in
`docs/engineering/M5-HUMAN-REVIEW.md`. Reviewers should
execute §4 themselves, not trust these logs. Do NOT send
reviewers the blinded 184-episode packet or answer keys
— benchmark adjudication (M5-G06) is a separate consent
track. Owner action: nominate + authorize + set scope.
