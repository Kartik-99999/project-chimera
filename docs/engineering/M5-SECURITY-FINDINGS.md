# M5 security findings (M5-G01 trust-boundary challenge)

Audited revision: `d32be0c` (branch
`eng/chimera-release-assurance`); fixes land on top.
Method: primary-agent inline challenge of every M4 residual
on release-relevant paths (Step 1–7 of skill
`security-hardening` mapped to the single-user loopback
model) + executed adversarial probes with positive controls
+ separate machine review (see M5-SKILLS-AND-REVIEWS.md).
Severity is impact in the documented single-user loopback
threat model. No security-certification language is used.

## Machine-readable finding-to-test matrix

```json
{
  "revision_audited": "d32be0c",
  "findings": [
    {"id": "F-M5-1", "sev": "HIGH", "live": true,
     "title": "codecheck runs untrusted-repo tests with no OS sandbox",
     "location": "veritas/codecheck.py:verify_claim",
     "disposition": "FIXED",
     "tests": ["test_untrusted_refuses_without_sandbox_before_execution",
       "test_local_proceeds_without_sandbox_labeled",
       "test_default_proceeds_when_sandbox_alive",
       "test_bad_trust_value_refused", "test_http_bad_trust_is_400",
       "test_http_untrusted_refused_row_without_sandbox",
       "test_sdk_sends_trust_declaration",
       "test_cli_default_refuses_and_trust_local_runs"]},
    {"id": "F-M5-2", "sev": "MED", "live": true,
     "title": "crashed recovery wedges the plan key on reserved",
     "location": "recovery/plans.py:recover + workbench/store.py",
     "disposition": "FIXED",
     "tests": ["test_fresh_reserved_stays_duplicate",
       "test_stale_takeover_single_winner_sequential",
       "test_stale_takeover_single_winner_concurrent",
       "test_late_complete_after_takeover_is_noop",
       "test_fenced_release_protects_new_owner",
       "test_legacy_unfenced_complete_still_works",
       "test_crash_wedge_heals_on_explicit_resubmission",
       "test_reap_releases_stale_and_marks_attempt",
       "test_reap_skips_fresh_keys",
       "test_reap_lease_matches_store_lease",
       "test_slow_owner_fencing_loss_flags_and_alerts",
       "test_takeover_annotates_done_attempt"]},
    {"id": "F-M5-3", "sev": "MED", "live": true,
     "title": "netproxy DNS decide/connect race (M4 F10)",
     "location": "benchmarks/netproxy.py",
     "disposition": "FIXED",
     "tests": ["test_resolve_vetted_literal_passthrough",
       "test_proxy_forward_resolves_once_to_first_answer",
       "test_proxy_connect_opens_vetted_address_once"]},
    {"id": "F-M5-4", "sev": "LOW", "live": true,
     "title": "unsigned receipt reason claims unchecked digests",
     "location": "benchmarks/receipts.py:verify_receipt",
     "disposition": "FIXED",
     "tests": ["test_unsigned_reason_states_no_signature_checked"]},
    {"id": "F-M5-5", "sev": "INFO", "live": true,
     "title": "doctor omits sandbox posture (trust decision blind)",
     "location": "chimera/cli.py:cmd_doctor",
     "disposition": "FIXED",
     "tests": ["test_doctor_reports_sandbox_label"]}
  ]
}
```

All 25 tests live in `tests/test_m5g01_trust.py`.

## Fix details

- F-M5-1: `verify_claim(..., trust="untrusted")` refuses
  sandbox-less execution for untrusted work before any
  checkout; `trust="local"` is the explicit operator
  declaration (CLI `--trust-local`, HTTP `trust` field,
  SDK param, demo passes local). Trust is recorded on the
  codeclaim row (`submitted.params.trust`). OpenAPI
  `CodeclaimRequest` gains the enum; `docs/openapi.json`
  regenerated via `chimera openapi --write` (+9 lines).
  Fixture tests (g12/g13/server/m4g07) declare local.
- F-M5-2: `recovery_keys.owner` column (additive migration;
  NULL = ownerless legacy rows, heal on contact). Reserve
  takes over stale (>600 s) rows via single-winner CAS;
  complete/release take fenced owner-conditional variants;
  takeover marks the orphaned attempt "error / outcome
  unknown"; re-drive needs explicit resubmission + fresh
  single-use approval. `reap_stale_recovery_keys` is the
  operator cleanup op (never executes). No automatic repeat
  of unknown-outcome effects anywhere.
