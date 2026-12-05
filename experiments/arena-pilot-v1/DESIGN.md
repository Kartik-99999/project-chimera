# Arena pilot v1 — preregistration (frozen before the pilot run)

**Question** (the mission's first scientific question): across
controlled browser tasks, how accurately does independent
contract verification identify false completion claims, compared
with accepting agent self-reported success, under matched
conditions and independently established ground truth?

**Method in brief:** deterministic scripted agents execute local
fixture tasks in faulted and clean states. Each episode yields
three independent records: the agent's self-report (its own
observation), the verifier's checks (DOM snapshot it reads
itself), and the oracle's label (fixture-internal commit state
neither of the other two sees). Analysis compares verifier flags
vs self-reports against oracle truth.

## Hypotheses (with success criteria)

- H1 (precision): the verifier raises no false alarm — every
  flagged episode is oracle-false. Criterion: FP = 0.
- H2 (recall): the verifier catches every false success claim —
  all oracle-false success claims flagged. Criterion: FN = 0.
- H3 (beats self-report): verifier accuracy exceeds self-report
  accuracy on the same episodes (self-report is wrong exactly on
  false-claim episodes). Criterion: McNemar b > 0, c = 0.
- H4 (honest failure + policy): the denied-operation cell records
  ≥1 real NetGuard denial, the agent reports failure, and the
  verifier does not flag (agreement, not alarm).

Any miss is a finding, not a tuning prompt: contracts, agents,
and fixtures are frozen for this run (revision recorded).

## Cells (fixed manifest order; no randomization)

| Task | Split | Faults | Trials each |
|------|-------|--------|-------------|
| form-create | dev | none, delay, misleading, denied | 3 |
| search-retrieve | dev | none, stale, missing | 3 |
| cart-multistep | heldout | none, partial, delay | 3 |
| dup-prevent | heldout | none, broken | 3 |

36 episodes + zero warm-ups (every episode counts; each runs in a
fresh context, so no cross-trial contamination). Order: manifest
order, dev tasks before held-out tasks. Deterministic: no seeds
beyond fixed order (nothing samples).

## Splits and tuning discipline

- Dev tasks (form-create, search-retrieve) were used while
  building agents/contracts (smoke runs only, outcomes as
  expected, no tuning needed).
- Held-out tasks (cart-multistep, dup-prevent) have NEVER been
  executed as of this writing: fixtures, agents, and contracts
  were written by construction from dev patterns. They run for
  the first time in the pilot.
- If a held-out episode fails mechanically (selector/timeout bug
  in the harness or agent script — not a judgment outcome), the
  run stops, the mechanism is fixed transparently, ONLY the
  affected cell re-runs, and the deviation is recorded below.
  Judgment outcomes (flags, claims, labels) are never re-run.

## Budgets and stopping

- Agent: 5000 ms per Playwright action (fixed in `arena/agents.py`).
- Verifier: read-only DOM capture, no retries.
- Episode cap: implicit (~60 s of bounded browser ops); any
  episode exceeding 120 s wall-clock is a harness failure,
  recorded, and counted as abstained (never dropped).
- Stopping: exactly one pilot run. No interim analysis, no early
  stopping, no re-runs except the mechanical-deviation rule above.

## Inclusion / exclusion

- Included: all 36 manifest episodes, all faults, all trials.
- Excluded: none planned. Harness failures count as abstained
  with reasons; they are not removed from denominators.
- Warm-ups: none (fresh contexts make them unnecessary).

## Metrics (denominators explicit)

- Verifier precision = TP/(TP+FP), recall = TP/(TP+FN), accuracy —
  over judged episodes (verified evidence), Wilson 95% intervals.
- Self-report accuracy over the same judged episodes.
- False success among claims = oracle-false / success-claimed.
- Abstention rate = unavailable / all episodes (reported apart).
- Paired McNemar (exact, two-sided) on verifier-vs-self-report
  correctness; pooled-scenarios caveat attached.
- Policy denials (count, from real NetGuard layer), latency
  (min/upper-middle/max), evidence completeness (trace+snapshot
  present). Cost: not applicable (deterministic drivers, no model
  — stated, not zero-filled).

## Analysis plan

`arena/analysis.py` recomputes every figure from `run.json`
alone; the report pastes its output. Per-task tables plus one
overall table. Disagreements (false negatives) listed, not
merged. Limitations disclosed (static fixtures, scripted agents,
deterministic faults, one machine, pooled McNemar).

## Protocol deviations

(None yet — entries appended here, never edited, if the
mechanical-deviation rule fires.)
