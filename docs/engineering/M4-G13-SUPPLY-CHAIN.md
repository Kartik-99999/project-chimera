# M4-G13 — Supply chain, CI, and operations review

Date: 2026-12-12. Scope: CI workflow, pins, scans, SBOM,
secrets, waivers, Python support policy, stress measurements.

## CI structure (`.github/workflows/ci.yml`, ordinary CI only)

10 jobs, no credentials anywhere: python-tests × 3
(3.9 on ubuntu-24.04, 3.11/3.12 on ubuntu-latest),
js-tests (Node 22), lint (ruff 0.8.6), packaging
(clean install + SBOM + wheel checksums), research-smoke
(verifier-accuracy reproduce), pip-audit × 2 (3.9 + 3.11
resolutions), gitleaks (full history). `permissions:
contents: read`. Live-model work is banned from CI by header
comment (G11 BLOCKED independently).

## Action pins (re-verified 2026-12-12 via GitHub API)

- actions/checkout@11d5960a… = v4 ✓
- actions/setup-python@a26af69b… = v5 ✓
- actions/setup-node@49933ea5… = v4 ✓
- gitleaks/gitleaks-action@ff98106e… = v2 ✓ (authentic
  2025-04-17 commit; the v2 tag object peels to it — the
  tag did NOT move; an earlier raw-ref comparison was a
  tag-object vs commit mixup, corrected).

## Dependency constraints and scans

- `constraints-ci.txt` pins the verified-green closure
  (playwright 1.65.3/1.60.0, pytest 9.2.0/8.4.2, pyyaml,
  ruff 0.8.6, pip-audit per interpreter). Bump rule is
  documented in the file (green suite + audit to move).
- pip-audit scans BOTH resolutions (markers pick pins).
  Single waiver: PYSEC-2026-1845 (predictable
  /tmp/pytest-of-{user} dirs; local UNIX users only), scoped
  to the 3.9 leg via `--ignore-vuln` on that leg alone,
  documented in requirements-dev.txt + threat_model.md.
  Precise, dated, scoped — accepted residual, no change.
- SBOM (`tools/sbom.py`): installed distributions with
  name/version/license/requires; CI asserts playwright is
  present and prints wheel + SBOM checksums. Adequate for a
  local-first preview (closure documentation, not airmail).
- gitleaks full-history: green on every branch run including
  the G11/G12 commits (no key material; the `sk-test` string
  is a synthetic rejection fixture, untripped).

## The CI failure and fix (this goal)

Every branch run failed on ONE test in TWO legs:
`test_clean_wheel_install_run_verify_inspect` on 3.11/3.12
(3.9 green). Cause: the test's fresh venv installs latest
Playwright unconstrained while CI's outer env pins 1.65.3;
the venv's Playwright wanted `chromium_headless_shell-1259`,
absent from the outer-populated browser cache (3.9 resolves
an older Playwright whose build matches — hence green).
Fix (`cdeb068`): the venv runs the documented `playwright
install chromium` itself (README/QUICKSTART/CLI.md UX) —
user-faithful, version-drift-proof. PROVEN: run 48984024842
all 10 jobs green, including the previously failing 3.11/3.12
legs (1718 passed each, 0 failures, 0 skips; userns OK × 3;
ruff clean; pip-audit clean + 1 scoped ignore on 3.9).

## Python 3.9 EOL decision (no breaking change)

Upstream policy (devguide, verified): 3.9 EOL 2025-10-31,
final 3.9.25, no further fixes. Actual compatibility: full
suite green on 3.9 (this goal), constraints carry per-3.9
pins, setup-python needs the 24.04 runner pin (already in
CI). DECISION: keep 3.9 supported — dropping it would be a
breaking change requiring owner approval, and nothing
forces it today. Recommend 3.11+ for the preview;
3.9 supported-but-EOL with revisit triggers: an interpreter
CVE in our threat model, setup-python dropping 3.9 on
24.04, or a dependency floor above 3.9.

## Secret handling

No secrets in CI, tree, or docs. Live path takes
`MODEL_API_KEY` from the environment only; `llm.py`
redacts every error message; the G11 approval gate rejects
key material in files. gitleaks green corroborates.

## Stress measurements (raw, bounded, local)

`docs/engineering/m4g13-stress/bench_stress.py` + RESULTS.json
(macOS arm64, CPython 3.9.6): 800 executions across 32
threads in 0.068 s with 0 errors; 1M cancel-checks in
0.112 s; 1 MiB artifact write 0.0012 s with byte-exact
readback; 20 CLI replays med 45.5 ms (42.5–47.6);
500-row backup 0.0010 s + reopen 0.0007 s. Distributions
are single-run observations, not SLAs.
