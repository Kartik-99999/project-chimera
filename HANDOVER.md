# Handover — Chimera mission, engineering branch

Mission: `CHIMERA_MUSE_SPARK_MISSION.md` (Muse Spark 1.3 autonomous
engineering; evidence over explanation; full text with the user).
Branch: `eng/chimera-mission` (remote HEAD at last push below).
Default branch untouched; no PR opened yet; no force-pushes.

## Remote state

Branch `eng/chimera-mission` on
https://github.com/Kartik-99999/project-chimera, HEAD `301a5f7`.
Draft PR: https://github.com/Kartik-99999/project-chimera/pull/1
(opened for review; DO NOT merge without explicit authorization).
at this writing (verify with `git ls-remote` / `gh run list` —
a newer CI/local commit may exist; see "Next steps").

Commits (oldest first, all pushed and CI-covered):

- `c02aa03` Fix encoded path-traversal bypass in workbench static
  serving (`/docs/%2e%2e/…` served out-of-allowlist files, 200;
  symlinks followed out of root). Fix: decode-first allowlist +
  resolved-path containment. Tests: `test_static_denies_encoded_`
  `traversal`, `test_static_denies_symlink_escape`.
- `22f1905` Fix all 37 ruff violations; `[tool.ruff]` config
  (py39, E4/E7/E9/F). `ruff format` deliberately NOT gated.
- `fc203f1` CI: pytest matrix, node tests, ruff, packaging,
  pip-audit, gitleaks. pytest>=9.0.3 on py>=3.10 (PYSEC-2026-1845;
  3.9 keeps 8.x — pytest 9 needs >=3.10). `.gitleaks.toml`
  allowlists the dummy `tests/test_llm.py` fixture key by value.
- `aefbf0c` Baseline B workflow-scoped target authorization
  (`CREATE_PROJECT_TARGETS`), post-response staleness revalidation,
  tag capture. Verified in real Chromium against demo_app (2/6
  controls authorized). 4 new tests.
- `6cbbeb6` Malicious-page injection regression:
  `tests/fixtures/malicious_create_project.html` + real-Chromium
  end-to-end test proving payload exposure (user message only) and
  false-claim detection (P1✓ P2✗ → flagged).
- `930074c` Password-field redaction from model prompts
  (`REDACTED_VALUE`; secret never read).
- `e863b88` Fix Linux-only header overflow failing CI (DejaVu fonts
  → 1465px header). Hamburger ≤1150px; squeeze range extended to
  1500px; dossier test at 1600px viewport. Reproduced bisected via
  Docker font matrix; 22/22 on macOS + DejaVu-Linux.
- `15527e0` CI: 3.9 leg pinned to ubuntu-24.04 (setup-python lacks
  3.9 on newest runners).
- `2cda394` Versioned verification contracts
  (`benchmarks/contracts.py` v1): tri-state checks, registry of 16
  judges (incl. studio), run-identity binding, strict output
  validation (`ContractError`), offline `replay_from_disk`;
  executor 15-way if/elif collapsed; tri-state verdict mapping
  (inconclusive → insufficient-evidence). 17 new tests.
- `051efd1` Harden `test_provenance_graph` stale-DOM race (stamped
  input + settled waits; was flaking locally and in CI).
- `d309362` Frozen-report recomputation as regression tests
  (`tests/test_frozen_reports.py`, 12 tests) + `ERRATA.md`:
  model-b 30 eps / 20 claims / 18 verified / 2 false (both
  S-NORM/I-SPACE), 116 calls / 181,910 tokens, safety zeros —
  all match; matched-budget §2.1 + 20/20 agreement match.
  Findings: latency 13.3 s includes warm-up calls (measured-only
  13.54 s); Wilson bounds carry 0.1pp rounding noise.
- `a38a569` verifier-accuracy-v1 experiment: 13/13 labels match
  (precision/recall 6/6, H1/H2/H3 PASS, E-leg unavailable).
  Run: `experiments/verifier-accuracy-v1/runs/20261204T155119Z/`.
- `d802853` HANDOVER.md checkpoint + README 788 → 887.
- `9ccfac5` Baseline B cancellation regression tests (pre-cancelled
  → zero model calls; mid-run → stops at next boundary). 19/19.
- `7247491` Tamper-evident seals (`workbench/seal.py`): per-run
  sha256 sidecars, `seal_path` column + migration, executor wiring,
  live API status, T-12 doc update with honest trust limits.
  7 new tests + server assertion.
- `68f1430` HANDOVER refresh.
- `ed80bfc` contracts-accuracy-v1 experiment: 14/14 across
  sauce/wiki/flipkart judges, H1–H4 PASS (precision/recall 7/7,
  replay agreement 14/14). First run's H1 7/8 was a fixture flaw
  (short title vs 12-char judge floor) — preserved with NOTE.md,
  fixed, re-run; floor limitation reported as a finding.
