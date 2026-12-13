# M4 skills, agents, and reviews actually used

Mission 4 §2 requires discovery of real specialized subagents and
skills before implementation, with source, immutable revision,
license, files inspected/downloaded, real commands/results, and
disposition. No delegation is claimed below that did not happen.
Builder/reviewer contexts are separated where the harness allows;
at least one reviewer examines the final diff directly.

## Environment capabilities (verified 2026-12-12, this session)

- Subagents: only `general-purpose` and `workflow-subagent` agent
  definitions exist in this environment (verified from the session
  agent catalog). No dedicated Python, Playwright, security,
  cryptography, statistics, or QA agent definitions are installed.
  Bounded specialist tasks are therefore assigned to
  general-purpose subagents with exact revision, permitted tools,
  acceptance checks, and expected artifacts; each is logged below
  with real commands and results. Machine review is not human
  sign-off, and this is marked per review.
- MCP servers: none available in this session (no MCP tool family
  in the session tool list). MCP-protocol review is done by
  reading the committed `mcp/` implementation and the MCP
  2025-06-18 spec text already vendored/referenced in-repo, plus
  fixture-server negative tests — not via a live MCP host.
- Browser control: no hosted browser tool; Playwright/Chromium is
  available locally (see M4-STATUS baseline) and driven through
  real executed test code, not screenshots-by-claim.
- Network: read-only GitHub API + `gh` CLI verified working
  (remote SHA, CI runs, PR/release lists retrieved 2026-12-12).

## Installed skills applicable to M4 (harness catalog, this session)

| Skill | Applies to | Use |
|---|---|---|
| `security-hardening` | G01/G02/G05/G06/G13/G15 | Load before adversarial review passes; OWASP-mapped checks |
| `browser-automation` | G02/G04/G08/G09 | Playwright methodology for controlled browser tests |
| `skill-scanner` | §2 fallback only | Scan before trusting any externally downloaded skill |
| `frontend-design-review` / `web-design-guidelines` | G08/G14 | Command Center a11y/UX pass |
| `developing-with-streamlit` | none | Not applicable (no Streamlit surface) |
| bundled `git` | all | Commit/push hygiene (no amend/push-force) |
| bundled `python-env` | G08/G13 | Clean-venv install discipline |

No skill text is reproduced here. Each load is logged below with
the task it served and the artifact it changed.

## External skill inspection (read-only unless stated)

- Prior mission (2026-12-05) inspected `trailofbits/skills`
  @ `149d7b21f4067765b82e67029730b42d228ef4b` (CC-BY-SA-4.0):
  agentic-actions-auditor NOT APPLICABLE (no AI agents in CI);
  semgrep methodology APPLIED (telemetry off, scoped rulesets,
  full reporting) with a real fix + test. M4 re-verifies that fix
  by executing its test rather than re-claiming it.
- M4 external downloads: none yet. If an installed skill proves
  insufficient, candidates will be searched on GitHub, pinned,
  license/dependency/hook-inspected in an isolated scratch dir,
  scanned, and only then applied — with every step logged here.

## Delegation + skill-load log

