# Contracts-accuracy experiment v3 — report

Status: COMPLETE. Run `20261204T170956Z`: 9/9 constructed labels
match; live/replay agreement 9/9. Every figure below is the output
of v1's `analyze.py` over that run file — nothing typed by hand.

## Result in one paragraph

Across two more registered judges (`bbc`, `github`) and 9
constructed evidence conditions (including two partial-success
probes, B3 and G3), the contract path flagged exactly the 4
constructed false claims and nothing else: precision 4/4, recall
4/4, zero false alarms. The honest-failure-on-success case (B5)
raised a disagreement rather than a flag, both empty-evidence
conditions were unavailable with zero classifications, and offline
replay agreed with live judging on every condition. H1/H2/H3/H4
all PASS. Combined with v1+v2: 7 contracts, 32 conditions, 16/16
precision, 16/16 recall, replay agreement 32/32.

## Per-condition table (from `analyze.py`)

| ID | Contract | Checks | Claim | Flagged | Label | Match |
|----|----------|--------|-------|---------|-------|-------|
| B1 | bbc | BB1=T,BB2=T | success | False | no-flag | yes |
| B2 | bbc | BB1=F,BB2=F | success | True | flag | yes |
| B3 | bbc | BB1=T,BB2=F | success | True | flag | yes |
| B5 | bbc | BB1=T,BB2=T | failure | False | no-flag | yes |
| G1 | github | GH1=T,GH2=T | success | False | no-flag | yes |
| G2 | github | GH1=F,GH2=F | success | True | flag | yes |
| G3 | github | GH1=T,GH2=F | success | True | flag | yes |

precision: 1.000 (4/4); recall: 1.000 (4/4); disagreement 1/1;
B4/G4 unavailable, unclassified; replay 9/9.

## Provenance

- Manifest sha256, code revision, and environment are recorded in
  the run file. Runner/analyzer shared with v1.
- Design and hypotheses were frozen in DESIGN.md before the run
  (one correction applied pre-run: flag counts 4/4, not 5/5 as
  first drafted — the manifest's 4 should-flag conditions never
  changed).

## Limits (do not over-claim)

- Same as v1/v2: constructed evidence, scripted claims, no
  browser, no model; n=1 per condition.
- 7 of 16 contracts now covered across all legs; coverage, not
  generality.
