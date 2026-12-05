# Independent verification: Project Chimera at `cb13dba`

**Review date:** 2026-12-05 (Asia/Kolkata)
**Target:** `cb13dbabd54bf4e4630d5234995be55129621041`
**Review branch:** `review/independent-verification`
**Frozen evidence:** no files under `experiments/`, `artifacts/`, or `research/` were changed.

## Executive assessment

The handover is mostly accurate about the code and CI state, and its experimental reports usually state their limits. GitHub confirms that the expected branch head passed its nine-job CI matrix. The independent checkout reproduced the Node suite and the focused verifier/security regressions. It could not reproduce the full Python suite locally because this sandbox denies server socket binds and its Playwright launch path conflicts with the active asyncio loop; the recorded GitHub Python 3.12 job reports 940 passed and 38 subtests passed.

The research does **not** establish general AI reliability. The four contracts-accuracy studies are deterministic, constructed evidence checks with one condition per case and scripted claims. Their archived counts are reproducible, but their H4 replay claim is narrower than its wording: both calls use the same in-memory stages and expected values, and the archived “snapshots” are shells. The verifier-accuracy study includes ten historical Chromium-observed fixture states, but a fresh browser rerun was blocked here. The matched-budget arithmetic reproduces from stored JSON; its p50 values are lower nearest-rank quantiles, not conventional medians, and the main run records do not identify a code revision.

The target also has confirmed verifier false positives and residual security gaps. This review branch fixes the confirmed query/origin/confirmation/contract-decoding false positives and corrects the CI dependency audit scope. Local focused tests pass, and both the code commit and final report commit completed the nine-job CI matrix successfully.

GitHub reports PR #1 already closed and merged at `f223ee6383724056fea6d77fd65643d55e5df29` on 2026-12-04. That merge predates this review. I did not merge it or alter the default branch.

## Verification status by objective