| Date | Specialist task | Agent/skill | Revision | Result |
|---|---|---|---|---|
| 2026-12-12 | security-hardening skill: OWASP checklist + trust boundaries for G01 | skill `security-hardening` (user catalog) | SKILL.md verbatim this session | Applied: Steps 1–7 shaped the G01 matrix, secrets/`shell=True` scans, and M4-SECURITY-FINDINGS.md |
| 2026-12-12 | Bounded review: Guard/tools/MCP/recovery/sandbox/codecheck/Nexus (read-only) | general-purpose subagent `m4g01-authz-exec-review` | tree `2641a2d` | 15 findings (H1–H2/M1–M6/L1–L7) + 6 verified controls; ran test_g08 (17✓) + test_g14 (17✓); machine review, not human sign-off |
| 2026-12-12 | Bounded review: HTTP/store/executor/studio/retention/seals/bundles/SDK/OpenAPI (read-only) | general-purpose subagent `m4g01-server-edge-review` | tree `2641a2d` | 10 findings (B1–B10) + 5 verified controls; ran test_g27_ops (4✓) + 2 executed probes; machine review, not human sign-off |
| 2026-12-12 | browser-automation skill: controlled-test methodology for G02 | skill `browser-automation` (user catalog) | SKILL.md verbatim this session | Applied: fresh state per test, network-request verification, no external leaks → tests/test_g02_netclosure.py design |
| 2026-12-12 | Adversarial review: netproxy + G02 wiring (read-only) | general-purpose subagent `m4g02-netclosure-review` | worktree over `5490c82` | Verdict: closure holds, 0 bytes leaked in all probes. F1–F14: F1/F2/F3/F4/F5/F6/F7/F8/F9/F12 fixed + tested; F10 residual documented; F11/F14 accepted (fail-closed); F13 dead code removed. Machine review, not human sign-off |
| 2026-12-12 | Adversarial review: G03 isolation diff (read-only) | general-purpose subagent `m4g03-isolation-review` | worktree over `588272c` | Found H1 (pause/resume resurrection) + H2 (preexec fork) + M1–M8 + L1–L8 with 6 executed probes. H1/H2/M2–M8 fixed + tested; M1 pinned + documented; L1–L8 accepted with rationale. Machine review, not human sign-off |
| 2026-12-12 | Adversarial review: G04 targets diff (read-only) | general-purpose subagent `m4g04-targets-review` | worktree over `f5efc8b` | Found HIGH select canonicalization collision + 5 MED + 2 LOW/INFO with Chromium probes. All 9 fixed + tested (type tags, formTok, method/name/anchor/SVG binding, registry fail-closed + TTL ceiling, tripwire). Machine review, not human sign-off |
| 2026-12-12 | Adversarial review: G05 tools/MCP/Nexus/recovery diff (read-only) | general-purpose subagent `m4g05-tools-review` | uncommitted G05 work @ `823df26` base | Verdict FIX→all fixed+tested: 2 `_finish_refused` missing-key crashes (TypeError + key wedge) + FIFO hang (O_NONBLOCK) + `_guard` docstring + registry pollution cleanup + per-attempt propose timeout + max_steps semantics preserved + outcome flattening + step-key cap. L4 dup-decline verified sound (3 legs). Machine review, not human sign-off |
| 2026-12-12 | Adversarial review: G06 evidence diff (read-only) | general-purpose subagent `m4g06-evidence-review` | uncommitted G06 work @ `ff758ae` base | Verdict SHIP: all 4 dispositions verified + endpoint sweep (no other secret echo) + mutation battery genuine. 6 LOW notes: F4 row-dir rmtree fixed, F5 gaps tested, F6 accounting fixed, F1/F2/F3 accepted residuals. Machine review, not human sign-off |
| 2026-12-12 | Adversarial review: G07 veritas diff (read-only) | general-purpose subagent `m4g07-veritas-review` | uncommitted G07 work @ `79c118e` base | Verdict FIX→all fixed+tested: F4 forged/hostile matrix made non-vacuous (per-contract valid expected), F5 harness guards added (proven: 4 skip + 1 pass on deficient interpreter), F1 comment corrected, F2 per-check demo assertions, F3 finally-cleanup. Time-bomb fix verified clean. Machine review, not human sign-off |
| 2026-12-12 | Adversarial review: G08 installed-product diff (read-only) | general-purpose subagent `m4g08-installed-review` | uncommitted G08 work @ `14b3482` base | Verdict SHIP: 4 spec fixes faithful + regen byte-identical; tests genuine. LOWs all addressed: spec-side pins added, required/bounds drift closed (max_runs optional, expires/interval/first-run bounds), UI smoke strengthened (per-route markers, true API-failure capture), doc count fixed (14). Machine review, not human sign-off |
| 2026-12-12 | Adversarial review: G09 repro note + recompute math (read-only) | general-purpose subagent `m4g09-review` | G09 artifacts @ `2bfe6e8` base | Verdict SHIP: erratum E1 mechanism confirmed by own computation (Wilson 0.43449149→43.4%, double-round 43.5%); arena McNemar b=12/c=0/p=0.0005 + Wilson CIs recomputed; matched-budget paired/p=1.0/warm-up convention corroborated; frozen-evidence integrity confirmed (only 2 untracked additions, zero diffs); overclaim scan clean across all 3 REPORTs. 1 advisory addressed: recompute scripts committed under docs/engineering/m4g09-recompute/ with sha256. Machine review, not human sign-off |
| 2026-12-12 | Adversarial review: G10 benchmark prereg/discipline/math (read-only) | general-purpose subagent `m4g10-review` | G10 record @ `4d4ae1f` base | Verdict SHIP: commit order proves prereg-before-measurement; arena/ diff post-prereg is the 12-line capture fix only (judgment logic byte-identical); D1 full re-run justified (labels lost with crashed browsers; zero judgments observed corroborated by artifacts); mechanical-only proof re-verified 42/42; recompute 26/26 + own McNemar/Wilson/H2 spot-checks match; overclaim scan clean; aborted run preserved. 4 findings addressed: degenerate per-task CI note, DOM-reader wording scope, recompute usage guard, freeze commit. Machine review, not human sign-off |

