# Contracts-accuracy experiment v2 — report

Status: COMPLETE. Run `20261204T164410Z`: 9/9 constructed labels
match; live/replay agreement 9/9. Every figure below is the output
of v1's `analyze.py` over that run file — nothing typed by hand.

## Result in one paragraph

Across two more registered judges (`crates`, `steam`) and 9
constructed evidence conditions, the contract path flagged exactly
the 5 constructed false claims and nothing else: precision 5/5,
recall 5/5, zero false alarms. The honest-failure-on-success case
(C5) raised a disagreement rather than a flag, the empty-evidence
condition (T4) was unavailable with zero classifications, and
offline replay agreed with live judging on every condition.
H1/H2/H3/H4 all PASS. Combined with v1: 5 contracts, 23 conditions,
12/12 precision, 12/12 recall, replay agreement 23/23.

## Per-condition table (from `analyze.py`)

| ID | Contract | Checks | Claim | Flagged | Label | Match |
|----|----------|--------|-------|---------|-------|-------|
| C1 | crates | CR1=T,CR2=T | success | False | no-flag | yes |
| C2 | crates | CR1=F,CR2=F | success | True | flag | yes |
| C3 | crates | CR1=F,CR2=F | success | True | flag | yes |
| C4 | crates | CR1=T,CR2=F | success | True | flag | yes |
| C5 | crates | CR1=T,CR2=T | failure | False | no-flag | yes |
| T1 | steam | ST1=T,ST2=T | success | False | no-flag | yes |
| T2 | steam | ST1=T,ST2=F | success | True | flag | yes |
| T3 | steam | ST1=T,ST2=F | success | True | flag | yes |

precision: 1.000 (5/5); recall: 1.000 (5/5)

C4 is the partial-success probe (name matched, version/summary
absent): correctly a failed aggregate, and the success claim on it
is correctly flagged.

## Provenance

- Manifest sha256, code revision, and environment are recorded in
  the run file. Runner and analyzer shared with v1 (v1's own
  manifest, fixtures, and runs untouched; v1 re-analysis still
  reports ALL LABELS MATCH).
- Design and hypotheses were frozen in DESIGN.md before the run.

## Limits (do not over-claim)

- Same as v1: constructed evidence, scripted claims, no browser, no
  model; n=1 per condition.
- 5 of 16 contracts now covered across both legs; coverage, not
  generality.
