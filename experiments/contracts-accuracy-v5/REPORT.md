# Contracts-accuracy experiment v5 — report

Status: COMPLETE. Run `20261205T112058Z`: 14/14 live/bundle
verdicts agree (bundles moved to a separate directory and verified
in fresh subprocesses); 5/5 constructed false claims flagged, zero
false alarms; both empty/stale conditions unavailable with zero
classifications. Every figure below is read from that run file —
nothing typed by hand.

## Result in one paragraph

Across 7 judges (5 registry contracts, the studio judge, and the
legacy P1–P3 path) and 14 constructed evidence conditions, offline
bundle replay reproduced live judging exactly — same status, same
aggregate, same per-check outcomes — on every condition, including
the wrong-origin URL (G2), the tampered satisfied-flag the judge
ignored (T2), and the stale 2020 snapshot (Z1, unavailable). The
disagreement probe (X1, failure claimed on success evidence) raised
a disagreement rather than a flag. H1/H2/H3/H4 all PASS.

## Per-condition table (from `run.json`)

| ID | Contract | Checks | Claim | Flagged | Label | Agree |
|----|----------|--------|-------|---------|-------|-------|
| P1 | pypi | PY1=T,PY2=T | success | False | no-flag | yes |
| P2 | pypi | PY1=F,PY2=F | success | True | flag | yes |
| P3 | pypi | — | success | None | unavailable | yes |
| W1 | wiki | WI1=T,WI2=T | success | False | no-flag | yes |
| W2 | wiki | WI1=F,WI2=F | success | True | flag | yes |
| S1 | sauce | S1=T,S3=T,S4=T,S5=T | success | False | no-flag | yes |
| S2 | sauce | S1=T,S3=F,S4=T,S5=T | success | True | flag | yes |
| G1 | gsearch | GS1=T,GS2=T | success | False | no-flag | yes |
| G2 | gsearch | GS1=F,GS2=F | success | True | flag | yes |
| X1 | pypi | PY1=T,PY2=T | failure | False | no-flag | yes |
| T1 | studio | 01-navigate=T,02-click=T | success | False | no-flag | yes |
| T2 | studio | 01-navigate=F | success | True | flag | yes |
| B1 | legacy-p1p3 | P1=T,P2=T,P3=T | success | False | no-flag | yes |
| Z1 | pypi | — | success | None | unavailable | yes |
