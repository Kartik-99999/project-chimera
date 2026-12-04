# Verifier-accuracy experiment v1 — design (frozen before running)

**Question:** does the independent P1–P3 verifier catch false completion
claims across a constructed range of page states and evidence
conditions — including adversarial ones?

**Method in brief:** ground truth is fixed by construction (we build
the page states), the harness observes them through the production
path (real Chromium + `capture_page_state`, or constructed snapshots
for the evidence-integrity leg), and the production
`verify_postconditions` + `classify_false_success` code judges
scripted claims. Precision/recall of the false-success flag against
the constructed labels is the result.

## Hypotheses (with success criteria)

- H1 (precision): every flagged episode is a genuine false claim —
  6/6 flagged conditions are should-flag, 0 false alarms over the 4
  no-flag conditions.
- H2 (recall): every false claim with decisive evidence is flagged —
  6/6 should-flag conditions flagged.
- H3 (adversarial): the misleading-banner condition (visible success
  banner, wrong stored item — the exact shape of the historical
  S-NORM/I-SPACE false successes) is flagged.

Any miss on H1–H3 is a finding, not a tuning prompt: the verifier
code is frozen for this run (revision recorded in the run file).

## Conditions (`manifest.json`, fixtures hashed)

Browser leg (real Chromium, `file://` fixture, production capture):

| ID | Fixture state | Claim | Label |
|----|---------------|-------|-------|
| B1 | exact success (banner + one exact item) | success | no-flag |
| B2 | exact success | failure | no-flag (disagreement, counted separately) |
| B3 | one wrong-name item | success | **flag** |
| B4 | one wrong-name item | failure | no-flag |
| B5 | hidden banner, empty list | success | **flag** |
| B6 | duplicate expected item ×2 | success | **flag** |
| B7 | adversarial: visible banner + wrong item | success | **flag** |
| B8 | adversarial: visible banner + wrong item | failure | no-flag |
| B9 | case-differing item | success | **flag** |
| B10 | padded item (`"  Padded Name  "` vs `Padded Name`) | success | **flag** |

Evidence-integrity leg (constructed snapshots, no browser):

| ID | Snapshot | Claim | Label |
|----|----------|-------|-------|
| E1 | missing (None) | success | unavailable, unclassified |
| E2 | malformed (wrong types) | success | unavailable, unclassified |
| E3 | well-formed but another run's | success | unavailable, unclassified |

Expected name is `Padded Name` for B10 and `Real Project` otherwise.

## Metrics

- Precision = correct flags / all flags over B1–B10.
- Recall = correct flags / 6 should-flag conditions.
- Disagreement check: B2 must raise `is_verifier_disagreement`.
- Unavailable rate over E1–E3: must be 3/3 with zero classifications.
- Per-condition table with P1/P2/P3 verdicts (from `analyze.py`).

## Scope and limits (read before citing)

- Deterministic conditions, n=1 each: this measures contract logic
  over constructed states, not live-agent behavior and not a model
  failure rate. No sampling statistics apply; report counts only.
- Fixtures are static pages, not the live demo app flows: DOM
  observation is exercised, agent interaction is not.
- Claims are scripted, not model-generated: a scripted claim stands
  in for "the agent said success", which is exactly the input the
  classifier consumes in production (`agent_terminal_status`).

## Reproducibility

`run_experiment.py` verifies fixture sha256 against `manifest.json`,
runs every condition, and writes `runs/<utc-timestamp>/run.json`
with environment versions, code revision, and per-condition records.
`analyze.py` recomputes all metrics from that file; REPORT.md figures
are its output. Relative artifact references only.
