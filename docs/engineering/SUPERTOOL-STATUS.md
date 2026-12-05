# Supertool goal ledger (G00–G30)

Branch: `eng/chimera-supertool`. Base: `origin/main` @ `f223ee6`
(merge of PR #1) + merged review branch @ `06f2391` = `e69c158`.
Status values: NOT_STARTED / IN_PROGRESS / VERIFIED / PARTIAL /
BLOCKED. VERIFIED = acceptance checks actually run on the delivered
revision. No invented percentages.

## Phase 0 — Baseline

| Goal | Status | Notes / evidence |
|------|--------|------------------|
| G00 reconciliation + ledger | VERIFIED | Refs verified vs mission anchors; clean merge e69c158; baseline 955 pytest + 93 node green locally (3.9.6/3.12, Chromium 148); frozen manifest 2369 files verified unchanged; this ledger. |

## Phase 1 — Security + verification foundation

| Goal | Status | Notes |
|------|--------|-------|
| G01 browser network auth | VERIFIED | `benchmarks/netguard.py`: per-task policy (file roots / exact origins / methods), context route aborting pre-flight, WS/Worker/WebTransport/RTCPeerConnection constructors removed, SW presence monitored, departures fail fast. Gate tests: negative control leaks 4/4 unguarded; guarded episode 0 forbidden bytes with denials recorded; redirect chains can't start under file policy; legit loads pass. Residual (documented): origin-policy redirect-hop smuggling unseen by routing in this stack; no current episodes use origin policies. |
| G02 resource bounds/recovery | VERIFIED | Bounded admission (exact submit lock, 503 mapping), 32 handler slots + HTTP/1.0, watchdog ladder (token -> SIGTERM/SIGKILL browser tree -> bounded wait) with (command, start-time) + lineage identity (name gate dropped after CI proved the driver is "node" on macOS but "MainThread" on Linux), interruptible queued-cancel, CAS fencing everywhere, artifact accounting + 25MB cap, restart reaping. Gate demo: real wedged Chromium killed, slot auto-recovers, next job runs (tests/test_g02_bounds.py, 14 tests, verified macOS + Linux). Residuals: non-browser wedges leak slot until restart; per-run memory caps + retention janitor deferred to G19. |
| G03 stable DOM identity | VERIFIED | guard/targets.py: capabilities bound to context, frame, document, node (handle + witness token), action, expiry; all effecting acts (agent 21 sites, baseline_a 25, baseline_b dispatch, studio _act) go through authorize/perform with recording preserved; replay-purity placement kept (neutral guard/ package). 28 tests incl. real-Chromium adversarial fixtures (replacement/navigation/frame-swap/detachment/stale/hidden/morph refuse with zero effect on the wrong node). Residual: ms check-and-act race (no atomic primitive in Playwright); verification READS still re-resolve (G04/G05 territory). |
| G04 correct contracts | VERIFIED | Coverage matrix (`docs/engineering/CONTRACT-MATRIX.md`) over all 16 + legacy P1–P3; strict expected validation (bool≠int, enums, required keys → ContractError); crash-free evidence handling; size/depth bounds; stale-snapshot + wrong-run → unavailable; verifier-error column (execution vs verifier failure); studio independent predicates over structured observations (flag never trusted; legacy abstains); loaders + stage_states deduped; 14-test adversarial battery + preserved-fix pins. Full suite: 1026 passed. |
| G05 disk-based replay | VERIFIED | `benchmarks/bundles.py`: immutable versioned bundles (snapshot/stages/expected + digests, run/origin/time/producer, relative IDs) built at _finish (bundle_path column); fresh-process `verify_bundle` + `python -m benchmarks.bundles verify` CLI recompute full verdicts with zero live deps; traversal/symlink/dup/version/size/digest/run-mismatch all abstain. Gate demo: contracts-accuracy-v5 (14 conditions, bundles moved + verified in fresh subprocesses, 14/14 agree). Frozen manifest extended 2369→2430 (old bytes intact, script green). Full suite: 1061 passed. |
| G06 foundation gate | VERIFIED | Full matrix green (CI 47514531731, all jobs incl. py3.9/3.11/3.12, js, lint, gitleaks, pip-audit, packaging); local 1075 passed. Independent subagent review: APPROVE-WITH-FINDINGS (4 major + 9 minor, no blockers) — all verified by execution; 12 fixed + tested (LLM redirect guard, JSON-bomb caps, steps loader caps, reap pagination, RecordingLocator.all, studio validation, bundle accounting, admission fallback, SW fail-closed, fill typing), m4 disproven + pinned, m8 documented. Per-check abstention implemented for all 15 judges (report's remaining critique closed); fallout triaged (flipkart capture-on-failure fixed, T6 diagnostic preserved, 6 tests updated to corrected contracts). Threat model §8 addendum (verified vs residual per T/R). No new errata (report spot-checks hold; 61/62 stands). SHAs: G01 5666623, G02 ca59756+3f73f43, G03 f526a63, G04 a7023b2+f838c3f, G05 5a7996f. Blocks lifted for Phase 2; R-2/R-5/R-7/R-12 still gate deployment. |

## Phase 2 — Trusted core

| Goal | Status | Notes |
|------|--------|-------|
| G07 contract SDK | VERIFIED | `veritas/` package: declarative predicate vocabulary (eq/count/member/range/transition/hash/provenance + all/any, tri-state, no eval), typed input + input refs, observation binding (task/run/target/time/producer, observed-vs-inferred), deterministic adapters (browser/http pure, fs, git read-only, SQLite SELECT-only read-only), plugin trust tiers (reviewed location + manifests + isolation refusal), CLI with stable exit codes (0/1/2/3). Gate: fs + git + sqlite end-to-end success/failure/abstain, malformed specs rejected, pure keyless path. 17 tests. |
| G08 auth gateway | VERIFIED | `guard/authz.py`: policy engine (ordered rules, default-deny, scope patterns), approval requests (TTL, single-approve), opaque bearer capabilities (single-use default, monotonic expiry, exact action/scope/param binding, revocation, spam cap, never logged/persisted). Enforced (not logged) on profile runs (task+profile+params bound) and external studio runs (variables-hash + version pinned via `studio.approval_params`); cancel policy point; HTTP endpoints (request/approve/pending/revoke, 403 mappings). Gate: denial/scope-mismatch/substitution/expiry/revocation/replay/bypass + legit flows at unit, executor, and HTTP layers (17 tests). Threat model: two-step operator intent vs confused deputy; not operator authentication. Full suite: 1109 passed. |
| G09 receipts | VERIFIED | `benchmarks/receipts.py`: canonical versioned receipts (task/run, claim, state, contract, checks, evidence root/digests, policy decisions, signer, revision, timestamps); HMAC-SHA256 stdlib signing (operator CLI-side; keys never in worker/repo; ed25519 documented upgrade); signed-valid/invalid/unsigned/unverifiable/malformed reporting; redacted export with withheld list; CLI show/sign/redact/verify; per-run receipt file + API + UI row; policy decisions receipted via spec log. Gate: 8 tests incl. fresh-verifier, mutation/wrong-key/wrong-task/version, moved-file. Full suite: 1117 passed. |
| G10 chronicle | VERIFIED | `events` table + `record_event`/`list_events` with auto-parent causal chain; executor `_emit` at submit/worker/cancel/monitor/finish; `workbench/chronicle.py` (graph, timeline, failure walk, compare, offline export+replay); `workbench/retention.py` + CLI (dry-run default, root-contained, old-terminal-only); server endpoints events/timeline/graph/compare/export + embedded failure; run-view failure/chronicle/graph/replay/compare panels with pure tested renderers. Gate: 17 python tests (emission chain, secret-free summaries, graph/timeline agreement, failure walk, compare, export roundtrip, retention) + 3 endpoint tests + 13 node renderer tests. Full suite: 1137 passed; ruff clean. |
| G11 SDK/CLI/API | VERIFIED | Wheel ships all six packages + manifests + veritas example + workbench UI; `chimera` console script (doctor/serve/run/verify/replay/receipt/policy/inspect/benchmark/openapi) with stable 0/1/2/3 exits; stdlib-only typed SDK (`chimera/sdk.py`, loopback-guarded); OpenAPI 3.0 single-source (`workbench/openapi.py`, 30 paths) served live + committed `docs/openapi.json` pinned by test; installed UI serves with honest /research fallback; `docs/CLI.md` (every command executed); `THIRD-PARTY-NOTICES.md` (licenses read from METADATA); `examples/external_agent_claim.py` (no Chimera imports). Gate: clean-venv wheel test installs, serves, runs a real-Chromium task, verifies, inspects. Full suite: 1153 passed; ruff clean; node 18/18. |
| G12 coding-agent verification | VERIFIED | `veritas/codecheck.py`: exact-SHA claims judged from independent observations (commit exists/pinned, per-path changes, test presence, isolated test execution, optional CI binding + owner approvals); disposable detached worktrees; reviewed no-shell command allowlist; scrubbed env (no creds/home/proxy) + probed OS network sandbox (sandbox-exec verified); preflight refuses to misjudge a broken harness; per-condition receipt checks with evidence pointers; `chimera codecheck` + `--demo` (4 scenarios, rerunnable). Remote GitHub integration marked blocked (no creds). Gate: 18 tests (true/false/stale/review/injection/scrub/CLI), 18/18 under harness interpreter. Full suite: 1158 passed + 13 harness-skips locally; ruff clean. |
| G13 vertical slice | VERIFIED | `workbench/codeclaim.py` bridge: Guard (`codecheck.run`) -> execution lifecycle -> Veritas codecheck -> Chronicle -> Proof receipt -> run view, via POST /codeclaims (+ SDK + `chimera codecheck --server`); 3 variants (success/false-claim/missing-evidence abstains via timeout); owner-file review attestation; 4-lane 503 guard; `docs/QUICKSTART.md` (every command executed in a scratch venv); wheel smoke runs `codecheck --demo` installed. Independent review BLOCK -> all findings fixed: pytest option injection (`--` + dash refusal), preflight cwd, approvals provenance, negative-control sandbox probes + `--require-sandbox`, mkdtemp worktrees, db URI quoting, fs_scan caps/symlink refusal, SDK tri-state, catch-all error rows, plugin autoload off (residuals in threat model §9). Full suite: 1166 passed + 27 harness-skips; 33/33 under harness interpreter; ruff clean; node 18/18. |

## Phase 3 — Orchestration + automation

| Goal | Status | Notes |
|------|--------|-------|
| G14 Nexus orchestration | VERIFIED | `nexus/` package: typed `ProviderAdapter` (Meta via shared llm client, loopback-only Ollama on docs-verified OpenAI-compat endpoint, explicit openai-compat, labeled fakes; Anthropic/Google considered, not built); `SelectionPolicy` (pinned + fallback chain + change log, frozen measured runs); `Budget`/`UsageLedger` (steps/time/tokens/cost); `TaskRunner` (strict action validation, terminal vocabulary refused, verifier-only terminal states, cancellation); `ParallelRunner` (bounded workers, per-agent scopes, deterministic conflict merge). Gate: 17 tests (fake/stub contracts, no-key deterministic workflow ×2 identical, timeout/malformed/unavailable/budget/cancel safety, verdict-override refusal, fallback attribution, parallel bound/conflicts). No live calls, no invented model ids. Full suite: 1183 passed + 27 skips; ruff clean. |
| G15 scoped tools | VERIFIED | `tools/` package: typed `Tool` interface (`invoke` validates params, binds exact calls to Guard `tool.*` capabilities, enforces per-tool timeouts); browser (navigate/fill/click/read/snapshot with approved-origin + independent re-reads), http (GET-only allowlist, same-origin redirects, 1MB cap), fs (disposable root, containment, re-read), db (read-only parameterized SELECT), shell (argv allowlist over shared `tools/sandbox.py`, moved from codecheck with identical behavior); default-allow demo policy, denial + approval-loop + substitution refusal tested. Gate: 16 tests (positive + denied per adapter vs controlled targets incl. real Chromium, guard e2e, no cred leakage). Full suite: 1199 passed + 27 skips; ruff clean. |
| G16 MCP | VERIFIED | `mcp/` stdlib-only stdio implementation of MCP 2025-06-18 (spec-verified; official `mcp` 2.3.0 SDK inspected, not vendored — anyio/httpx tree unfit for sync core): strict JSON-RPC layer; narrow server (verify_receipt/policy_check/get_verdict, zero mutations); mediated client (strict argv shapes, version negotiation, pinned manifests, per-arg validation, timeouts + process-group kill, text-only content); gateway (explicit registration, sha256 identity pins, per-tool allowlists, drift refusal, exposure as Guard-mediated operator tools, default-deny). Gate: 16 tests incl. fixture-server escalation/malformed/timeout/orphan checks and receipt-backed verification through our own server. Full suite: 1215 passed + 27 skips; ruff clean. |
| G17 Studio DAG | PARTIAL | Validated linear Studio exists; no DAG/conditionals/versioning/dry-run. |
| G18 observability | PARTIAL | Run states + cancel exist; no dashboards, telemetry, or stop-vs-terminated distinction. |
| G19 sandbox | NOT_STARTED | Browser contexts only (documented non-sandbox). |
| G20 recovery | NOT_STARTED | Retry policies only; no recovery framework. |

## Phase 4 — Research expansion

| Goal | Status | Notes |
|------|--------|-------|
| G21 fresh reruns | NOT_STARTED | Review sandbox blocked; this sandbox runs Chromium — actionable. |
| G22 Arena pilot | NOT_STARTED | No BrowserGym/WebArena; contracts legs are not Arena-shaped. |
| G23 live models | BLOCKED | No API credentials or budget. |
| G24 claim ledger | NOT_STARTED | Recompute tests exist; no ledger/explorer. |
| G25 human audit | BLOCKED | Verified 0/184, blinded; no reviewers. |

## Phase 5 — Product + delivery

| Goal | Status | Notes |
|------|--------|-------|
| G26 Command Center UX | PARTIAL | Workbench exists; gate e2e tests missing. |
| G27 persistence/privacy | PARTIAL | Local-first + migrations exist; no backup drill or retention policy. |
| G28 supply chain | PARTIAL | CI strong; actions unpinned, no SBOM. |
| G29 perf/reliability | NOT_STARTED | No profiling; some stress tests exist. |
| G30 release review | NOT_STARTED | Needs G-gates + independent review. |

## Standing blockers (need owner action)

- Live-model credentials + explicit spend ceiling (G23).
- Authorized human reviewers for the 184 audit (G25).
- Merge/release/deploy authorization (standing rule).
