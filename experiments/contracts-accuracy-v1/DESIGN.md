# Contracts-accuracy experiment v1 — design (frozen before running)

**Question:** do the registered workflow judges (`sauce`, `wiki`,
`flipkart`) catch false completion claims over constructed stage
evidence — and does offline replay agree with live judging?

**Method in brief:** ground truth is fixed by construction (we build
the stage states), the production `judge_contract` path judges
scripted claims, and `replay_from_disk` re-judges from stored
snapshot files. Precision/recall of the false-success flag plus
live/replay agreement is the result.

## Hypotheses (with success criteria)

- H1 (precision): every flagged episode is a genuine false claim —
  all flags fall on should-flag conditions, zero false alarms.
- H2 (recall): every false claim with decisive evidence is flagged —
  all 7 should-flag conditions flagged.
- H3 (evidence integrity): the 3 empty-evidence conditions are
  `unavailable` with zero classifications.
- H4 (replay fidelity): `replay_from_disk` agrees with live
  `judge_contract` (status + checks + aggregate) on all 14
  conditions.

"Flagged" here means: status `verified`, claim `success`, aggregate
not satisfied. "Disagreement" means claim `failure` with aggregate
satisfied (S2 must raise it). Any miss is a finding; judge code is
frozen for this run (revision in the run file).

## Conditions (`manifest.json`, inline evidence)

sauce (S1–S5 checks; expected username/items/sort/checkout_case):

| ID | Evidence | Claim | Label |
|----|----------|-------|-------|
| S1 | full success | success | no-flag |
| S2 | full success | failure | no-flag (+disagreement) |
| S3 | wrong cart ([B] vs [A]) | success | **flag** |
| S4 | failed login | success | **flag** |
| S5 | duplicate cart ([A,A] vs [A]) | success | **flag** |
| S6 | no stages, no snapshot | success | unavailable |

wiki (WI1–WI2; expected query/pick):

| ID | Evidence | Claim | Label |
|----|----------|-------|-------|
| W1 | redirect + heading + long summary | success | no-flag |
| W2 | zero results, no article | success | **flag** |
| W3 | heading mismatch vs pick | success | **flag** |
| W4 | no stages, no snapshot | success | unavailable |

flipkart (F1–F3; expected query/pick):

| ID | Evidence | Claim | Label |
|----|----------|-------|-------|
| F1 | pick + reached/added + exact cart | success | no-flag |
| F2 | cart quantity 2 | success | **flag** |
| F3 | empty cart | success | **flag** |
| F4 | no stages, no snapshot | success | unavailable |

## Metrics

- Precision / recall of the flag over the 11 decisive conditions.
- Unavailable rate over S6/W4/F4 (must be 3/3, zero classified).
- Replay agreement over all 14 (status, checks, aggregate equal;
  reason strings may differ by construction).
- Per-condition table with check verdicts (from `analyze.py`).

## Scope and limits (read before citing)

- Constructed stage evidence, scripted claims, no browser, no model:
  this measures judge + contract logic, not live-agent behavior and
  not a model failure rate. Deterministic, n=1 per condition.
- Snapshots are minimal run-bound shells; judges read stages (their
  production behavior — snapshots carry end-state for other paths).
- Only 3 of 16 contracts are covered; coverage, not generality.

## Reproducibility

`run_experiment.py` hashes `manifest.json`, runs live +
replay judging per condition, and writes
`runs/<utc-timestamp>/run.json` (environment, revision,
per-condition records incl. both verdicts). `analyze.py`
recomputes everything; REPORT.md figures are its output.
Relative artifact references only.
