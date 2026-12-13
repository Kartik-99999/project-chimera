# M5-G07 — Release candidate v0.1.0: build, supply chain, support policy

Date: 2026-12-12. Candidate source: branch
`eng/chimera-release-assurance` (exact SHA recorded at the G07
gate commit; no tag/release/merge at this goal).

## 1. Python 3.9 support policy — RECOMMEND RETIRE, RETAIN PENDING

State checked (metadata, constraints, deps, CI):

- `pyproject.toml`: `requires-python = ">=3.9"`, classifiers
  3.9–3.12; per-interpreter pytest pins (9.2.0 on ≥3.10,
  8.4.2 on 3.9).
- CI matrix: 3.9 (pinned to ubuntu-24.04 — setup-python no
  longer ships 3.9 on the newest runners), 3.11, 3.12.
- Sole standing waiver PYSEC-2026-1845 exists ONLY for the 3.9
  leg (pytest 8.4.2 `/tmp` predictability; local users only),
  scoped via `--ignore-vuln` on that leg alone.
- Upstream: 3.9 EOL 2025-10-31, final 3.9.25, no further fixes
  (M4-G13 verified). Benchmark tooling (BrowserGym) already
  excludes 3.9 (M5-G04).

RECOMMENDATION: the owner should approve retiring 3.9 from the
developer preview (bump `requires-python` to `>=3.11`, trim
the 3.9 CI leg and its waiver). Rationale: no upstream
security maintenance exists to promise; the runner pin is
already fragility debt; every 3.9-only pin/waiver is preview
scope with no security story.

NOT DONE unilaterally: dropping a supported version is a
breaking change requiring owner approval. The matrix is
retained and the policy decision is PENDING (ledger
constraint). If the owner keeps 3.9: risk (unpatchable
interpreter), narrow waiver, expiry/revisit triggers
(interpreter CVE in our threat model, setup-python dropping
3.9 on 24.04, dependency floor above 3.9), and security
limits are already documented in M4-G13 + requirements-dev.txt
+ threat_model.md; this project promises no upstream security
maintenance on 3.9 either way.

## 2. Supply-chain verification (first-hand, 2026-12-12)

- CI action pins re-verified via the GitHub API against live
  tags: checkout@11d5960a = v4 ✓, setup-python@a26af69b = v5
  ✓, setup-node@49933ea5 = v4 ✓, gitleaks v2 tag object peels
  to ff98106e ✓ (matches M4-G13 same-day check; tags unmoved).
- No container images: runners are GitHub-hosted
  (`ubuntu-24.04` / `ubuntu-latest`), no digests to pin.
- Install/audit closure: `constraints-ci.txt` pins verified by
  the pip-audit × 2 + packaging CI legs on the candidate SHA
  (recorded at the gate); SBOM generated locally below.
- gitleaks full-history leg re-runs on the candidate; no key
  material added in M5 (G05/G06 checks were presence-only).

## 3. Candidate build (clean tree, recorded toolchain)

- Source: clean `git status`, branch
  `eng/chimera-release-assurance`.
- Build env (fresh venv, pinned): CPython 3.12.16, pip 26.2.2,
  setuptools 80.9.0, wheel 0.45.1; macOS arm64.
- Version 0.1.0 confirmed appropriate: unpublished, no 0.1.0
  tag/release exists (only historical `v1.0-demo` tag).
- Wheel (CI-identical command `pip wheel . --no-deps`), built
  FOUR times across two trees. CORRECTION (G08 review R2,
  confirmed first-hand): wheel bytes are clock-fragile (zip
  member mtimes) — same-tree rebuilds a minute apart differ
  (`a5cfa357…` vs `ae32b334…`); the first pair matched only by
  same-minute luck. VERIFY-BY is the content-hash (sorted
  name+bytes over the 173 files), stable per tree:
  `b6fd87ac…` (pre-hardening), `d42178f4…` (post-hardening),
  `e8a8e8ec150da096d0dae90a874e8960d470efd78b28cf67365e710143d22daf`
  on the candidate tree (each delta fully explained: README
  edits → dist-info/METADATA; file list identical throughout).
  Byte-sha256 of any
  single artifact (e.g. `e5675ae0…`) identifies THAT file
  only — a rebuilder MUST compare content-hashes, never
  byte-hashes. Reviewer side note (their cell, not
  re-verified): stock pip 21.2.4 `pip wheel` misnames output
  `UNKNOWN-0.0.0`; builds need the pinned modern toolchain
  above (the README `pip install` path is unaffected via
  build isolation).
- Sdist (PEP 517 backend), built TWICE: bytes DIFFER
  (`73247c05…` vs `d1b1c94b…`, first at gzip byte 5). Cause
  characterized, not hand-waved: gzip mtime + 48/311 tar
  members carry fresh mtimes (regenerated dirs/PKG-INFO).
  Extracted contents are byte-identical (`diff -rq` clean);
  stable content-hash (sorted name+bytes):
  `422b69d9b78737948862fc0c390f737fe939184f191b184dbe13a67bbb5cf348`
  on that tree; rebuilt on the candidate tree (`9a7e3ac`,
  271 files): content-hash
  `d50c6588b9f79cf02f21fe17eedb12bba921c54243292ced416acb13d4e81053`
  (delta = test hardening + README/CHANGELOG, all expected).
  `SOURCE_DATE_EPOCH` does NOT fix this toolchain (still
  differs) — recorded, not retried endlessly. VERIFY-BY for
  BOTH artifacts: the content-hash procedure (sorted
  name+bytes), never byte-sha256 — see the wheel correction
  above.
