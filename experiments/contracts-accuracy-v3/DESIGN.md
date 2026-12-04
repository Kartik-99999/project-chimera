# Contracts-accuracy experiment v3 — design (frozen before running)

Third leg (same method as v1 — see v1 DESIGN.md for method, metrics,
limits). Covers `bbc` (BB1–BB2) and `github` (GH1–GH2).

## Hypotheses (same bars)

- H1 (precision): all flags on should-flag (4/4), zero false alarms.
- H2 (recall): all 4 should-flag conditions flagged.
- H3: the 2 empty-evidence conditions unavailable, zero classified.
- H4: replay/live agreement on all 9 conditions.

Disagreement probe: B5 (failure claim on success evidence).

## Conditions (`manifest.json`, inline evidence)

bbc (expected: section):

| ID | Evidence | Claim | Label |
|----|----------|-------|-------|
| B1 | news section + headlines | success | no-flag |
| B2 | business page, wanted news | success | **flag** |
| B3 | section served, zero headlines | success | **flag** (partial) |
| B4 | no stages, no snapshot | success | unavailable |
| B5 | news section + headlines | failure | no-flag (+disagreement) |

github (expected: username):

| ID | Evidence | Claim | Label |
|----|----------|-------|-------|
| G1 | handle match + display name | success | no-flag |
| G2 | handle mismatch | success | **flag** |
| G3 | handle match, name missing | success | **flag** (partial) |
| G4 | no stages, no snapshot | success | unavailable |

## Reproducibility

Runner/analyzer shared with v1 (same pattern as v2). Run file
layout, hashing, and REPORT conventions identical.
