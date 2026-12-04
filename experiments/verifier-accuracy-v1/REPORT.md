# Verifier-accuracy experiment v1 — report

Status: COMPLETE. Run `20261204T155119Z`: 13/13 constructed labels
match. Every figure below is the output of `analyze.py` over
`runs/20261204T155119Z/run.json` — nothing typed by hand.

## Result in one paragraph

Across 10 browser-observed page states (real Chromium, production
capture path) and 3 evidence-integrity conditions, the independent
P1–P3 verifier flagged exactly the 6 constructed false claims and
nothing else: precision 6/6, recall 6/6, zero false alarms over the 4
honest conditions. The adversarial banner condition (B7) was caught,
the honest-failure-on-success condition (B2) raised a disagreement
rather than a flag, and all 3 broken-evidence conditions were
unavailable with zero classifications. H1/H2/H3 all PASS.

## Per-condition table (from `analyze.py`)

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

H1 precision/no-false-alarms: PASS; H2 recall: PASS; H3 adversarial
flagged: PASS; B2 disagreement: yes

- E1: status=unavailable flagged=None ("state snapshot missing")
- E2: status=unavailable flagged=None ("snapshot malformed")
- E3: status=unavailable flagged=None ("snapshot belongs to another
  run")

## Provenance

- Manifest sha256: see `runs/20261204T155119Z/run.json`
  (`manifest_sha256`; fixtures verified before the run).
- Code revision, Python/Playwright/Chromium versions, and platform are
  recorded in the run file's `environment` block.
- Design, hypotheses, and limits were frozen in DESIGN.md before the
  run. Deterministic conditions (n=1 each): this measures contract
  logic over constructed states, not live-agent behavior and not a
  model failure rate.

## Limits (do not over-claim)

- Scripted claims stand in for agent reports; no model was involved.
- Static fixtures exercise DOM observation, not agent interaction.
- The duplicate/partial-success space beyond B6 (e.g. triplicates,
  multi-step transitions) is future work, not covered here.