- Build artifacts live in `/tmp` only; nothing added to git;
  frozen evidence untouched (`git status` clean after builds).

## 4. SBOM + install/uninstall + smoke (fresh venvs)

- SBOM (`tools/sbom.py` on the project env): 39 packages,
  playwright present; sha256
  `b77c30ff0fe67ea1f87749a8c959d5bed30059e6238f8b7c780a3df6c037335b`
  (kept in `/tmp`; CI regenerates it on the candidate).
- Install: wheel installs clean on CPython 3.12; `import
  chimera, chimera.safety, chimera.tracing` ok; `chimera
  --help` lists all 14 commands.
- Uninstall: `pip uninstall -y chimera` removes the package
  (`import chimera` → ModuleNotFoundError after). State lives
  in `data/` inside the checkout (verified in
  `workbench/server.py`) — uninstall never touches it; a fresh
  clone starts clean. Documented in README (uninstall/update
  snippet added this goal; no in-place upgrade supported).
- Local-first re-verified: server binds `127.0.0.1`, refuses
  non-loopback Host with 403, no `0.0.0.0` in
  chimera/workbench/mcp code.

## 5. Doc reconciliation

- CHANGELOG: 0.1.0 candidate entry accurate (features,
  assurance counts, known limits incl. 3.9-EOL + no
  live/human results). No change needed.
- SECURITY: supported-versions + 3.9-EOL caveat accurate.
- README: install path verified; added 3.9 caveat +
  uninstall/update snippet (state path verified in code).
- RELEASE: updated to M5 (ledger ref, feature rows → M5
  records, checklist with M5 CI history + candidate run TBD,
  limitations + recompute/p-value/spoof notes, 5 blockers).
- Rollback: unchanged (checkout previous verified SHA;
  additive-only state). No production-ready language; no
  external-benchmark/human/live claims beyond what exists.

## 6. Draft release notes (v0.1.0 developer preview, UNPUBLISHED)

Single-user loopback tool for Guard-authorized browser/coding
execution with deterministic model-free verification,
sealed evidence, receipts, and a claim ledger. Interfaces:
CLI (14 commands), loopback HTTP API + OpenAPI, Python SDK,
read-only MCP server, Workbench UI, Research Console.
Install: README quickstart (~5 min, no key). Requirements:
CPython 3.11+ recommended (3.9–3.12 accepted pending the
owner's 3.9 decision), git, one-time network for installs.
Limitations: local fixtures only; one benchmarked workflow;
no live-model results; no human adjudication (0/184); 3.9 is
upstream-EOL; not production / multi-tenant ready. Verify any
asset against the hashes in §3 before use.

## 7. Minimum safe demo (no server, no browser, no key)

```sh
python3 -m venv /tmp/chimera-min && /tmp/chimera-min/bin/pip install <wheel> pytest
/tmp/chimera-min/bin/chimera doctor
/tmp/chimera-min/bin/chimera codecheck --demo  # 7 scenarios, all [ok]
```

(`pytest` is required: without it the demo fails loud with
"cannot import pytest; install the dev dependencies first" —
G08 review R1, reproduced verbatim.)

(Complete flagship path with server+browser: RELEASE.md.)

## 8. Owner approval checklist (exact revision + action)

- [ ] Approve the exact candidate SHA (recorded at gate).
- [ ] Decide Python 3.9: retire (recommended) or keep with
      documented risk (§1).
- [ ] Independent human release review (G08; absent → the
      candidate stays pre-release).
- [ ] Merge authorization for the exact SHA (G08).
- [ ] Tag/release/publication authorization (G08; separate
      from merge). No action is taken without it.

## 9. Gate evidence (filled at gate)

- Exact candidate SHA + remote equality: `9a7e3ac` (verified
  equal; review-fix commit on top of hardening `153fd33`).
- Candidate CI run (10/10 required): push 49013979059 10/10
  green; PR 49013983520 10/10 after same-SHA rerun. Per-leg
  1749 passed × 3 + 38 subtests (3.11/3.12), 106 node.
- Flake on prior gate SHA `7b313a5`: push run 49012554673
  failed 1 test on leg 3.9 only
  (`test_noncooperative_wedge_recovers_slot_and_next_runs`,
  `slots_held == 1`, log retained in `/tmp`). Same-SHA PR run
  49012559799 went 10/10 (incl. leg 3.9). Root cause: TEST
  race — the worker settles the store row before releasing
  its slot in `finally` (`workbench/executor.py`), and the
  test asserted `slots_held == 0` with no wait after the
  store-poll returned. Product releases exactly once
  (abandoned-aware + `max(0, ...)` guard); no leak. Fixed
  test-only with a bounded wait mirroring the test's own
  reclaim loop; new commit is the candidate.
- Local ruff 0.8.6: clean. Node (CI-exact command): 106/106.
  Full pytest: 1744 passed + 5 skipped in 482 s (0 failures;
  skips: 4 no-container-runtime, 1 macOS rlimit — each
  confirmed by marker + runtime check).
- Frozen-bytes check: unchanged (3001 files).