- F-M5-3: `resolve_vetted` resolves once; forwards and
  CONNECT tunnels open to the vetted address (Host/SNI
  still carry the original name). `rebinding_violation`
  keeps its contract (now a wrapper; empty-answer DNS now
  refuses instead of allowing-then-failing — fail-closed
  tightening, no pinned test contradicted).
- F-M5-4: unsigned reason reworded; status/valid unchanged.
- F-M5-5: `doctor` reports `sandbox.label` +
  `untrusted_codecheck` (refused/sandboxed).

## Challenged and held (no change, with reason)

- Server loopback boundary: all four methods gate on
  `_boundary_ok` (Host allowlist, Origin match,
  Sec-Fetch-Site); no CORS headers emitted; framing
  denied; static allowlist decodes-first. Probes in the
  existing suite; the TOCTOU symlink-swap residual needs
  local write + timing and stays documented.
- `verify_receipt` fail-closed map: only signed-valid is
  valid; MCP passes keys=None (signed → unverifiable,
  never valid). Verified by reading + existing battery.
- Chronicle replay "agrees" badge: claims agreement
  between same-trust-domain artifacts (bundle vs row),
  not authenticity — accurate as worded, no change.
- tools/*, nexus/*, mcp/*, sandbox/workers: still NO
  production callers (re-verified by grep 2026-12-12);
  dormant, not reachable in the default preview. The
  trust pattern above applies when/if they are wired.
- Schedules: drivers pinned to chimera/baseline-a; no
  codecheck/shell reachability. Studio navigate locked
  to bundled pages / approved saucedemo origin with
  runtime re-checks. Executor workflows use fixed URLs.
- Live-site drivers run unmediated (no page-script exfil
  barrier) but only on fixed sites the operator chose;
  a compromised fixed site redirecting off-origin fails
  its postcondition (run fails; scripts already ran).
  Speculative, not concrete: stays a documented
  residual; no page-script barrier is feasible without
  breaking the research use.
- Aggregate scratch: per-run 25 MB artifact cap (fail
  honest), per-file rlimits, worktree removal post-run,
  tested retention CLI. A fleet-wide quota ledger is
  out of minimal scope; single-user disk pressure is
  operator-visible and retention-managed. Documented.

## Independent review (subagent `m5g01-trust-review`)

Verdict SHIP (machine review, not human sign-off). The
reviewer ran the battery (23 then), g12/g20 (80),
g02/g13 (31), m4g07 (93), codeclaim/server subset (5),
ruff on all changed files (clean), and verified the
regenerated `docs/openapi.json` byte-identical. All five
fixes held under challenge; no bypass, race break, or
contract mismatch. 6 follow-ups dispositioned:

1. LOW (fenced complete/release results ignored; slow-owner
   double-execute) — FIXED: `_finish_applied` checks the
   fenced complete; on a lost race the attempt is flagged
   and an alert filed (`test_slow_owner_fencing_loss_flags_
   and_alerts`). Release-False needs no action (key absent
   or owned — both fine post-refusal).
2. LOW (`_mark_orphaned` skips done attempts) — FIXED:
   done rows keep their status and gain a duplicate-risk
   annotation (`test_takeover_annotates_done_attempt`).
3. LOW (trust refusal burns approvals, returns 201) —
   DECLINED with rationale: fail-closed; the error row is
   the established mid-run-failure surface; the approval
   was consumed by a genuine attempt; a pre-authz sandbox
   pre-check would duplicate git reads and risk divergence.
4. INFO (dead unfenced release branch) — FIXED by removal:
   no writer emits "skipped" (proven by grep); refusals
   release, so resubmission needs no tombstone branch.
5. INFO (vetted literal re-enters resolver) — DECLINED:
   `getaddrinfo` on a numeric host performs no DNS;
   `AI_NUMERICHOST` would add no behavior. Single name
   resolution is pinned by test.
6. INFO (stale `build/lib/` copies) — NOT APPLICABLE:
   `build/` is git-ignored local artifacts, never
   shipped or imported.

## Counts

5 findings (1 HIGH / 2 MED / 1 LOW / 1 INFO), all FIXED
with tests. 25 new tests green; affected existing suites
green (g12+g13+g20: 90; m4g05+m4g06+g02: 69; server+m4g07:
141; g11+g05+g09+seal: 69); ruff 0.8.6 clean.
