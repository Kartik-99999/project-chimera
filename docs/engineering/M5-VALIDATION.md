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

Clean-user walkthrough (fresh venv + server, real
Chromium, 2026-12-12): first-run doctor → 7-scenario
keyless demo → browser run → run inspector (timeline,
checks, evidence graph, receipt) → verdict explanation
→ receipt verify/tamper → policy denial (400s) →
missing-evidence abstention (`unavailable`) →
emergency-stop freeze (submit 503) → clear (submit 201)
→ receipt-bound export + offline replay. All steps
executed; transcript commands in `docs/QUICKSTART.md`.

Accessibility (guidelines: Vercel Web Interface
Guidelines, fetched 2026-12-12; live Playwright audit
+ computed ratios, no AT available):

- FIXED (5, all live-verified): pill-warn 4.46 and
  pill-bad 4.34 contrast → tokens darkened (now 6.29 /
  5.90); `#cmp-base` + `#rec-reason` placeholder-only →
  aria-labels; lab claim `<a href="#">` → real button
  (11/11 render as buttons); studio import
  label-button (keyboard-dead) → button + file-chooser
  on Enter (verified via `expect_file_chooser`).
- HELD: skip link, focus-visible ring, reduced-motion
  kill-switch, role=alert/status errors, semantic
  buttons, heading order (H1 per view), tab order
  (emergency stop first on Ops), 375px no-overflow +
  hamburger, desktop 1440px. Screenshot-link
  "unnamed" flag was a probe artifact (img alt names
  it — verified by reading).
- NOT TESTED: screen readers / assistive tech, touch
  devices, Windows high-contrast. No WCAG conformance
  claimed. Node suite 106/106 after the fixes.

Quickstarts: QS-1/2/3 in `docs/QUICKSTART.md`, every
command executed verbatim (fresh venv
`/tmp/m5g03-qs`); each states what it proves and what
it does not. `examples/external_agent_claim.py` runs
exit 0 against the served preview. Demo narrative +
recording script: `docs/engineering/M5-DEMO-NARRATIVE.md`
(all beats previously executed; honesty rules
included). Feedback: `.github/ISSUE_TEMPLATE/`
(bug + structured feedback, both opt-in; no
telemetry anywhere — none implemented).

## 3. Experiment provenance (M5-G04)

Independent recompute
`docs/engineering/m5g04-recompute.py` (written from
PREREG + raw schema, not copied): RECOMPUTE-OK —
42/72 denominators, manifest self-consistency +
run binding (e5cee345 / 3d4d010a), 66 judged /
6 abstained (H5: whole noecho cell, oracle-true,
flagged None), H6 denied cell, H7 transfer
12/0/0/18, confusion 24/0/6/36, b=24/c=0,
p=1.192e-07, per-task (6,0)×4, collapsed p=0.125,
gap 0.364 [0.333,0.444] exact, H3 b=12/c=0,
prereg committed 2026-12-12T19:15:52+05:30 before
the confirmatory run commit (+5m45s). Shipped
`m4g10_recompute.py` also green (FAILURES: none).
Task-level p=0.125 stands as the primary
generalization inference: no cross-task
effectiveness claim is supported.

Replication package: `make_manifests.py --check`
exit 0 (byte-identical from seeds); fresh 42-episode
dev replication executed 20261212T183250Z on tree
`49ba45e`: 42/42 episodes, 42 judged, same prereg
(e5cee345), b=12/c=0 — the current code reproduces
the pattern. Bulk traces removed after the summary
(command + stamp preserved here); frozen manifest
still green (3001). No new confirmatory study was
run: the keyless/scripted space is saturated at 4
tasks, and more episodes would not fix the
task-level n=4. Next value is external-benchmark
integration and human adjudication (conditional).

Adversarial DOM-lies: present and honestly negative.
The preregistered spoof fault (queue-drain fixture:
row vanishes, nothing commits, no DOM-visible
inconsistency) disagrees with the independent oracle
(archived set) on all 6 episodes; the verifier missed
all 6 (H2 FNs, retained in REPORT §2). Harness truth
(DOM snapshots) vs external ground truth (oracle
state) stay separated in every episode record.

External benchmark feasibility (one evaluated,
BrowserGym MiniWoB subset; upstream docs only, no
downloads, no stub): browsergym-miniwob 0.14.3
(Apache-2.0, py>3.7) + browsergym-core 0.14.3
(Apache-2.0, py>3.9) + miniwob-plusplus@7fd85d71
(MIT, file:// serving — no servers/accounts).
Verdict: FEASIBLE as an isolated-venv harness.
Blockers: core pins playwright==1.44 (conflicts
with Chimera's 1.60/1.66 — separate venv required);
3.9 excluded; new dep surface (gymnasium, numpy,
pillow, mcp[cli], lxml, bs4) needs a supply-chain
audit; Alpha/unofficial port — no leaderboard
comparability claim. Minimal plan: owner approves
the dep audit → isolated venv + frozen clone →
preregister task subset + task-level analysis FIRST
→ adapter (gymnasium API; verifier judges DOM,
oracle = env reward) → report per-task outcomes +
abstentions. Not started (needs owner approval for
new deps + env lock).
