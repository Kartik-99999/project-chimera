# Contracts-accuracy experiment v4 — design (frozen before running)

Fourth leg (same method as v1 — see v1 DESIGN.md for method, metrics,
limits). Covers the search-task category: `gsearch` (GS1–GS2) and
`so` (SO1–SO2, including its diagnosed bot-gate failure).

## Hypotheses (same bars)

- H1 (precision): all flags on should-flag (4/4), zero false alarms.
- H2 (recall): all 4 should-flag conditions flagged.
- H3: the 2 empty-evidence conditions unavailable, zero classified.
- H4: replay/live agreement on all 9 conditions.

Disagreement probe: Q5 (failure claim on success evidence).

## Conditions (`manifest.json`, inline evidence)

gsearch (expected: query):

| ID | Evidence | Claim | Label |
|----|----------|-------|-------|
| Q1 | results + repo titles | success | no-flag |
| Q2 | zero results | success | **flag** |
| Q3 | served, titles missing | success | **flag** (partial) |
| Q4 | no stages, no snapshot | success | unavailable |
| Q5 | results + repo titles | failure | no-flag (+disagreement) |

so (expected: query):

| ID | Evidence | Claim | Label |
|----|----------|-------|-------|
| O1 | results + question titles | success | no-flag |
| O2 | bot gate diagnosed | success | **flag** |
| O3 | zero results | success | **flag** |
| O4 | no stages, no snapshot | success | unavailable |

## Reproducibility

Runner/analyzer shared with v1 (same pattern as v2/v3). Run file
layout, hashing, and REPORT conventions identical.
