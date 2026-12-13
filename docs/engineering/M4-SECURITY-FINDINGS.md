# M4 security findings (interim, G01)

Audited revision: `2641a2d` (branch `eng/chimera-release-assurance`).
Method: two bounded read-only machine reviews (separate subagent
contexts, reports on file) + primary-agent inline review with
independent repro probes (`/tmp/m4g01_probes.py`, fixture-only).
Severity is impact in the documented single-user loopback threat
model. All prior-machine residuals were re-checked against code;
every one still holds as documented (see Prior residuals).

## Review coverage matrix (exposed execution surfaces)

| Surface | Reviewer | Result |
|---|---|---|
| Guard authz/targets, tools, MCP, recovery, sandbox, codecheck, Nexus | subagent m4g01-authz-exec-review | 15 findings (H1–H2, M1–M6, L1–L7) |
| HTTP API (53 paths), store/executor/studio, retention, seals, bundles, receipts, SDK/CLI, OpenAPI parity | subagent m4g01-server-edge-review | 10 findings (B1–B10) |
| Netguard + all 23 browser-context sites, agent drivers, studio navigate, MCP pin/spawn, sandbox core, SDK guard, secrets/`shell=True` scan | primary inline | 8 findings (F-NET-1–3, F-TGT-1–3, doc×2) |
| Veritas contract semantics, lab/arena/adapters, UI JS, CI/SBOM | deferred | G06/G07/G08/G09/G13 own these |

Wiring fact (verified by grep): `tools/*`, `nexus/`, `mcp/`,
`sandbox/workers` have NO production callers (tests only);
`AuthorizationGateway` is live (executor + CLI); `run_isolated`
is live via `veritas/codecheck.py`; MCP server/gateway have no CLI
exposure. `build/` is untracked local artifacts, not shipped.

## Release-surface blocking statement

No live high/critical findings. Of the two latent highs, H2 is
FIXED (G04, proven by battery); H1 FIXED in G05 (dash-slot
refusal proven by battery: `test_h1_g01_repro_dash_slot_refused`).
The H1 wiring block is lifted: Nexus/tool/MCP wiring may proceed
through the Guard-mediated paths proven in G05.
(recorded dependency).
Mediums on live paths are assigned to G02–G06 below; none blocks
the loopback preview by itself, but each must close or carry an
explicit residual before G15.

## Findings

