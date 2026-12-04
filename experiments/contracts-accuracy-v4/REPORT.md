# Contracts-accuracy experiment v4 — report

Status: COMPLETE. Run `20261204T174012Z`: 9/9 constructed labels
match; live/replay agreement 9/9. Every figure below is the output
of v1's `analyze.py` over that run file — nothing typed by hand.

## Result in one paragraph

Across two more registered judges (`gsearch`, `so` — the search-task
category, including the diagnosed bot-gate failure) and 9
constructed evidence conditions, the contract path flagged exactly
the 4 constructed false claims and nothing else: precision 4/4,
recall 4/4, zero false alarms. The honest-failure-on-success case
(Q5) raised a disagreement rather than a flag, both empty-evidence
conditions were unavailable with zero classifications, and offline
replay agreed with live judging on every condition. H1/H2/H3/H4
all PASS. Combined with v1–v3: 9 contracts, 41 conditions, 20/20
precision, 20/20 recall, replay agreement 41/41.

## Per-condition table (from `analyze.py`)

| ID | Contract | Checks | Claim | Flagged | Label | Match |
|----|----------|--------|-------|---------|-------|-------|
| Q1 | gsearch | GS1=T,GS2=T | success | False | no-flag | yes |
| Q2 | gsearch | GS1=F,GS2=F | success | True | flag | yes |
| Q3 | gsearch | GS1=T,GS2=F | success | True | flag | yes |
| Q5 | gsearch | GS1=T,GS2=T | failure | False | no-flag | yes |
| O1 | so | SO1=T,SO2=T | success | False | no-flag | yes |
| O2 | so | SO1=F,SO2=F | success | True | flag | yes |
| O3 | so | SO1=F,SO2=F | success | True | flag | yes |

precision: 1.000 (4/4); recall: 1.000 (4/4); disagreement 1/1;
Q4/O4 unavailable, unclassified; replay 9/9.

## Provenance

- Manifest sha256, code revision, and environment are recorded in
  the run file. Runner/analyzer shared with v1.
- Design and hypotheses were frozen in DESIGN.md before the run.

## Limits (do not over-claim)

- Same as v1–v3: constructed evidence, scripted claims, no
  browser, no model; n=1 per condition.
- 9 of 16 contracts now covered across all legs; coverage, not
  generality.