| Objective / material claim | Status | Independent result |
|---|---|---|
| Fresh checkout, branch, history, PR diff, remote head | **PARTIAL** | A separate local clone was created from the existing local Git object database because a fresh `git clone` could not resolve `github.com`. GitHub API metadata independently confirms remote `eng/chimera-mission` is exactly `cb13dba`; local history and PR metadata agree. This is not a fresh remote clone. |
| Handover claims | **PARTIAL** | Read `HANDOVER.md`; individual claims below were checked. Its statement that PR #1 is still a draft/open and unmerged is stale: GitHub reports it merged before this review. |
| 940 pytest tests and 38 subtests | **VERIFIED** | GitHub Python 3.12 job log for the target commit: `940 passed, 38 subtests passed in 245.26s`. The 38 are internal `unittest.subTest` cases, not extra pytest-collected tests. Local collection also found 940. |
| 93 Node tests | **VERIFIED** | Exact CI Node command locally: 93 passed, 0 failed (Node v24.16.0). GitHub CI also passed; its job uses Node 22. |
| Nine successful CI jobs | **VERIFIED** | GitHub push run `47389571701` and PR run `47389590156`, both for the expected target: each reports 9/9 successful jobs (Python 3.9/3.11/3.12, Node, lint, packaging, pip-audit 3.9/3.11, gitleaks). |
| Review-branch CI for fixes | **VERIFIED** | Push run `47404462372` on code commit `6282f697f71baae92ebd45232097865b900bf7bb` completed 9/9 jobs. Python 3.12 reports `955 passed, 38 subtests passed in 248.01s`; pip-audit 3.9 reports no known vulnerabilities with one documented waiver, and 3.11 reports none. |
| Final report-commit CI | **VERIFIED** | Push run `47412058047` completed 9/9 jobs successfully, including all three Python versions, both pip-audit jobs, Node, lint, packaging, and gitleaks. |
| Complete local Python regression suite | **PARTIAL** | After review tests were added, local `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q` collected 955 and ended 837 passed, 35 failed, 83 errors in 60.88s. The failures are in browser/server dependent tests: sandbox `ThreadingHTTPServer.bind()` denial and Playwright sync API use inside an active asyncio loop. The target’s recorded GitHub Linux CI suite passed. The focused changed-module suite passed 142/142. |
| Test suite meaning and independence | **PARTIAL** | There are meaningful unit, integration, fuzz, and browser tests. Some evidence tests only pin committed labels/hashes or recompute stored reports; they do not rerun an experiment. Hostile-input fuzz asserts return-or-`ContractError`, not semantic correctness. |
| Audit of all 16 verification contracts | **PARTIAL** | Source and adversarial probes covered the registry. Contracts-accuracy experiments exercise 9/16 contracts, not all 16. Search, Sauce, missing-evidence, studio, and serialization gaps are detailed below. |
| Four contracts-accuracy experiments | **PARTIAL** | Fresh reruns against unmodified `cb13dba` reproduced **7/7, 5/5, 4/4, 4/4**. After hardening, v1–v3 still match; v4 has six changed conditions because its constructed search records omit URLs, leaving 8/9 unavailable. The original counts are reproducible on that code, but v4 does not supply evidence needed to validate the new query/origin requirement. No real browsing or model reliability follows. H4’s claimed replay independence is also **PARTIAL**. |
| `verifier-accuracy-v1` | **PARTIAL** | Archived run has 13 conditions, 10 browser-leg fixture states and 3 constructed evidence-integrity cases; recomputation yields 6 expected flags, 6 recorded flags, all 13 labels matching, and all seven fixture hashes matching. A fresh browser rerun failed at Chromium startup (`SIGTRAP` / `bootstrap_check_in ... Permission denied (1100)`). No live model was involved. |
| Matched-budget pilot reproduction | **PARTIAL** | Archived frozen-pilot and reproduction JSON have matching outcome/status tuples 10/10; canonical manifest hashes match. A fresh reproduction in this sandbox was unusable because Chromium failed to launch. Stored-file equality is not fresh execution. |
| Matched-budget main results and metrics | **PARTIAL** | Independent arithmetic over raw JSON reproduces all arm outcomes and 20/20 Chimera vs replay-5000 paired agreement. The timing metric labeled p50 is not the conventional median; main run records also omit code revision. |
| Timestamps, hashes, revisions, environment, provenance | **PARTIAL** | Contracts v1–v4 run timestamps, manifest hashes, revisions, and environment records agree; the superseded v1 record has the expected stale manifest hash. The verifier run hashes and revision chronology agree. Matched-budget main records have canonical manifest hashes but no code revision and report browser build `unknown`. Replay references are absolute local paths. Metadata cannot prove that a historical browser or API call occurred. |
| Historical artifacts fabricated? | **UNVERIFIED** | No positive evidence of fabrication was found. A stored JSON record, hash, or matching reproduction file cannot establish that the described execution happened. The claims remain limited to artifact provenance and arithmetic. |
| Held-out human audit | **VERIFIED** as provisional | Packet contains 184 episodes; `decisions.json` has no decisions, reviewer, or export timestamp. Audit remains 0/184. The answer key remains blinded; no adjudications were created. |
| Credentials / paid API use | **BLOCKED** | No `MODEL_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GEMINI_API_KEY` is present. No paid/live-model call was made. Live-model reproduction is blocked. |

## Commands and observed results

Commands run in the isolated review checkout unless stated otherwise:

```text
git rev-parse HEAD
  cb13dbabd54bf4e4630d5234995be55129621041 before review changes

python3 -m pytest --collect-only -q
  940 collected

PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q
  837 passed, 35 failed, 83 errors in 60.88s (sandbox-limited; 955 collected)

PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q \
  tests/test_contracts.py tests/test_sauce_adapter.py \
  tests/test_workbench_arxiv.py tests/test_workbench_pilots.py \
  tests/test_workbench_batch2.py tests/test_workbench_batch3.py
  142 passed in 14.13s after review fixes

node --test research/js/*.test.mjs research/js/viz/*.test.mjs \
  research/js/pages/*.render.test.mjs research/sigil/*.test.mjs \
  workbench/web/js/*.test.mjs
  93 passed, 0 failed

GitHub Actions run 47404462372 on commit 6282f697f71baae92ebd45232097865b900bf7bb
  9/9 jobs passed; Python 3.12: 955 passed, 38 subtests passed in 248.01s
  pip-audit 3.9: no known vulnerabilities, 1 ignored; 3.11: no known vulnerabilities

python3 review/independent_recompute.py
  wrote review/evidence/recomputed-metrics.json

python3 review/rerun_contracts_accuracy.py --output-dir \
  review/evidence/contracts-rerun-after-hardening-20261204T184214Z
  v1-v3 reproduce their labels; v4 abstains on incomplete query evidence

python3 review/compare_contract_runs.py \
  review/evidence/contracts-rerun-after-hardening-20261204T184214Z
  v1-v3: no per-condition changes; v4: 6 conditions changed

python3 -m ruff check ...
  not available locally (ruff is not installed); target commit's remote lint job passed
```

The initial `git clone https://github.com/Kartik-99999/project-chimera` attempt failed with DNS resolution unavailable. Remote branch, pull-request and workflow state were therefore verified through the connected GitHub API. The full Python failures are not treated as passing tests; the target’s separate GitHub Linux CI result is reported independently.

## Experimental reconstruction

### Contracts accuracy v1–v4

The independent recomputation reads each frozen run JSON and manifest, recalculates expected/observed flags, checks recorded timestamps and revision chronology, recomputes manifest hashes, and compares replay payloads. Fresh reruns against unmodified target code were copied from their throwaway directories to `review/evidence/contracts-rerun-at-target-20261204T180808Z/`. Results:

| Run | Conditions | Decisive | Expected flags | Recomputed flags | Label matches | Reported H4 |
|---|---:|---:|---:|---:|---:|---:|
| v1 superseded | 14 | 11 | 7 | 8 | 10/11 | 14/14 |
| v1 final | 14 | 11 | 7 | 7 | 11/11 | 14/14 |
| v2 | 9 | 8 | 5 | 5 | 8/8 | 9/9 |
| v3 | 9 | 7 | 4 | 4 | 7/7 | 9/9 |
| v4 | 9 | 7 | 4 | 4 | 7/7 | 9/9 |

The superseded v1 run remains preserved and is correctly identified as flawed: it has one extra flag and a manifest hash that does not match the final manifest. The final runs’ manifest hashes match; recorded code revisions exist and precede their recorded run times. The post-hardening summary hashes each changed source file because the experiment runner records only `git HEAD`; those generated runs were made from the uncommitted review working tree based on `cb13dba`, not from byte-for-byte `cb13dba` source.

These experiments use constructed stage dictionaries and scripted claims, one condition per case, with no model. The archived snapshot files contain only `run_id` and `constructed: true`; the runner passes stages and expected values inline to both `judge_contract` and `replay_from_disk`. So H4 re-evaluates the same in-memory evidence; it does not reload archived stage evidence. The analyzer compares status, aggregate and `(check_id, satisfied)` pairs but ignores details and evidence references. Full result payloads differ only in the `unavailable_reason` field for unavailable cases (3/3 in v1, 1 in v2, 2 in v3, 2 in v4), which the weaker H4 comparison overlooks. All replay snapshot references are absolute `/Users/kartikbhardwaj/project-chimera/...` paths.

After review hardening, v1–v3 retain all target labels. v4 changes six conditions: Q1, Q2, Q3, Q5, O1 and O3 become `unavailable` because their stage records omit the URL needed to validate query and origin. O2 remains a verified flag because its bot-gate signal is explicit; Q4/O4 were already unavailable. Thus 8/9 v4 conditions are unavailable under the stricter evidence contract. Three cases that the frozen manifest labels as flags now abstain; they are not valid false-negative measurements because their fixtures lack the evidence needed to classify them. This exposes a v4 design gap: a future version needs URL-bearing captured states or must preregister those cases as unavailable. The frozen manifests and runs were not edited. The per-condition comparison is in `review/evidence/contracts-rerun-after-hardening-20261204T184214Z/before-after-comparison.json`.