- `521ad61` Fix resume-loop self-deadlock flaking CI:
  `wait_submitted(len()+1)` raced the worker (caught via
  timestamped logging); absolute counts + worker-exit poll in
  test_sequences/test_campaigns. 25/25 stress green.
- `880b8d0` HANDOVER refresh.
- `9e77263` Reproducible CI constraints (`constraints-ci.txt`,
  markers for 3.9) + MIT license metadata in pyproject; CI
  installs via constraints; pip-audit scans installed env.
- `4162a82` HANDOVER refresh; README 898.
- `62992ac` Seal badge driven by live API seal data
  (`sealBadge` in format.js; sealed N/M, broken pill, dim
  unsealed, nothing live) + 5 node tests; CI node glob
  extended (93 green). Build byproducts gitignored.
- Held-out audit verified still 0/184, reviewer empty — human
  review remains blocked (no authorized reviewers).
- `6f81a52` Explicit per-request confirmation for user-profile runs
  (fail-closed `confirm_profile=true` gate; campaigns/sequences
  never forward profiles; UI unaffected).
- Independent subagent review of the branch (read-only): 8 majors,
  15 minors, 5 nits; full report in session tool-outputs.
- `b434b91` Review fixes M1-M3/M7-M8/m5-m6/m11/m15: exact-path
  containment + resolved-name .db/dotfile denial (pre-fix FAIL
  verified), seal↔record path binding, seal TypeError/empty fixes,
  absence re-checks, HEAD redirect parity.
- `8091321` Review fixes M4-M6/m1-m4/m9/m12-m13/n3/n5: replay never
  raises, registry rebinding guard, studio-partial sign-off test,
  blocked telemetry for auth/stale refusals, live-property
  password redaction, TOCTOU docs, padded-name refusal.
