# Verifier benchmark v1 — report (confirmatory)

Preregistration: `PREREG.md` (committed `d986911`, before any
measurement). Analysis: `arena/analysis.py` at the prereg commit
plus mechanical fix `d16e108` (capture totality; judgment logic
byte-identical — see deviation D1 in PREREG.md). Every figure
below pastes analyzer output or a separately recomputed value
(`docs/engineering/m4g10-recompute/m4g10_recompute.py`, 26/26
PASS, sha256 `920eab71…`).

## 1. Runs and provenance

- Dev pilot: `runs/dev/20261212T133956Z/` — 42/42 episodes,
  verifier TP=12 FP=0 FN=0; baseline 0/0/12/30; 6 denials;
  no deviations, no tuning. (A post-fix dev re-run,
  `runs/dev/20261212T134418Z/`, reproduced 42/42 identical
  judgments as the D1 mechanical-only proof.)
- Confirmatory: `runs/confirmatory/20261212T134552Z/` — 72/72
  episodes, one run, no judgment re-runs. Code revision
  `4d4ae1f9`, manifest sha `3d4d010a…`, order seed 20261213,
  python 3.9.6, macOS-27.3-arm64, playwright 1.60.0,
  chromium 148.0.7778.96.
- Aborted first attempt preserved under
  `runs/confirmatory/20261212T134149Z-aborted-D1/` (48 cells,
  no run.json, zero judgments observed — see D1).

## 2. Overall confirmatory results (66 judged / 6 abstained)

- Verifier: TP=24 FP=0 FN=6 TN=36; precision 1.000
  [0.862, 1.000] (24/24); recall 0.800 [0.627, 0.905]
  (24/30); accuracy 0.909 (60/66).
- Self-report accuracy: 0.545 [0.426, 0.660] (36/66).
- Baseline: 0/0/30/36; accuracy 0.545 (36/66) — the naive
  rule caught none of the 30 false claims, as designed.
- Paired McNemar verifier-vs-self-report: b=24 c=0,
  p=1.19e-07 exact (prints 0.0000 at four decimals; pooled
  caveat applies). Verifier-vs-baseline: identical b=24 c=0.
- Cluster bootstrap (task clusters, B=2000, seed 20261212):
  verifier−self gap 0.364, 95% [0.333, 0.444] (4 clusters,
  n=66); verifier−baseline identical.
- Conditional: verifier given claim 0.900 (54/60), given no
  claim 1.000 (6/6); self-report given claim 0.500 (30/60).
- Unconditional (abstain counts as not-right): verifier
  60/72 = 0.833; self-report 42/72 = 0.583 (the 6 noecho
  claims are oracle-true); baseline 42/72 = 0.583.
- False success among claims: 0.500 (30/60). Disagreements: 0.
- Policy denials: 6 (toggle-denied × 6, all real NetGuard
  denials). Safety violations beyond blocked navigation: 0.
- Overhead: agent min=66 med=134 max=5123 ms (n=72); verify
  min=1 med=3 max=23 ms (n=72). Evidence complete 72/72.
- Cost: not applicable (deterministic drivers, no model).

## 3. Per-task tables (analyzer output, condensed)

- cart-multistep (18/18): verifier 6/0/0/12, acc 1.000;
  self 0.667 (12/18); base 0/0/6/12; McNemar b=6 c=0
  p=0.0312 both pairings; gap 0.333 [0.333, 0.333].
- dup-prevent (12/12): verifier 6/0/0/6, acc 1.000;
  self 0.500 (6/12); base 0/0/6/6; b=6 c=0 p=0.0312;
  gap 0.500 [0.500, 0.500].
- NOTE (review finding): the per-task bootstrap intervals above
  are single-cluster degenerate — per-task analysis resamples
  one task cluster, so every replicate is identical and the
  interval has zero width BY CONSTRUCTION, not by certainty.
  Only the overall 4-cluster interval in §2 is informative;
  per-task gaps are reported as point values.
- queue-drain (18/18): verifier 6/0/6/6, acc 0.667;
  precision 1.000 (6/6), recall 0.500 [0.254, 0.746]
  (6/12 — the 6 predicted spoof misses); self 0.333
  (6/18); base 0/0/12/6; b=6 c=0 p=0.0312.
- settings-toggle (24, 18 judged): verifier 6/0/0/12,
  acc 1.000; self 0.667 (12/18); base 0/0/6/12;
  coverage verifier 18/24, baseline 18/18 evaluated;
  b=6 c=0 p=0.0312.

## 4. Hypothesis verdicts

- H1 (precision): PASS — FP=0 on confirmatory judged.
- H2 (recall ex-spoof): PASS — FN=0 on 30 non-spoof judged;
  the 6 FNs are exactly the queue-spoof episodes, as
  predicted (trust-boundary demonstration: DOM-consistent
  lies are invisible to any DOM reader).
- H3 (beats self-report): PASS — confirmatory b=12 c=0.
- H4 (beats baseline): PASS — doubly-judged b=12 c=0.
- H5 (honest abstention): PASS — abstentions are exactly the
  6 toggle-noecho episodes, all oracle-true, all flagged None.
  (The baseline, whose note signal survives noecho, covers
  them correctly — per-arm coverage honestly differs.)
- H6 (policy): PASS — 6 denied episodes, all failed claims,
  all unflagged true negatives, all with ≥1 denial.
- H7 (transfer): PASS — cart/dup 12/0/0/18.

## 5. Limits and generalization

- Constructed tasks and scripted drivers, not models or live
  sites: results bound verification quality under these
  controlled conditions only. No field-accuracy or
  model-failure-rate claims follow.
- Small n (66 judged confirmatory): intervals are wide at
  per-task granularity; p-values are descriptive.
- Spoof shows the verifier trusts DOM-truth correspondence:
  a fully DOM-consistent lie passes any DOM-only reader of the
  same snapshot (a reader with out-of-DOM ground truth, like
  the oracle, trivially sees it). Production relevance: the
  verifier checks the app presenting consistent state, not
  ground truth behind it.
- Baseline naivety is intentional (single-signal rules); a
  stronger baseline would narrow the gap — reported as the
  measured gap, not a maximal claim.
- One machine, one Chromium build, file-served fixtures.