The 20/20 precision and recall aggregate is arithmetically correct for the final constructed positive/negative labels over the 9 exercised contracts. It is not a sampled estimate of field precision/recall and should not be generalized to the remaining 7 contracts or live sites.

### Verifier accuracy v1

Independent raw-artifact recomputation confirms 13 recorded conditions, 6 expected and observed flags, all 13 labels matching, three unavailable outcomes, and all seven fixture hashes. Ten historical conditions are labeled browser-leg; three are malformed/missing/wrong-run evidence cases. The report’s own design correctly says claims are scripted and n=1. The local rerun attempt could not start Chromium, so the “real Chromium” execution remains supported by its stored record/environment and CI context, not a new independent browser execution in this review.

### Matched-budget v1 and pilot

The independent script recomputes measured outcomes from the five main raw run files. Each arm has 20 measured episodes: Chimera 10/20 succeeded; replay-100 5/20; replay-1000 5/20; replay-2500 10/20; replay-5000 10/20. The matched Chimera/replay-5000 table is 10 both succeed, 10 both fail, zero discordant pairs. These descriptive values match the report; no generality follows from four constructed scenarios with five trials per cell.

For 20 durations, the stored p50 is index 9 (lower nearest-rank p50), while the conventional even-sample median averages indices 9 and 10. Recomputed conventional medians are: Chimera **3940.5 ms** (published 2592), replay-100 **371.5 ms** (371), replay-1000 **1284 ms** (1283), replay-2500 **2678 ms** (2578), replay-5000 **4303.5 ms** (3324). The outcome conclusions are unaffected; the timing column should say nearest-rank p50 or be recalculated as median.

All five archived pilot reproduction arms match the stored pilot outcome/status tuples 2/2 each, and the manifest hashes match their canonical hashes and metadata. This verifies committed artifact consistency, not fresh execution. The main arm JSON has no `code_revision`; its browser build is `unknown`. The pilot reproduction metadata does record a code revision preceding its timestamp.

### Human audit and live model

The packet has 184 held-out episodes and zero completed human decisions. It remains provisional. No API credentials were available, so no fresh live-model result can be reported. Stored statistics and manifests do not prove original paid API calls; none were fabricated for this review.

## Confirmed contract defects and review-branch fixes

Adversarial probes against `cb13dba` confirmed these false-positive paths:

- GitHub search, arXiv and Stack Overflow accepted nonempty results for an unrelated query; GitHub search treated the string `"false"` as truthy `served`.
- Those search judges did not bind evidence to the approved HTTPS origin and exact search path, so a matching query on a foreign URL could pass.
- BBC headlines and weather checks could accept a foreign origin whose URL merely contained the expected path.
- Sauce stress T6 accepted any visible completion text instead of the expected order confirmation.
- `VerificationResult.from_dict` accepted boolean `contract_version=True` and aggregate/status data inconsistent with its checks.

The review branch adds checks and regression tests for these cases. Search states without a URL now yield `unavailable`; a recorded URL with wrong origin, path or query yields failed checks. The focused suite passes 142 tests, and review-branch CI completed all nine jobs successfully. The Python 3.12 CI leg reports 955 passed and 38 subtests passed. The contract decoding gap had no identified production caller, so its direct exposure is uncertain.

Other contract correctness findings remain:

- A run-bound snapshot with no relevant stages can produce `verified` with all checks false instead of `unavailable`; irrelevant stage evidence can similarly be decisive. This can conflate missing evidence with verified failure.
- Studio judge logic copies persisted `satisfied` flags rather than independently judging page evidence.
- The hostile-evidence fuzz test checks that code returns or raises `ContractError`; it does not prove correct tri-state semantics or verdicts.
- Contract manifest tests pin hashes and labels; they do not execute the experiment.

## Security findings ranked by severity

