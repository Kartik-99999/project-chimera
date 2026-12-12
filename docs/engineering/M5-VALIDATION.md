# M5 validation (install matrix, UX, experiments)

Source tree for this record: `f3636eb` (M5-G01 flip; code
`d8089d4`). The wheel below was built from the clean tree at
that revision. Per M5-G02 the matrix is RE-RUN on the exact
final code revision before delivery; rerun rows are appended,
never overwritten.

## 1. Clean-install matrix

Wheel: `chimera-0.1.0-py3-none-any.whl`, 651004 bytes,
sha256 `1dc30ed9a44fb0927089734a8e361fe8efc2e0f41b406ab27b
df5d5b4cede9a8` (built `pip wheel . --no-deps` from clean
`f3636eb`; 173 files incl. 12 `workbench/web/` assets).
Windows: NOT tested, NOT claimed. Linux: CI cells only.

| Cell | Host | Python | Playwright | Chromium | Result |
|---|---|---|---|---|---|
| A | macOS 27.3 arm64 | 3.9.6 system | 1.60.0 | 148.0.7778.96 (build 1223) | PASS |
| B | macOS 27.3 arm64 | 3.12.16 brew | 1.66.0 | 160.0.8195.19 (build 1259) | PASS |
| CI-py39 | ubuntu-24.04 x64 | 3.9.x | pinned CI | CI chromium | PASS (run 49000167728) |
| CI-py311 | ubuntu-latest | 3.11.x | pinned CI | CI chromium | PASS (same run) |
| CI-py312 | ubuntu-latest | 3.12.x | pinned CI | CI chromium | PASS (same run) |

Each macOS cell: fresh `python -m venv`, `pip install
<wheel>` (deps resolve from PyPI: playwright + greenlet +
pyee + typing_extensions), `playwright install chromium`,
then, importing ONLY the installed wheel (asserted
`chimera.__file__` under the cell):

- `chimera doctor`: 10/10 packages, chromium ready,
  `sandbox.label` + `untrusted_codecheck` reported (A:
  `sandbox-exec(net)`/sandboxed).
- Wheel-only `codecheck --demo` without pytest: loud
  refusal ("cannot import pytest; install the dev
  dependencies") — then with pytest (A: 8.4.2, B: 9.2.0):
  all 7 scenarios `[ok]`.
- MCP stdio: pre-handshake `tools/list` refused
  ("initialize first"); full handshake lists exactly 3
  read-only tools; exit 0.
- UI: `/workbench/` 302 → `/workbench/web/` 200 (26 KB
  HTML); `js/app.js` 200; unknown asset 404.
- Golden driver `docs/engineering/m5g02_golden.py`
  (vendored; stdlib + installed wheel, refuses repo
  imports): 21/21 checks BOTH cells — submit 201,
  verdict verified-success, 9-event timeline,
  replay-agrees, export 200, offline `chimera replay`
  verified, cancel accepted + honest terminal, Guard
  binding→approve→manual-recover done, self-approval
  400, receipt unsigned/signed-valid/tampered/wrong-key,
  backup→restore verdict match, pre-M5 DB auto-migration
  (owner column added). Both cells ran the vendored file
  (cell A port 8241, cell B port 8242).
- Dependency float noted: cell B resolved newer
  playwright/pytest than cell A; both green. No pin
  change made (CI pins govern the release tree).

CI Linux (run 49000167728 on `f3636eb`, 10/10 green):
1749 passed ×3 legs (= 1724 + 25 G01 tests), 38 subtests
on 3.11/3.12, 106/106 node, lint/pip-audit/packaging/
SBOM/gitleaks/research-smoke green. Packaging job proves
clean-wheel install + import on Linux.

Local full suite (macOS arm64, .venv py3.9.6,
`f3636eb`): 1744 passed, 5 skipped (4 "no container
runtime answers", 1 "RLIMIT_AS unenforced on macOS" —
justified platform skips; Linux CI legs execute the
same tests with 0 skipped; 1744+5 = 1749 = CI count).

G02 rerun rows (final code revision): PENDING (G07/G08).

## 2. UX walkthroughs (M5-G03)

PENDING — task walkthroughs, quickstarts, a11y, demo
script land here.

## 3. Experiment provenance (M5-G04)

PENDING — recompute results and benchmark feasibility
land here; versioned records stay beside the experiments.
