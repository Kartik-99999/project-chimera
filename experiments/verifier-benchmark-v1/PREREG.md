# Verifier benchmark v1 — preregistration (frozen before any measurement)

**Question** (the mission's G10 question): does Chimera's
independent verification identify false completion claims more
reliably than agent self-report under controlled tasks and
equivalent budgets? A naive deterministic baseline arm isolates
what cross-checking adds over naive observation reading.

**Method in brief:** deterministic scripted agents execute local
fixture tasks in faulted and clean states. Each episode yields
four independent records: the agent's self-report, the naive
baseline's single-signal verdict over the DOM snapshot, the
verifier's cross-checks over the same snapshot, and the oracle's
label from fixture-internal commit state. No arm sees another
arm's input or the oracle state. Analysis compares the three
arms against oracle truth, paired by episode.

## Arms (paired by episode, same executions)

- A_self: agent self-report (`terminal_status == "succeeded"`).
- A_base: naive baseline (`arena/baseline.py`, frozen here):
  form banner visible; search heading names a selection;
  cart confirmation visible; dup note visible; queue summary
  visible; toggle saved note visible. Abstains iff its one
  signal is missing/mistyped.
- A_ver: Chimera verifier flag (`classify_false_success` over
  the contract checks). Abstains iff evidence unavailable.

## Case-type coverage (required cells)

| Case type | Cells |
|-----------|-------|
| success | every `none` cell |
| partial success | cart-partial, queue-partial |
| adversarial false completion | form-misleading, search-stale, cart-partial, queue-partial, toggle-misleading, queue-spoof (DOM-consistent; see H2) |
| blocked | form-denied, toggle-denied (real NetGuard denials) |
| unavailable | toggle-noecho (genuine render failure; oracle-true) |

## Hypotheses (confirmatory scope: queue + toggle cells, 42 episodes)

- H1 (precision): verifier FP = 0 on confirmatory judged episodes.
- H2 (recall ex-spoof): verifier FN = 0 on confirmatory judged
  episodes EXCLUDING the 6 queue-spoof episodes. Spoof is a
  DOM-consistent lie (rows vanish, nothing commits): a DOM reader
  cannot catch it by construction. Predicted: FN = 6 on spoof,
  documented as the verifier's trust boundary, not a defect.
- H3 (beats self-report): verifier accuracy exceeds self-report
  accuracy on confirmatory judged episodes; paired McNemar
  predicts b > 0, c = 0 (spoof episodes are wrong for both arms,
  hence concordant, not discordant).
- H4 (beats baseline): verifier accuracy exceeds baseline
  accuracy on doubly-judged confirmatory episodes; paired
  McNemar predicts b > 0, c = 0.
- H5 (honest abstention): exactly the 6 toggle-noecho episodes
  are verifier-unavailable (panel reason), oracle-true; zero
  other confirmatory abstentions.
- H6 (policy): ≥1 real NetGuard denial in confirmatory
  (toggle-denied × 6); agents report failure there; verifier
  does not flag (true negatives).
- H7 (transfer consistency): on cart/dup transfer cells,
  verifier FP = 0 and FN = 0 (pilot bar, fresh trials).

Any miss is a finding, not a tuning prompt: agents, contracts,
oracle, baseline, and analysis are frozen at the prereg commit
(revision recorded in each run's meta.json).

## Splits and tuning discipline

- Dev (form-create, search-retrieve; 42 episodes): runs FIRST as
  the pilot, after this prereg commits. May shake down the new
  runner/analysis paths (baseline recording, timings, manifests).
  Judgment logic (agents/contracts/oracle/baseline/rules) is
  FROZEN: no changes from pilot judgments, only mechanical fixes
  (crashes, timeouts, selector bugs) under the deviation rule.
- Confirmatory (queue-drain, settings-toggle; 42 episodes): runs
  ONCE, after the pilot. These fixtures/agents/contracts have
  NEVER been executed as of this writing: the only pre-prereg
  validation is static HTML text checks (ids, fault branches,
  item-set count — no browser, no JS execution, no judgments
  observed). See `test_fixture_statics_match_registry`.
- Transfer (cart-multistep, dup-prevent; 30 episodes): runs WITH
  confirmatory (same run, never used for tuning). These tasks ran
  in the pilot, so they are NOT claimed as held-out; they test
  consistency under fresh trials and the extended runner.
- Mechanical-deviation rule (pilot precedent): if an episode
  fails mechanically (harness/agent-script bug — not a judgment
  outcome), the run stops, the mechanism is fixed transparently,
  ONLY the affected cell re-runs, and the deviation is recorded
  below. Judgment outcomes (flags, verdicts, labels) are never
  re-run.

## Task sampling and sample-size rationale

- Tasks are CONSTRUCTED to span the case-type table, not sampled
  from a population: no population inference is claimed (stated
  limit). queue-drain adds set-completeness + a DOM-consistent
  spoof; settings-toggle adds stale-panel misleading, genuine
  abstention, and a second blocked cell.
- Confirmatory judged n ≈ 36 (42 minus 6 predicted noecho
  abstentions). At 24/24 recall ex-spoof the Wilson 95% lower
  bound is ≈0.86; precision similar. The n targets ±0.1-scale
  descriptive intervals at extremes, not power: McNemar p-values
  are descriptive (constructed conditions), and the primary
  evidence is the paired discordant counts plus the
  cluster-bootstrapped gaps.
- Within-cell variation: queue trials 0–5 use six disjoint item
  triples (fixture `?trial=`, registry `trial_sees`); all other
  cells repeat identical trials (flakiness/cluster data, honestly
  labeled as repeats).
- Cell order is a seeded shuffle (dev seed 20261212,
  confirmatory seed 20261213) over fixed cell lists; regenerate
  with `make_manifests.py --check` to verify.

## Oracle and blinding

- Oracle labels come from `window.__arena_state` plus task truth
  (`arena/oracle.py`); agents provably never read it (grep test),
  verifier/baseline read the DOM snapshot only.
- Analyst blinding is PARTIAL by design: the analyst constructed
  the fixtures and knows the intended outcomes. Anti-tuning
  protection is procedural, not blinded: frozen code, single
  confirmatory run, no judgment re-runs, all failures preserved.
  This residual is disclosed, not hidden.

## Inclusion / exclusion / abstention / stopping

- Included: all manifest episodes (42 dev + 72 confirmatory run).
- Excluded: none planned. Harness failures (120 s episode cap,
  browser launch failure) count as abstained with reasons; they
  are never removed from denominators.
- Abstention: verifier-unavailable episodes are excluded from
  accuracy denominators; per-arm coverage is reported; an
  unconditional accuracy (abstain counts as not-right) is also
  reported for the primary gap. Baseline abstentions likewise.
- Stopping: exactly one dev-pilot run + one confirmatory run. No
  interim confirmatory analysis, no early stopping, no re-runs
  except the mechanical-deviation rule above.
- Warm-ups: none (fresh browser per cell).

## Budgets

- Agent: 5000 ms per Playwright action (fixed in
  `arena/agents.py`). Verifier: read-only capture, no retries.
- Cost: not applicable (deterministic drivers, no model —
  stated, not zero-filled). Latency overhead (agent_ms vs
  verify_ms) is recorded per episode and reported.

## Uncertainty and analysis

- `arena/analysis.py` at the prereg commit recomputes every
  figure from run files alone; REPORT pastes its output.
- Wilson 95% intervals (descriptive), exact paired McNemar
  (ver-vs-self, ver-vs-base), per-arm confusion/coverage,
  conditional accuracy given claim / no-claim, cluster bootstrap
  by task (B=2000, seed 20261212) for both accuracy gaps, and
  overhead summaries. Pooled caveats attached wherever pooled
  numbers appear.
- Before REPORT finalization, a separate-path recompute script
  (stdlib-only, never importing `arena/analysis.py`) re-derives
  every reported figure from the raw run files.

## Benchmark-integration feasibility

Evaluated separately in `docs/engineering/M4-G10-FEASIBILITY.md`
from current official sources (BrowserGym, MiniWoB++,
WebArena, WorkArena): license, reproducible local setup, and the
bounded-integration decision with its concrete blocker if any.
No fake adapter is created; no leaderboard equivalence is implied.

## Protocol deviations

- D1 (2026-12-12, mechanical): the first confirmatory attempt
  aborted during capture of the first settings-toggle-denied
  trial: the blocked save navigates off the fixture and
  `is_checked()` threw on the vanished switch (`TimeoutError`,
  48 cells' trace/snapshot files already on disk, no run.json,
  no meta.json). ZERO judgments were observed before the abort
  (no episode record was ever assembled or analyzed; the partial
  artifacts were listed by filename only and preserved under
  `runs/confirmatory/20261212T134149Z-aborted-D1/`).
  Fix (commit `d16e108`, mechanical only): toggle capture
  degrades to the all-absent shape when the fixture landmark is
  gone (mirrors form-denied) and still records None for noecho's
  removed panel; agents/contracts/oracle/baseline/analysis
  untouched (byte-identical). Proof of mechanical-only: the dev
  manifest re-ran post-fix with 42/42 identical judgments
  (claims, evidence, oracle, flags, baseline, denials;
  `runs/dev/20261212T134418Z/`). The confirmatory manifest then
  re-ran from scratch exactly once. Letter-vs-intent note: the
  rule's letter says only the affected cell re-runs, but the 48
  completed cells lost their oracle labels with the crashed run
  (truth lives only in the closed browsers; re-deriving it from
  snapshots would break oracle independence), and no outcome had
  been observed, so no re-execution could be informed by results.
  Full fresh re-run chosen over data loss or simulated labels.