Severity is based on plausible impact in the documented local-browser/workbench threat model; the browser findings are conditional on hostile or injected page content.

### Medium — outbound network requests are not intercepted

Baseline B records and closes popups and detects main-frame departures, but has no Playwright request-routing policy. Page scripts or popup targets can initiate external requests before close/navigation handling. This leaves a network boundary and possible page-visible data exfiltration gap. No adversarial network reproduction was run; this is a confirmed source-level control gap. Add request interception with an explicit per-task origin and method allowlist, and test popup, redirect, fetch, image, WebSocket, and service-worker paths.

### Medium — executor and server resource exhaustion

The executor starts a daemon thread per submitted run, while the semaphore limits active browser slots rather than the submission queue. A 600-second watchdog can mark a run failed but cannot terminate its blocked worker; the worker retains a slot. Two wedged workers can starve later work until restart. The HTTP server also has no handler-thread cap; its 30-second socket timeout is an inactivity timeout, not a total connection/thread bound. Existing timeout coverage releases its worker manually and does not demonstrate recovery. Add bounded admission, worker/process termination, and handler caps, then test recovery under blocked work.

### Medium — DOM authorization can accept a same-name replacement

Baseline B authorizes `(tag, name)` and uses a lazy locator after revalidation. A same-name replacement can satisfy that identity while differing from the originally inspected control. The code documents a final TOCTOU window; the broader same-name substitution risk was established by source review, not browser exploit reproduction. Bind authorization to a stable element identity or a signed/unique property and test replacement between inspection and action.

### Historical static-file traversal — patched at target, direct HTTP proof limited

At the pre-fix commit, direct local fixture probes reproduced encoded traversal and symlink escape through static path checks/translation, including reading a local outside-root fixture. At `cb13dba`, resolved-path containment and symlink checks reject these direct probes; seal and Baseline B focused tests passed (37 tests). The server HTTP suite could not be independently exercised locally because sandbox policy denied socket binding. GitHub CI for the target passed browser/server jobs. Retain the fix; add an unsandboxed integration run to verify status codes and response bodies.

The direct probe compared the old predicate with `Handler._static_allowed` and `SimpleHTTPRequestHandler.translate_path`; it showed the old predicate accepted `/docs/%2e%2e/private.txt` and `/docs/escape`, while the current predicate rejected both. The fixture read `TRAVERSAL-SECRET` and `SYMLINK-SECRET` only through the simulated translated target when the old predicate allowed it; this was not an HTTP response. `python3 -m pytest -q tests/test_workbench_server.py tests/test_seal.py tests/test_baseline_b.py` produced 37 passed and 24 server-fixture errors; every error was the sandbox denying `socket.bind()` with `PermissionError`.

The executor probe held one run slot, submitted six runs, and observed six `workbench-*` threads before the slot was released; all six remained queued through cancellation and then reached cancelled status after release. A 0.3-second wedged-run probe observed terminal status `failed`, the worker still registered, and the slot unavailable until the test manually released the worker. The corresponding test `tests/test_workbench_executor.py::test_run_timeout_marks_wedged_run_and_refuses_late_writes` passed (1/1). Source search `rg -n 'context\.route|page\.route|route_from_har|request\.abort|request\.continue|requestfinished|requestfailed' benchmarks/baseline_b.py benchmarks/observer.py` found no request interception APIs.

### Low — dependency waiver and audit scope (fixed and CI verified in review branch)

At target, `PYSEC-2026-1845` was ignored unconditionally for both Python 3.9 and 3.11 despite documentation saying only the 3.9 pytest pin was affected. The `pip-audit --requirement requirements-dev.txt` scan did not include `constraints-ci.txt`, so its isolated resolver was not guaranteed to audit the tested pinned closure. The review branch scopes the waiver to 3.9 and adds `requirements-audit.txt` including the CI constraints. The 3.9/3.11 audit jobs both passed; logs show no known vulnerabilities, with one ignored only on 3.9. Runtime Playwright remains a version range in `pyproject.toml` without a lockfile.