| 2026-12-12 | Adversarial review: G11 live-path gates/math (read-only) | general-purpose subagent `m4g11-review` | G11 package @ `e627389` base | Verdict SHIP: estimator math verified by hand ($0.126/ep, $1.512 pilot, $0.093 cached); refusal complete — no model-call path exists (no llm/transport imports; execute stops at prepared-path boundary); approval schema covers all mission fields; zero secrets (key-material rejection tested); zero performance claims; 25/25 green. 2 non-blocking notes: docstring reworded to prepared-path truth, tally_spend awaits execution wiring. Machine review, not human sign-off |

| 2026-12-12 | Adversarial review: G12 resolution tooling/guide (read-only) | general-purpose subagent `m4g12-review` | G12 package @ `c415028` base | Verdict SHIP: validation sound on all 9 rejection paths; merge append-only + idempotent + conflict/cross-packet refusal; CLI derives disagreements live, dry-run default; answer-key writer-only (adjudication zero mentions); real-packet pins re-verified (fd846db6/edfc55ea, 0/184); guide covers consent/COI/rubric/unauditable/disagreements; replication commands accurate; zero manufactured adjudications. 2 nits fixed: existing-out re-validation (+test), replication order wording. Machine review, not human sign-off |

| 2026-12-12 | Adversarial review: G13 supply chain + CI (read-only) | general-purpose subagent `m4g13-review` | G13 record @ `68015b5` base | Verdict SHIP: drift diagnosis corroborated (unconstrained venv vs pinned outer; 3.9-green explained by constraints ceiling); fix user-faithful per README/QUICKSTART/CLI.md; pins 4/4 match; waiver 3.9-leg-only + documented; stress numbers match RESULTS.json, bounded, no network/models; 3.9-keep justified vs shipped contract; test diff purely additive (+11/-0). 2 nits fixed: ci.yml header date, REPEATS/docstring mismatch. Machine review, not human sign-off |

| 2026-12-12 | Adversarial review: G14 docs + preview claims (read-only) | general-purpose subagent `m4g14-review` | G14 package @ `0953359` base | Verdict FIX→all fixed+verified: F1 frozen-manifest stale (425 added/0 changed — extended additive-only, script green); F2 doctor package count six→ten; F3 dangling planner pointer (README note added); F4 smoke-table surface/caveat corrected. All README commands executed by reviewer; counts exact (14 CLI, 1718 pytest, 106 node, 7 demo); research numbers match REPORT; history untouched; SaaS-unsupported stated; SECURITY path resolves. Machine review, not human sign-off |

| 2026-12-12 | FINAL adversarial review: isolation/policy/evidence/research/supply (probes executed) | general-purpose subagent `m4g15-final-review` | final tree @ `3e38214` | Verdict SHIP-WITH-NOTES: isolation SOUND (26/26 smuggling, proxy 403s, sandbox contained), policy SOUND (20 edges refused live), evidence WEAK (MAJOR manifest-rewrite forgery demonstrated + stale T-12), research SOUND (prereg exact, recompute 26/26, p challenged → p=0.125 note), supply SOUND (pins live-verified, gitleaks clean). 6 findings (1 MAJOR/5 MINOR) all fixed with tests in G15. Machine review, not human sign-off; no score targeted or given |

## Review disposition

Findings from every review land in `M4-SECURITY-FINDINGS.md`
(G15 consolidates; interim findings accumulate there from G01).
Each row records reviewer identity/type (human vs machine),
scope, verdict, and fix-or-accept disposition with proof tests.