| ID | Sev | Live? | Title | Location | Repro | Disposition |
|---|---|---|---|---|---|---|
| H1 | HIGH | latent | Shell slot option injection; `--` promise false | tools/shell.py:18 | P1: `--version` → exit 0 `Python 3.9.6` | FIXED G05: leading-dash slots refused; `--` contract corrected to registry-owned (blind insertion would corrupt unknown target grammars — deliberate deviation from "insert `--`", documented in module docstring) + 3 tests |
| H2 | HIGH | latent | Browser tools bypass G03 capabilities | tools/browser.py | source + G03 battery contrast | FIXED G04: fill/click via `targets.act`; ambiguity test proves Guard path |
| F-NET-3 | MED | live | 14 external agent drivers + studio/tools browse unmediated | chimera/agent.py, studio.py, tools/browser.py | 23 `new_context` sites; netguard only in baseline_b + arena | PARTIAL G02: owned origin closed via proxy; factory+origin REFUSED (F1); agent.py drivers residual documented (operator research only); tools/browser M5 FIXED G05 (file:// under ctx.file_roots only) |
| F-NET-1 | MED | live | baseline_b ignores `install()` result | benchmarks/baseline_b.py | source (arena checked; baseline_b didn't) | FIXED G02: refuse ungoverned + `test_run_model_refuses_unroutable_context` |
| F-NET-2 | MED | live | `install()` True when init-script fails | benchmarks/netguard.py | source (WS/Worker shield silently droppable) | FIXED G02: `verify_shield` + abandon; unit + browser tests |
| F-TGT-1 | MED | live | Target capabilities multi-use in TTL | guard/targets.py | P3: double `perform` → 2 clicks | FIXED G04: witness single-use registry + `test_double_perform_refused_and_acted_once` |
| F-TGT-2 | MED | live | Fill/select/press values unbound | guard/targets.py | P4: no value field on capability | FIXED G04: sha256 value binding (plaintext never stored) + substitution tests |
| B1 | MED | live | Schedule secrets persist verbatim + API-readable | workbench/schedules.py:151 | P5: `SUPER-SECRET-99` in row + GET | FIXED G06: creation refuses secret-carrying variables (secret workflows run manually, per-run); list/get/stop redact secret-declared values (covers pre-fix rows; corrupt rows redact-all) + 3 tests |
| B2 | MED | live | DELETE orphans artifact files | workbench/store.py:524 | P6: row gone, file remains | FIXED G06: DELETE removes contained row files + sidecars first (shared `delete_run_artifacts` under the executor artifact root), then rows; response reports `files_deleted`; hostile/out-of-root paths untouched + 2 tests |
| M1 | MED | latent | MCP 2nd `connect()` re-freezes, skips drift gate | mcp/gateway.py:76 | register→connect→mutate→connect accepted | FIXED G05: every connect diffs vs frozen, refuses drift (added/removed/altered), old client stays live + malicious drift-fixture test |
| M2 | MED | latent | ParallelRunner conflicts record-only; both effects run | nexus/orchestrator.py:328 | two fakes → racy state + record | NARROWED G05 (disposition allowed fix-or-narrow): contract now states effects apply immediately to shared state, conflicts are post-hoc audit (winner advisory), verifier judges as-executed; disjoint CredentialScopes documented as the isolation mechanism + contract test |
| M3 | MED | latent | Budgets ignore execute/verify time; None usage free | nexus/orchestrator.py:274, policy.py:57 | sleep past `max_time_s`, no error | FIXED G05: execute/verify wall time counted via `add_elapsed` + enforced after each section (trail appended first); None-usage policy (`unknown_usage` capped by `max_unknown_usage_calls`, default 0, failed calls exempt); per-proposal timeout clamped to remaining budget + 3 tests |
| M4 | MED | latent | `fs_read` reads whole file before 4 MB cap | tools/fs.py:49 | 100 MB sparse → full read then refuse | FIXED G05: O_NOFOLLOW open (TOCTOU backstop) + fstat regular-file check + capped read (never requests past cap+1, proven by fdopen spy) + 3 tests |
| M5 | MED | latent | `file://` any-path navigate + read-back exfil | tools/browser.py:28 | `file:///etc/…` → contents in observation | FIXED G05: `file://` admitted only under explicit `ctx.file_roots` (resolved containment; remote hosts, prefix tricks, symlink escapes refused; empty roots deny all) + 3 tests |
| M6 | MED | latent | Container image floats on mutable tag | sandbox/workers.py:24 | `python:3.12-slim`, no digest | G13: digest pin |
| F-TGT-3/L5 | LOW | live | Same-node attribute mutation unchecked | guard/targets.py | source (href/formaction pass) | FIXED G04: href/form-action purpose snapshots + mutation tests |
| L1 | LOW | live | Non-mapping scope → AttributeError | guard/authz.py:291 | P2: `'list' object has no attribute 'get'` | FIXED G01 + `test_authorize_malformed_scope_fails_closed` |
| L4 | LOW | live | Recovery dup path skips authz (metadata); budget race | recovery/plans.py:149,206 | source (no unapproved execution) | PARTIAL G05: atomic budget FIXED (`claim_retry_slot` under store lock + contention test); dup-path re-authz DECLINED with rationale (dup never executes; replays already-authorized attempt metadata to the same loopback operator; same metadata on approval-free GET recoveries; re-approval would defeat idempotent retries pinned by `test_retry_duplicate_returns_first_attempt`); G05-found THREE `_finish_refused` missing-key TypeErrors (no-params + corrupt-JSON + non-dict) FIXED + regression test incl. key-release proof |
| L6 | LOW | live | Proxy env honored in-process, scrubbed for children | tools/http.py:50, chimera/llm.py:348 | ProxyHandler active iff configured | FIXED G05: proxy env bypassed by default in both transports (pinned direct, matching scrubbed children); explicit `CHIMERA_TRUST_PROXY_ENV=1` opt-in; documented in both docstrings + 3 tests |
| B3 | LOW | live | Retention misses sidecars; orphans attempts | workbench/retention.py:31 | capture PNGs survive sweep | FIXED G06: sweep collects sidecars (`{id}.png`, `{id}_sNN`/`{id}_failNN`, `{id}.teardown.json` via validated-id listdir, files only); dir-valued row paths skipped (review F4: pre-existing rmtree reach closed); `delete_execution` also drops recovery attempts+keys; live runs, foreign files, subdirs untouched; sweep removes exactly the collected list (no re-collection races) + 3 tests |
| B4 | LOW | live | Late writes bypass CAS on child tables | workbench/executor.py | slow fake → post-settle checks | FIXED G03: `*_if_open` + `touch_progress_if_open` + abandoned fence |
| B5 | LOW | live | Unbounded artifact/CSV reads | workbench/server.py | `read_bytes()` no cap | FIXED G03: FD-pinned 32 MB cap + streamed capped CSV + row-count header |
| B6 | LOW | live | CSV formula injection | workbench/server.py:1356 | `project_name` `=1+1` → raw cell | FIXED G01 + `test_export_csv_neutralizes_formulas` |
| B7 | LOW | live | SDK raw id/query interpolation | chimera/sdk.py:244,295 | `get("a/b?x=1")` wrong route | FIXED G01 + `test_sdk_quotes_ids_and_queries` |
| B8 | LOW | live | OpenAPI drift ×3 (validate/errors, approval bodies, max_runs) | openapi.py vs server.py/schedules.py | spec text vs handler | FIXED G08 (spec-side, handlers already correct): StudioErrors items are {step,code,message} objects; approve drops the never-sent 403 + max_uses minimum 1; ScheduleCreate gains max_runs 1..100 + driver enum; DeleteResult gains files_deleted (G06 contract); docs/openapi.json regenerated via CLI + 4 parity tests |
| B9 | LOW | live | MAX_TEXT unenforced; labels unbounded | workbench/studio.py:85 | 900 KB label validates | FIXED G05: step labels capped at MAX_LABEL (120), value/text fields at MAX_TEXT (2000); boundary values pass + 2 tests |
| B10 | LOW | live | `load_key` uncapped; sign output non-atomic | benchmarks/receipts.py:323 | `--key @/huge/file` | FIXED G06: key files capped at 8 KB (binary read + UTF-8 decode); sign AND redact outputs atomic (tmp + os.replace); no `.tmp` residue + 2 tests |
| L2 | LOW | latent | `db_query` ignores budget | tools/db.py:23 | source | FIXED G05: sqlite progress-handler statement bound from the call budget (cartesian runaway aborts with typed refusal) + 2 tests |
| L3 | LOW | latent | MCP non-dict schema → raw AttributeError | mcp/client.py:88,243 | `properties:{x:42}` crash (fail-closed) | FIXED G05: `_check_schema` requires dict property values (typed MCPClientError at connect; closes both crash sites: client `call` + gateway `_expose`) + unit and malicious-fixture tests |
| L7 | LOW | latent | No quoting helper for planner-bound text | nexus/orchestrator.py:152 | source (T-1 PARTIAL stands) | FIXED G05: `quote_planner_text` helper (fenced + escaped + capped) used by `build_context`; goal newlines can no longer forge framing lines + test |
| DOC-1 | — | — | Netguard docstring contradicts coverage notes | benchmarks/netguard.py:8 | text | FIXED G01 (doc) |
| DOC-2 | — | — | Scope-subset semantics undocumented | guard/authz.py:76 | design note | FIXED G01 (doc) |
| F-G15-1 | LOW | live | `episode_origin_policy` raises on bad port vs documented None | benchmarks/netguard.py:90 | `episode_origin_policy("http://h:badport/")` → ValueError | FIXED G15: port access guarded, returns None (refuse-to-run) + test |
| F-G15-2 | LOW | live | Sandbox teardown overrun via setsid-escaped pipe holder | tools/sandbox.py:399 | timeout=10 → elapsed 25.09 (review probe) | FIXED G15: 5s total cleanup budget + close-only-finished (close-under-read hung the caller, +8s); bounded at wall+5s + test |
| F-G15-3 | LOW | live | Denial alerts lack endpoint context; throttle collapses | workbench/server.py:427 | `"denied: capability rejected"`, ref=None | FIXED G15: alert carries `[path]`; finer throttle buckets + test |
| F-G15-4 | MED | live | Self-consistent manifest rewrite forges a verifying bundle | benchmarks/bundles.py:138 | rewrite snapshot + digests → verified True (review demo) | FIXED G15: trust-boundary disclaimer + `verify_bundle_against_receipt` (`bundles bind` CLI) cross-checking the signed receipt's pinned manifest_root + digests + 3 tests; threat_model T-12 corrected |
| F-G15-5 | LOW | — | T-12 "no key-signed provenance" stale since G09 | docs/threat_model.md:511 | text | FIXED G15 (doc): receipts HMAC-signed; tamper scope corrected |
| F-G15-6 | LOW | — | Pooled McNemar p over-leanable (pseudo-replicated) | experiments/verifier-benchmark-v1/REPORT.md | p=1.19e-07 vs collapsed p=0.125 | FIXED G15 (doc): additive REVIEW-NOTE-G15.md states p=0.125; REPORT bytes untouched |

Counts: 2 high (latent) / 14 medium (9 live, 5 latent) /
20 low (14 live, 4 latent, 2 doc) / 2 doc. Fixed in G01: 3 code + 2 doc.
Fixed in G02: 2 med (F-NET-1/2) + redirect-hop closure on owned
origin contexts; F-NET-3 partial (residuals documented).
Fixed in G03: B4/B5 + slot-reclaim + H1 (CAS transitions) +
H2 (unrolled preexec + contention proof) + M2 (deferred emits) +
M3 (CSV header + disconnect handling) + M4 (ghost registries) +
M5 (FD-pinned reads) + M6 (override validation) + M7 (binary
escapes) + M8 (setsid-pipe unblock); M1/L1–L8 documented
(per-file pin test; pre-settle evidence kept by design; CPU
backstop; char units; point-in-time cap; mirror transient).
New residual: aggregate scratch unbounded (documented).
Fixed in G04: H2 (HIGH, latent) + F-TGT-1/2 (MED) + F-TGT-3/L5
(LOW) + review findings 1–9 (type-tagged digests, formTok,
method/enctype/target, name/value, registry fail-closed + TTL
ceiling, anchor exfil attrs, SVG baseVal, tripwire). New
residuals: handler-swap/shadow retargeting invisible
(inherent, documented).
Fixed in G05: H1 (HIGH, latent) + M1/M3/M4/M5 (MED) + L2/L3/L6/
L7/B9 (LOW) + Guard-path trace battery (every tool + MCP call
leaves a Guard decision) + malicious MCP fixtures (drift,
bad-props). M2 NARROWED to the honest post-hoc contract per its
fix-or-narrow disposition. L4 PARTIAL: atomic budget fixed;
dup-path re-authz declined with rationale (no unapproved
execution; idempotent-retry contract pinned). G05-found bugs
fixed: THREE `_finish_refused` missing-key TypeErrors + FIFO
hang (O_NONBLOCK) + registry pollution cleanup + step-key cap.
Fixed in G06: B1/B2 (MED) + B3/B10 (LOW) + receipt/bundle/seal
mutation battery (flipped signature, redacted re-sign, unknown
kid, truncated snapshot, seal replacement + pointer swap) + HMAC
trust statement verified executable. Review F1–F6: F4 (row-dir
rmtree) fixed; F5 gaps tested; F6 accounting fixed; F1 (empty
secrets, redacted on read) + F2 (undeclared keys inert) + F3
(prefix collision, uuid4 ids) accepted as documented residuals.
Fixed in G08: B8 (LOW) OpenAPI drift + CLI sweep (all 14 wired,
studio/lab/replay/recover/inspect functional) + SDK snippet +
external example live + backup/migration + UI 6-route smoke.
A11y walkthroughs (keyboard/screen-reader/contrast) remain
manual follow-ups, not automated gates.
Reproduced in G09: verifier/matched-budget/arena reports all
recompute exactly; 0 findings. Erratum E1 (cosmetic double-round
43.5% vs 43.4%) recorded in M4-G09-REPRO.md; frozen files kept
byte-identical per policy.
Benchmarked in G10: preregistered 3-arm keyless benchmark, H1-H7
all pass, 0 security findings. One mechanical fix (D1 capture
totality) proven judgment-neutral by 42/42 dev re-run; aborted
run preserved. Per-task bootstrap CIs noted single-cluster
degenerate per review.
Blocked in G11: live-model eval fully gated (approval + env key
+ ceiling; Contributor tier refused; fail-closed spend tally);
0 findings. Zero trials run; owner action recorded.
Partial in G12: resolution tooling validated append-only with
provenance; 0 findings. Packet intact, key preserved, 0/184 with
no reviewers — owner nomination pending.
Verified in G13: supply chain reviewed (pins, SBOM, waiver,
secrets); only CI failure fixed and proven green remotely;
0 findings. 3.9-EOL risk accepted with triggers, documented.
Verified in G14: docs rewritten with executed commands; 0
findings. Frozen manifest extended additive-only after proving
zero modifications; SECURITY reporting path added.
New residuals:
H1 `--` insertion is registry-owned (no blind insertion);
a process crash mid-recovery wedges that plan's key
('reserved' + 'running' with no heartbeat or reaper; needs
manual DB release); providers that omit usage need an explicit
`max_unknown_usage_calls` raise.

## Verified strong controls (spot-check of prior claims)

- Authz exact param binding + single-use + revocation (re-ran
  in the G01 full-file pass: 74 passed across
  `test_g08_authz`/`test_g11_packaging`/`test_workbench_server`,
  plus the reviewer's 17/17 `test_g08_authz` + 17/17
  `test_g14_nexus`).
- Target handle/witness binding incl. real-Chromium battery
  (G03 non-browser subset 23 passed; browser subset runs in G04).
- Codecheck hostile-shape refusal + `--` (suite green in prior
  CI; re-run in G05/G07).
- Sandbox negative-control probe + scrubbed env + group SIGKILL
  (re-verified by reading + `test_require_sandbox*` in G03).
- Netguard file-policy unit + real-Chromium tests (7 + 6 passed
  locally 2026-12-12).
- Loopback boundary (Host/Origin/Sec-Fetch-Site/JSON-only/1 MB),
  static decode-first containment, CAS settle + watchdog ladder,
  parameterized SQL + locked store, bundle/seal verification
  (reviewer-verified by reading + named suites; re-run per goal).

## Prior residuals re-check (all still hold as documented)

Origin-policy redirect-hop gap; ms check-and-act race; non-browser
slot leak; same-user reads / setsid escape / Linux-write-only /
`none(...)` labels; loopback operator trust (m9); literal-`***`
collision; CAS-only transitions (R-4); unsigned seals (T-12);
prompt-injection suite open (R-5); retention never automatic (R-7
partly closed); no-sandbox refusal only via `--require-sandbox`.

## OWASP coverage reference (ASVS/API Top 10, not certification)

Broken access: authz matrix + B8 reviewed, H2/M1/L4 assigned.
Crypto: HMAC-only receipts (G06 owns the trust statement).
Injection: H1/L3/B6/B7 fixed or assigned; SQL clean; no
`shell=True`; secrets scan clean (only env-var name, ollama label,
public `secret_sauce` demo password). Design: default-deny holds;
M2/M3/L7 assigned. Misconfig: loopback-only pinned; no debug.
Components: pip-audit CI + M6 assigned (G13). AuthN: n/a
(single-user; m9 accepted). Integrity: S1 pins hold; seals
detection-only. Logging: secret-free summaries hold; B1/B2
assigned. SSRF: llm HTTPS-only holds; F-NET-1–3/M5/L6 assigned.

Fixed in G15: F-G15-4 (MED, live manifest-rewrite forgery) +
F-G15-1/2/3 (LOW, live) + F-G15-5/6 (doc). Final commissioned
review verdict SHIP-WITH-NOTES; all 6 fixed with tests, 197
affected-suite tests re-run green. Residual: unsigned bundles
remain writer-unsigned by design (binding is opt-in via the
signed receipt); lingering daemon drainers after escape are
memory-bounded.

## Not covered in G01 (owned downstream)

Veritas semantics (G07), lab/arena/adapters research code (G07–G10),
UI JS + a11y (G08), CI/SBOM/deep supply chain (G13), soak/perf
(G13), live-model/human surfaces (G11/G12 conditional).