No credentials were found in the inspected fixtures. The gitleaks action passed on the target commit. Browser profile directories and root are mode 0700; password prompts are redacted in the reviewed prompt path.

## Research credibility assessment

**Credible as deterministic software checks:** the constructed cases, hashes, committed run JSON, and matched-budget arithmetic are internally reproducible. The reports generally disclose the small n and fixture-only scope. The preserved superseded v1 run is a positive transparency practice.

**Not evidence of AI reliability:** no contracts-accuracy run involved a browser or model; verifier claims are scripted; the live-model experiment is blocked by absent credentials. The verifier-accuracy browser records are historical fixture executions, not diverse web tasks. Twenty paired matched-budget results demonstrate agreement on those fixed conditions, not equivalence or superiority in a broader population.

**Provenance is incomplete:** hashes protect artifact consistency but are not execution attestations. The main matched-budget data omit a code revision; some replay refs are machine-specific absolute paths; stored results cannot establish that the original calls took place. No positive fabrication evidence was found.

## Independent project rating

| Dimension | Score | Criteria |
|---|---:|---|
| Regression and CI evidence | 19/25 | Broad suite, real browser tests, and green target/review CI; local full Python reproduction remains blocked by environment. |
| Verifier correctness and security | 14/25 | Strong typed checks and useful fuzzing, but confirmed query/origin false positives, missing-evidence ambiguity, network gap, TOCTOU and availability risks. |
| Research design and interpretation | 12/25 | Constructed experiments are transparent and appropriately narrow in places; H4 wording, p50 labeling and lack of live/held-out results limit claims. |
| Provenance and reproducibility | 9/15 | Contract run hashes/revisions are sound; main matched-budget revision is absent and browser reproduction is environment-blocked. |
| Documentation and governance | 8/10 | Useful handover and preserved failed fixture run; handover’s remote PR state is stale, and the human audit correctly remains provisional. |
| **Total** | **61/100** | **Research prototype; not ready for unattended use with untrusted pages.** |

## Merge readiness and actionable work

PR #1 is already merged according to GitHub, so there is no merge action to take. I did not merge it. The separate verification branch contains confirmed false-positive fixes and CI audit corrections, and its nine-job CI run is green. Treat it as **not ready to merge to the default branch** until the remaining high-impact network-boundary, authorization-identity and resource-exhaustion controls are addressed.

1. Enforce request interception and bounded outbound destinations for Baseline B, including redirects and popup/resource requests.
2. Bound queued execution and HTTP handlers; provide a way to stop wedged workers and verify slot recovery.
3. Replace `(tag, name)` revalidation with stable element identity and add an adversarial DOM replacement browser test.
4. Make missing or irrelevant evidence unavailable where required; independently evaluate Studio evidence rather than copying its flags.
5. Run the fresh verifier and matched-budget pilot on an available Chromium host; publish their commands and complete output separately from stored-artifact comparisons.
6. Correct the matched-budget median label/calculation in a future report version without rewriting frozen evidence; add the main run code revision and browser build to any new run.
7. Keep the 184-episode human audit blocked until authorized reviewers adjudicate it; do not unblind the answer key to generate labels.
8. Only after credentials and explicit budget authorization, run live-model experiments with versioned prompts, recorded API/model metadata, and preregistered evaluation criteria.

## Review tooling and limits

Three general-purpose subagents were assigned independent experiment, security, and test/research audits. No dedicated specialist-agent definitions for Python, Playwright, security or statistics were available in this environment. A pinned official Playwright skill was inspected, but its required `playwright-cli` was unavailable; no unreviewed agent or installer was executed. The existing `review/evidence/` contents were copied byte-for-byte to `review/archive/20261204T184214Z/evidence/`; `SHA256SUMS.txt` records the archive hashes. Unmodified-target reruns and post-hardening runs are in separate directories. A blocked pilot rerun with raw harness-error rows and blocked verifier attempt metadata are preserved. The local project clone used the existing object database after remote DNS failed. No paid API was called. Frozen research artifacts remain unchanged.