- `1b2e1ed` HANDOVER refresh.
- `9c93030` pip-audit rescoped to our dependency closure on 3.9+3.11
  (bare-env scan had failed on runner setuptools; auditing the
  constraints file pulled in the scanner's own urllib3). 3.9 leg
  waives only accepted PYSEC-2026-1845; both legs verified green
  locally (3.9: 1 ignored).
- `1d949ff` HANDOVER refresh.
- `7a9f38e` Popup/navigation boundary guards for Baseline B
  (auto-close popups, record main-frame departures in trace +
  sidecar `boundary_violations`, counted in blocked_attempts).
  Fake-event unit test + real-Chromium probe (window.open +
  example.com) both green. 21 baseline_b tests.
- `20a789b` HANDOVER refresh; README 910.
- `ca5e955` contracts-accuracy-v2: crates+steam legs, 9/9 H1–H4
  PASS (combined 5 contracts / 23 conditions / 12+12 / replay
  23/23). Runner/analyzer shared with v1 via exp_dir param;
  v1 data untouched, v1 re-analysis green.
- `312647c` HANDOVER refresh; README 912.
- `c620b97` Ship demo_app pages as package data with a repo-first
  fallback resolver (`demo_asset_path`); sdist+wheel contents
  verified; fallback proven from a sourceless layout; byte-sync
  pinned by test. Source-checkout design documented (only
  `chimera` ships; full runs need the repo).
- `b644cc3` HANDOVER refresh; README 914; draft PR #1 open.
- `e2ebfcc` Adversarial static-server sweep (26 vectors, 0 leaks)
  committed as edge-case regressions; 20/20 macOS+Linux.
  Provider-neutral model config verified existing (env overrides);
  live use still blocked on credentials.
- `2178c1e` HANDOVER refresh; README 915.
- `4567e08` Judge crash guard: hostile-evidence fuzz over all 16
  contracts found real tracebacks (e.g. sauce list(None));
  judge_contract now converts judge exceptions to ContractError.
  Sweep committed as tests/test_contracts_fuzz.py (21k combos,
  0.4 s); both tests fail pre-fix (stash-verified).
- `104385b` HANDOVER refresh; README 917.
- `4d912e9` API input hardening: 40-case probe found 3 request
  killers (non-str workflow_id crashed submit; oversize bodies
  reset connections). Typed submit guards + bounded body drain;
  probe re-run BAD 0. PUT/PATCH stay stdlib 501 (accepted).
- `1ec3414` HANDOVER refresh.
- `50f6a44` Independent pilot reproduction with current code:
  re-ran the frozen mb-v1 pilot manifest (5 arms x 3 eps) into a
  fresh dir; 10/10 measured episodes match frozen outcomes
  (incl. margin-thin replay-2500). Frozen dir untouched.
- `85be096` HANDOVER refresh.
- `9b0a5d2` Profiles root restricted to 0700 (profile dirs already
  were); roundtrip test pins both modes. Full suite re-verified:
  917 pytest + 93 node green.
- `cc0ff6f` HANDOVER refresh.
- `8c485f7` contracts-accuracy-v3: bbc+github legs, 9/9 H1–H4
  PASS (combined 7 contracts / 32 conditions / 16+16 / replay
  32/32). One pre-run DESIGN correction (flag counts 5/5→4/4),
  noted in REPORT.
- `cfec6dc` HANDOVER refresh; README 919.
- `0aebb12` Review round 2 fully disposed (20 files): 7 majors
  (exact-symlink binding, dotdir depth, hardlink nlink deny,
  padded-name capture guard, replay NUL/bytes, seal loop
  RuntimeError, cache poisoning via per-UID 0700 + re-verify) +
  12 minors + 4 nits (fail-fast departures, pre-load guards,
  studio URL authority, executor pins, telemetry note, test
  granularity/counts/filter pins, profile='' reject, request
  timeout, seal-catch widen, strict-confirm + asset-name +
  violation-cap + recorder-lock). 185 touched tests green.
- `9871970` HANDOVER refresh; README 934.
- `2311e17` Docs: architecture scope note; report-aggregation
  audit (warmup exclusion, all-or-nothing gating, Wilson refs
  sound — no code change).
- `5722cb1` HANDOVER refresh.
- `8629f73` Studio validation fuzz committed (24 hostile cases,
  zero tracebacks, 0.01 s) as tests/test_studio_fuzz.py.
- `beaa555` HANDOVER refresh; README 935.
- `3a2d62a` Store filter/sort type validation: hostile values
  raised raw InterfaceError; now typed ValueError (API maps to
  400). Pre-fix FAIL verified via stash.
- `2110a6d` HANDOVER refresh; README 936.
- `4162f94` Campaign/sequence spec fuzz committed (12 hostile
  shapes x both runners, all WorkflowValidationError, 0.02 s).
- `8263d7e` HANDOVER refresh; README 938.
- `301a5f7` contracts-accuracy-v4: gsearch+so legs, 9/9 H1–H4
  PASS (combined 9 contracts / 41 conditions / 20+20 / replay
  41/41). Search-task category now covered.

## Baselines (observed, not claimed)

- Base `1ed94f5`: 847 pytest (838 + 9 browser) + 88 node, all green.
- Test-count reconciliation: 788 (stale README) → 847 (SUBMISSION)
  → 938 collected (+91 branch tests; +38 subtests). README current.
- Env: `.venv` (py3.9.6, playwright 1.60.0, pytest 8.4.2),
  /tmp 3.12 venv (pytest 9.2.0, 849 green at the time);
  Chromium 148 (ms-playwright). No `.env`, no `MODEL_API_KEY`:
  **live-model evaluation is BLOCKED** (no credentials/budget).
- Live loop verified 2026-12-04: Workbench API → real Chromium →
  `verified-success`, P1–P3 stored, snapshot artifact 200.

## CI status

GREEN: runs for `9c93030` and `1d949ff` completed success on every
job (pytest 3.9/3.11/3.12, node incl. new workbench tests, ruff,
packaging, both pip-audit legs, gitleaks). Earlier failures along
the way were diagnosed, never waived: DejaVu-font overflow (fixed
in CSS), setuptools-runner-cruft audit scope (rescoped), two
instances of the sequences resume self-deadlock on pre-fix commits
(root-caused and fixed in `521ad61`). Newest run covering
`7a9f38e` was queued at handover time — confirm it lands green.

## Known risks / follow-ups

- Popup/navigation/network boundaries for Baseline B beyond the
  task-allowlist (request interception) not yet implemented.
- Timeouts/cancellation/resource-limit audit (Phase B tail) open.
- Task-diversity expansion (Phase D): verifier-accuracy-v1 covers
  create-project only; next: fixtures for 2–3 more workflows.
- Human audit (Phase H): 0/184 held-out decisions presumed
  unchanged — needs authorized reviewers; research stays
  provisional. Do NOT fabricate adjudications.
- Test counts: 940 pytest collected (+38 subtests), 93 node
  (README current after this commit).

## Specialists/agents used

No specialist agent definitions or downloadable skill packs matched
this environment (only general workflow agents; no architecture/
security/QA packs installed — local work only, plus Docker for Linux
reproduction). The mission's GitHub-discovery clause was not exercised
because no capability gap required it; all tasks were completed
directly with executed commands.
All implementation, review, and verification done directly with
executed commands. (If the next session has subagents: use an
independent reviewer on `contracts.py` and the executor migration.)

## Exact next steps

1. Commit this `HANDOVER.md` refresh; push; confirm remote hash.
2. Confirm CI queue drains green on the newest HEAD; investigate
   any red honestly (no weakening).
3. Continue Phase D: second experiment leg — new local fixtures
   for 2+ task categories (form/auth/cart) with faults, reusing
   the contracts registry; freeze DESIGN.md first. Refresh README
   count to 896 in the same docs touch.
4. Then Phase F–I per mission priority (packaging lockfile,
   Workbench seal surfacing in UI, docs accuracy).
