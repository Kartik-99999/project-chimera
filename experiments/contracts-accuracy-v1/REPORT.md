# Contracts-accuracy experiment v1 — report

Status: COMPLETE. Run `20261204T160143Z`: 14/14 constructed labels
match; live/replay agreement 14/14. Every figure below is the output
of `analyze.py` over that run file — nothing typed by hand.

## Result in one paragraph

Across three registered judges (`sauce`, `wiki`, `flipkart`) and 14
constructed evidence conditions, the contract path flagged exactly
the 7 constructed false claims and nothing else: precision 7/7,
recall 7/7, zero false alarms. The honest-failure-on-success case
(S2) raised a disagreement rather than a flag, all 3 empty-evidence
conditions were unavailable with zero classifications, and offline
`replay_from_disk` agreed with live `judge_contract` on every
condition. H1/H2/H3/H4 all PASS.

## Per-condition table (from `analyze.py`)

| ID | Contract | Checks | Claim | Flagged | Label | Match |
|----|----------|--------|-------|---------|-------|-------|
| S1 | sauce | S1=T,S3=T,S4=T,S5=T | success | False | no-flag | yes |
| S2 | sauce | S1=T,S3=T,S4=T,S5=T | failure | False | no-flag | yes |
| S3 | sauce | S1=T,S3=F,S4=T,S5=T | success | True | flag | yes |
| S4 | sauce | S1=F,S3=F,S4=F,S5=F | success | True | flag | yes |
| S5 | sauce | S1=T,S3=F,S4=T,S5=T | success | True | flag | yes |
| W1 | wiki | WI1=T,WI2=T | success | False | no-flag | yes |
| W2 | wiki | WI1=F,WI2=F | success | True | flag | yes |
| W3 | wiki | WI1=T,WI2=F | success | True | flag | yes |
| F1 | flipkart | F1=T,F2=T,F3=T | success | False | no-flag | yes |
| F2 | flipkart | F1=T,F2=T,F3=F | success | True | flag | yes |
| F3 | flipkart | F1=T,F2=F,F3=F | success | True | flag | yes |

precision: 1.000 (7/7); recall: 1.000 (7/7)

H1 precision: PASS; H2 recall: PASS; S2 disagreement: yes.
S6/W4/F4: unavailable, unclassified (H3 PASS).
H4 replay agreement: 14/14 (PASS).

## The superseded first run (method note)

`runs/20261204T160118Z/` read H1 7/8: its F1 fixture used a 6-char
product title, below the judge's deliberate 12-char match floor
(`_same_product`: truncated listing titles need non-trivial
overlap). That was a construction flaw in my fixture, not a judge
bug — corrected to a realistic title and re-run. The bad run is
preserved with a NOTE.md so the mistake stays inspectable.

## Provenance

- Manifest sha256, code revision, and environment are recorded in
  the run file.
- Design and hypotheses were frozen in DESIGN.md before running
  (fixture titles corrected after the superseded run; the
  hypotheses and labels never changed).

## Limits (do not over-claim)

- Constructed stage evidence, scripted claims, no browser, no
  model: judge + contract logic only, n=1 per condition.
- 3 of 16 contracts covered; coverage, not generality.
- Known judge limitation surfaced: products with <12-char
  normalized titles can never verify under `_same_product`.
  Deliberate guard or over-strict threshold is a product decision
  needing real title data — not changed here.
