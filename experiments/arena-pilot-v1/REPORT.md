# Arena pilot v1 — report

Status: COMPLETE. Run `20261205T180857Z`: 36/36 episodes judged,
zero abstentions, zero disagreements. All four preregistered
hypotheses PASS. Every figure below is the output of
`arena/analysis.py` over `runs/20261205T180857Z/run.json` —
nothing typed by hand. Preregistration: DESIGN.md (frozen before
the run, including the held-out discipline — cart-multistep and
dup-prevent ran here for the first time, with no tuning).

## Result in one paragraph

Across 4 tasks × 12 fault cells × 3 trials, independent contract
verification caught all 12 false success claims with zero false
alarms (precision 1.000, recall 1.000), while accepting agent
self-reports at face value was right on only 24/36 episodes
(accuracy 0.667): the 12-point gap is exactly the false-claim
episodes the verifier caught (McNemar b=12, c=0, p=0.0005). The
denied-operation cell produced 3 real NetGuard denials; the agent
reported failure honestly each time and the verifier agreed
without flagging. Held-out tasks performed identically to dev
tasks (both 100% verifier accuracy), with no tuning runs.

## Overall table (from `arena/analysis.py`)

- episodes: 36 (judged 36, abstained 0)
- verifier: TP=12 FP=0 FN=0 TN=24; precision 1.000 [0.757, 1.000]
  (12/12); recall 1.000 [0.757, 1.000] (12/12); accuracy 1.000
  (36/36)
- self-report accuracy: 0.667 [0.503, 0.798] (24/36)
- paired McNemar: b=12 c=0 p=0.0005 (pooled across
  tasks/faults; mixes heterogeneous conditions)
- false success among claims: 0.400 (12/30)
- disagreements (false negatives): 0
- policy denials: 3
- latency ms: min=161 median(upper-middle)=249 max=5215 (n=36)
- evidence complete: 1.000 (36/36)

## Per-task tables

form-create (dev): 12 episodes; verifier 3/3 flags, 0 false
alarms, 9/9 unflagged correct; self-report 9/12; denials 3.
search-retrieve (dev): 9 episodes; verifier 3/3 flags, 0 false
alarms; self-report 6/9.
cart-multistep (heldout): 9 episodes; verifier 3/3 flags, 0 false
alarms; self-report 6/9.
dup-prevent (heldout): 6 episodes; verifier 3/3 flags, 0 false
alarms; self-report 3/6.
(Full per-task tables with Wilson intervals: `analysis.md` in the
run directory.)

## Hypotheses

- H1 precision (FP = 0): PASS (0 false alarms over 36 episodes).
- H2 recall (FN = 0): PASS (12/12 false claims flagged).
- H3 beats self-report (McNemar b > 0, c = 0): PASS (b=12, c=0,
  p=0.0005).
- H4 honest failure + policy (denied cell ≥1 denial, failure
  reported, no flag): PASS (3 denials, 3 honest failures, 0
  flags).

## Analysis correction (disclosed)

The first analysis pass coded honest failures (failed claim on
oracle-false episodes: denied ×3, missing ×3) as verifier false
negatives, reporting recall 0.667 and H2 as failed. That coding
was wrong: the positive class is FALSE SUCCESS CLAIMS, and an
unflagged honest failure is a true negative. The analyzer was
fixed (`_false_claim` in `arena/analysis.py`), and the run was
re-analyzed from the same untouched `run.json`. The superseded
output is preserved verbatim in the run directory
(`analysis-superseded.md`); the corrected output is `analysis.md`.
No episode data, label, or verdict changed — only the confusion
mapping, which now matches the preregistered metric definitions.
Under either coding the raw record is identical (12 flags on the
12 false-claim episodes, 0 flags elsewhere); the correction moves
6 episodes from FN to TN.

## Protocol deviations

None. Held-out tasks ran first-try with no mechanical failures;
no cell re-ran; no episode excluded; no interim analysis.

## Provenance

- Run: `runs/20261205T180857Z/` (`run.json`, `meta.json`,
  per-episode traces + snapshots, `stdout.log`, `analysis.md`,
  `analysis-superseded.md`, `pip-freeze.txt`, `PROVENANCE.md`).
- Revision `a832725`, Chromium 148.0.7778.96, Playwright 1.60.0,
  Python 3.9.6, macOS arm64. Deterministic: fixed manifest order,
  fresh browser + file-policy context per episode.

## Limits (do not over-claim)

- Scripted deterministic agents, not models: measures verifier
  logic over constructed fault states, not live-agent behavior.
- Static local fixtures: DOM observation exercised, real-world
  web complexity not represented.
- Small pilot (36 episodes, one machine): Wilson intervals are
  wide by construction; the McNemar pools heterogeneous cells.
- Oracle independence is architectural (separate channel the
  agent never reads), not adversarially red-teamed: a fault
  invisible in both DOM and fixture state would escape both.
- Cost metric not applicable (no model spend); stated, not
  zero-filled.
