# M4-G14 — Developer preview candidate build record (v0.1.0, unpublished)

Date: 2026-12-12. Branch `eng/chimera-release-assurance`.
No tag, no GitHub release, no deploy — owner approval required
for all three.

## Local build (this record's artifacts)

Built from a clean worktree state at `0953359` with CPython
3.9.6 (macOS arm64):

- Wheel: `chimera-0.1.0-py3-none-any.whl`
  sha256 `d479d89771bf5f5528c2f6055cdea59f438780bb69f4769d64a6a36697e03b97`
- SBOM (`tools/sbom.py`): 39 packages, playwright present
  sha256 `34618e6861f5e4dc2b430803e1f8c7b05e04ed5c9035ab83030a9bcc2e157b06`
- Build artifacts live in `/tmp/chimera-preview-build/` (local
  only, not committed); CI's packaging job reproduces the
  wheel + SBOM + checksums on every run.

## Clean-install verification (all observed, this goal)

- Fresh venv + wheel: `chimera doctor` reports 10/10 packages
  + Chromium ready.
- `pip install . ".[dev]"` + `playwright install chromium` +
  `chimera codecheck --demo`: 7/7 `[ok]` (also covered in CI
  by `test_clean_wheel_install_run_verify_inspect`, green on
  3.9/3.11/3.12).
- Wheel-only install honestly refuses the demo without pytest
  ("install the dev dependencies first") — refusal, not crash.
- Every README command was executed verbatim (doctor, demo,
  verify example, benchmark validate, MCP stdio exit 0).

## Supported environments

CPython 3.9–3.12 (3.11+ recommended; 3.9 upstream-EOL, kept
with documented triggers), macOS + Linux, Node 22 for the JS
tests only. Chromium via `playwright install chromium`
(system deps via `--with-deps` on Linux CI).

## Migration, rollback, troubleshooting, security

- Migration/rollback: `docs/RELEASE.md` (additive SQLite
  schema, no destructive migrations; roll back by checking
  out the previous verified SHA).
- Troubleshooting: `docs/user_guide.md` + `docs/CLI.md`;
  `chimera doctor` diagnoses installs.
- Security reporting: `SECURITY.md` (private report path,
  scope, safe harbor). No secrets in tree (gitleaks green).
- SaaS is OUT OF SCOPE: loopback-only server; public serving
  needs the prerequisites in `docs/DEPLOYMENT.md` (auth,
  tenant isolation, per-user sandbox/storage, secrets,
  abuse limits, audit) — none exist; do not proxy the
  loopback port as a shortcut.

## Draft release notes status

`CHANGELOG.md` 0.1.0 entry + `docs/RELEASE.md` checklist are
the draft notes, ready for owner review. Human review and
owner decisions (merge/tag/deploy, 184-audit nominates,
live-model approval) remain open blockers.
