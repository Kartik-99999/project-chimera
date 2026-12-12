# Mission 4 goal ledger (M4-G00–M4-G15)

Branch: `eng/chimera-release-assurance`. Base: `origin/main` @
`c6fb4c4c9a54268ad471899b0b255c6aee2023a0` (verified latest remote
2026-12-12 via `git fetch`; no newer remote commit) + cherry-picked
owner docs delta `ee72776` → `8b725f2` (no code delta; preserves
prior-branch owner change without merging branches).
Status values: NOT_STARTED / IN_PROGRESS / VERIFIED / PARTIAL /
BLOCKED. VERIFIED = every acceptance criterion executed on the
recorded revision with evidence linked. Counts below reconcile from
this ledger only.

## Baseline (M4-G00, recorded 2026-12-12)

- Remote: `origin/main` = `c6fb4c4` (merge of PR #2); latest main CI
  run `47565091874` success 10/10 (2026-12-05). PRs #1/#2 merged.
  Releases: `v1.0-demo` only. Working tree clean; local stale `main`
  (102 behind) left untouched; no force-push, no reset, no merges.
- Prior six CI failures verified from remote logs, not assumed:
  runs 47558435361/47558461726 @ `8ea619f`, 47560806071/47560812303
  @ `5cd155f`, 47561273994/47561280349 @ `98041d8` (all `failure`);
  recovery green at `8fdf4f9` (47563125257/47563131200), `b6582d8`
  (47564172624/47564176391), `c6fb4c4` (47565091874), `ee72776`
  (47565729727). Failed legs on 47558435361: exactly the three
  python-tests legs (missing PyYAML, restricted userns, pytest-9
  `--version` boundary per RELEASE.md; fix diff in `5cd155f`).
- Frozen evidence: `verify-frozen.sh` green, 2575 files unchanged.
- Test inventory (collection, not execution): 1429 pytest tests
  collected on local macOS python3 (3.9.6). Mission-cited Node
  count (106) is historical until recollected in M4-G13.
- Local runtime: macOS arm64, system python 3.9.6 (pytest 8.4.2,
  Playwright 1.60.0, PyYAML 6.0.2, ruff 0.17.6 — NOTE: local ruff
  differs from CI pin 0.8.6; lint proof must use the pin),
  Homebrew python 3.12/3.14 present, Node v24.16.0 (CI uses 22),
  Playwright Chromium builds present (1148/1223/1254/1255).
- Docs read: README (hackathon-era, rewrite queued in M4-G14),
  review/INDEPENDENT-VERIFICATION.md (prior rating 61/100 at
  `cb13dba`; applicable fixes landed via `e69c158`/supertool work —
  re-verify, do not assume), SUPERTOOL-STATUS (G00–G30 ledger),
  RELEASE (pre-release checklist), DEPLOYMENT (loopback-only),
  threat_model.md (§1–§10 incl. residuals), ISOLATION.md, PERF.md,
  QUICKSTART/CLI/architecture (inventory-checked; deep read with
  G08/G14), openapi.json (53 paths), SKILLS-AND-REVIEWS.md.
- Supported matrix: single-user local tool; macOS arm64 dev +
  Linux CI (ubuntu-24.04 py3.9, ubuntu-latest py3.11/3.12, Node 22,
  Playwright Chromium). Unsupported (explicit): public/multi-tenant
  execution, unsandboxed untrusted repos, external benchmark
  adapters, live-model eval (no creds), human adjudication (no
  reviewers). Local trust model: loopback operator; same-user reads
  accepted; secrets never in traces/logs/receipts/exports.
- Standing owner-change preservation: `ee72776` cherry-pick keeps
  the only post-merge owner commit; no other owner diffs found
  (`git status` clean on both prior branches).

## Ledger

| Goal | Status | Evidence / next step |
|------|--------|----------------------|
| M4-G00 reconciliation + inventory | VERIFIED | This file + M4-SKILLS-AND-REVIEWS.md @ branch HEAD; remote SHA verified after push (see footer). |
| M4-G01 code + threat-model review | VERIFIED | Matrix + M4-SECURITY-FINDINGS.md @ HEAD: 2 high (latent, wiring blocked) / 13 med / 15 low / 2 doc; 6 probes reproduced; 3 code + 2 doc fixes with tests; 74 passed + ruff-pin clean. |
| M4-G02 browser network policy | VERIFIED | Filtering proxy + shield-verify + context audit; 21-test battery green; review F1–F14 dispositioned (10 fixed+tested, 4 documented); 145 related green; ruff-pin clean. |
| M4-G03 process isolation/termination | VERIFIED | Slot reclaim (exactly-once) + CAS transitions + fenced writes + artifact/CSV caps + rlimits + concurrent drain; 16-test battery green; review H1–H2/M1–M8/L1–L8 dispositioned (H1/H2/M2–M8 fixed+tested, M1/L1–L8 documented); userns CI scope verified from remote log (run 47565091874: "userns OK", 1429 passed 0 skipped); 194 related green; ruff-pin clean. |
| M4-G04 DOM target integrity | VERIFIED | Single-use + type-tagged value binding + 11-field purpose binding + TTL ceiling + H2 routing + tripwire; 20-test battery green; review findings 1–9 all fixed+tested (canonicalization, form identity/method, name, registry fail-closed, anchor attrs, SVG, TTL, tripwire); 166 related green; ruff-pin clean. |
| M4-G05 tool/MCP/workflow security | VERIFIED | Dash-slot refusal + MCP drift gate + wall-time/None budgets + bounded fs + file roots + db bound + schema validation + atomic retry budget + proxy pin + planner quoting + studio caps; M2 narrowed; L4 partial (documented); 32-test battery + trace battery + malicious fixtures green; review FIX→all fixed+tested (3 crash sites, FIFO, registry, semantics); 156 related green; ruff clean; `9f32ae2` remote-verified. |
| M4-G06 evidence integrity/privacy | VERIFIED | Secret refusal+redaction + contained DELETE + sidecar sweep + key cap/atomic writes; 16-test battery + mutation battery green; review SHIP (F4/F5/F6 addressed); 201 related green; ruff clean; `805d720` remote-verified. |
| M4-G07 Veritas semantic validation | VERIFIED | 16-contract matrix + cross-adapter binding + 7-scenario demo (per-check pins) via CLI+SDK; 93-test battery green; review FIX→all fixed+tested; 166 related green; ruff clean; `b1e390c` remote-verified. |
| M4-G08 installed product + UX | VERIFIED | B8 closed + spec regen; 16-test battery (parity, CLI sweep, SDK+example live, backup/migration, UI smoke) green; review SHIP (LOWs addressed); 30+11 related green; ruff clean; `c65a5b2` remote-verified. |
| M4-G09 reproduce browser research | VERIFIED | Independent recompute 22/22 + outcome tables/McNemar match; fresh 13-condition verifier run labels match; fresh pilot reproduces frozen arms; relocated-bundle replay verified; tamper unavailable; erratum E1 recorded, frozen untouched; review SHIP (advisory addressed); ruff clean; `f3b9340` remote-verified. |
| M4-G10 prereg + keyless benchmark | VERIFIED | Prereg `d986911` precedes all measurement; 3-arm benchmark (42 dev + 72 confirmatory); H1-H7 all pass; D1 mechanical abort handled by the book (fix proven 42/42 identical, aborted run preserved); recompute 26/26; review SHIP (4 findings addressed); feasibility memo documents no-integration; 212 related green; ruff clean; `1871e00` remote-verified. |
| M4-G11 live-model eval | BLOCKED | Prep complete: verified rate card + estimator + ceiling gate + approval runner + PREREG + template; 25 gate tests green; review SHIP. Zero trials (no approval/creds/budget); owner action in M4-G11-BLOCKED.md; `923d982` remote-verified. |
| M4-G12 human adjudication | PARTIAL | Tooling verified: resolution recorder + resolve CLI + 11 synthetic tests; packet rechecked byte-stable 0/184, key hash-preserved; reviewer guide + replication doc; review SHIP (2 nits fixed). No reviewers assigned — owner action pending; `9dac515` remote-verified. |
| M4-G13 supply chain + CI | VERIFIED | Fixed the only CI failure (venv-local browser install); run 48985378184 all 10 jobs green on `68015b5` (1718×3 passed, 0 fail/skip; userns OK; ruff/audit/SBOM/gitleaks/smoke green); pins 4/4 re-verified; waiver scoped; 3.9 kept with EOL triggers; 5-scenario stress raw numbers; review SHIP (2 nits fixed); `68015b5` remote-verified. |
| M4-G14 docs + preview packaging | VERIFIED | README rewritten (all commands executed); CHANGELOG + SECURITY + RELEASE current; preview built with checksums (wheel d479d897, SBOM 39 pkgs); clean-venv install verified; frozen manifest extended additive-only, script green; review FIX→4 fixed+verified; ruff clean; `cc972b1` remote-verified. |
| M4-G15 adversarial review + delivery | VERIFIED | Separate review SHIP-WITH-NOTES (probes executed); 6 findings fixed+tested; 197 affected green; FINAL-REPORT + draft PR #3; CI 10/10 green on `26194dd`; `26194dd` remote-verified. |

Counts: 14 VERIFIED / 0 IN_PROGRESS / 1 PARTIAL / 1 BLOCKED /
0 NOT_STARTED.

## Footer (updated per goal)

- G00 commit: `c84eb145cfc75701939a7f992d25654d001a31a8` — branch
  `eng/chimera-release-assurance`.
- Remote SHA check: `git ls-remote` returns `c84eb14…` — matches
  local HEAD (2026-12-12).
- G00 final HEAD: `2641a2d` (remote verified equal).
- G01 HEAD: `5490c82` (remote verified equal).
- G02 HEAD: `588272c` (remote verified equal).
- G03 HEAD: `f5efc8b` (remote verified equal).
- G04 HEAD: `823df26` (remote verified equal).
- G05 HEAD: `9f32ae2` (remote verified equal).
- G06 HEAD: `805d720` (remote verified equal).
- G07 HEAD: `b1e390c` (remote verified equal).
- G08 HEAD: `c65a5b2` (remote verified equal).
- G09 HEAD: `f3b9340` (remote verified equal).
- G10 HEAD: `1871e00` (remote verified equal).
- G11 HEAD: `923d982` (remote verified equal; BLOCKED, keyless prep only).
- G12 HEAD: `9dac515` (remote verified equal; PARTIAL, 0/184, tooling verified).
- G13 HEAD: `68015b5` (remote verified equal; CI 10/10 green on this SHA).
- G14 HEAD: `cc972b1` (remote verified equal).
- G15 HEAD: `26194dd` (remote verified equal; CI 10/10 green on this SHA).
- Known residual risks carried into G01: origin-policy
  redirect-hop gap; ms check-and-act race; non-browser slot leak;
  same-user reads/session-escape/Linux-write/no-sandbox labels;
  loopback operator trust; screenshots beyond failure-only;
  prompt-injection suite open; main matched-budget revision absent.
  All are hypotheses until M4 re-verifies them.
