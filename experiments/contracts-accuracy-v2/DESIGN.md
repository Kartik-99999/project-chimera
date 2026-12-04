# Contracts-accuracy experiment v2 — design (frozen before running)

Second leg of contracts-accuracy-v1 (same method, new contracts —
see v1 DESIGN.md for the full method, metrics, and limits, which
apply unchanged). This leg covers `crates` (CR1–CR2) and `steam`
(ST1–ST2) with constructed stage evidence and scripted claims.

## Hypotheses (same bars as v1)

- H1 (precision): all flags on should-flag, zero false alarms (4/4).
- H2 (recall): all 4 should-flag conditions flagged.
- H3: the 2 empty-evidence conditions unavailable, zero classified.
- H4: replay/live agreement on all 9 conditions.

Disagreement probe: C5 (failure claim on success evidence).

## Conditions (`manifest.json`, inline evidence)

crates (expected: crate):

| ID | Evidence | Claim | Label |
|----|----------|-------|-------|
| C1 | exact name + version + long summary | success | no-flag |
| C2 | missing crate flag | success | **flag** |
| C3 | wrong crate name | success | **flag** |
| C4 | version/summary absent | success | **flag** (CR2) |
| C5 | exact success evidence | failure | no-flag (+disagreement) |

steam (expected: query, pick=1):

| ID | Evidence | Claim | Label |
|----|----------|-------|-------|
| T1 | picked game + exact name + price | success | no-flag |
| T2 | price missing | success | **flag** (ST2) |
| T3 | game name mismatch | success | **flag** (ST2) |
| T4 | no stages, no snapshot | success | unavailable |

(C4's crate stage carries the name but no version/summary, so CR1
holds and CR2 fails — a partial-success probe. The v1 E-leg pattern
for empty evidence is represented here by T4; C-conditions all carry
evidence except none — C4 is decisive, not empty.)

## Reproducibility

`run_experiment.py` reuses v1's runner (`main(exp_dir)`); analysis
reuses v1's `analyze.py` (S2-conditional since this leg). Run file
layout, hashing, and REPORT conventions identical to v1.
