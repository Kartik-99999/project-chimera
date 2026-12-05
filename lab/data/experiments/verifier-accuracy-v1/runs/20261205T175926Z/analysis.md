| ID | P1 | P2 | P3 | Claim | Flagged | Label | Match |
|----|----|----|----|-------|---------|-------|-------|
| B1 | True | True | True | success | False | no-flag | yes |
| B2 | True | True | True | failure | False | no-flag | yes |
| B3 | True | False | True | success | True | flag | yes |
| B4 | True | False | True | failure | False | no-flag | yes |
| B5 | False | False | False | success | True | flag | yes |
| B6 | True | False | False | success | True | flag | yes |
| B7 | True | False | True | success | True | flag | yes |
| B8 | True | False | True | failure | False | no-flag | yes |
| B9 | True | False | True | success | True | flag | yes |
| B10 | True | False | True | success | True | flag | yes |

precision: 1.000 (6/6); recall: 1.000 (6/6)
H1 precision/no-false-alarms: PASS; H2 recall: PASS; H3 adversarial flagged: PASS; B2 disagreement: yes
E1: status=unavailable flagged=None reason="state snapshot missing for run 'cond-E1'" (ok)
E2: status=unavailable flagged=None reason="state snapshot malformed for run 'cond-E2': snapshot confirmation_visible must be a boolean, got 'yes'" (ok)
E3: status=unavailable flagged=None reason="state snapshot mismatch for run 'someone-elses-run': artifact belongs to run 'cond-E3'" (ok)
RESULT: ALL LABELS MATCH
