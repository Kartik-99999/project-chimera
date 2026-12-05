# Contracts-accuracy experiment v5 — design (frozen before running)

Fifth leg. v1–v4 proved judges flag false claims; v5 proves the
OFFLINE verdict recomputation (G05 evidence bundles) agrees with
live judging. Method differs from v1, so v5 ships its own runner:

- For each condition: judge live through `judge_contract`
  (registry contracts) or `verify_postconditions` (legacy P1–P3).
- Freeze the exact judged inputs into an evidence bundle
  (`snapshot.json`, `stages.json`, `expected.json` + digests).
- MOVE the bundle to a separate directory (relocatability).
- Re-verify in a FRESH SUBPROCESS
  (`python -m benchmarks.bundles verify`) — no shared memory.
- Compare full verdicts: status, aggregate, per-check outcomes.

## Hypotheses

- H1 (agreement): live/bundle verdicts agree on all 14 conditions.
- H2 (flags): all 5 should-flag conditions flagged, zero false alarms.
- H3: the 2 empty/stale-evidence conditions unavailable, zero classified.
- H4 (independence): T2's tampered satisfied-flag is ignored — the
  failing observation decides.

Disagreement probe: X1 (failure claim on success evidence).

## Conditions (`manifest.json`, inline evidence)

| ID | Contract | Evidence | Claim | Label |
|----|----------|----------|-------|-------|
| P1 | pypi | matching package | success | no-flag |
| P2 | pypi | wrong package name | success | **flag** |
| P3 | pypi | no stages, no snapshot | success | unavailable |
| W1 | wiki | article + summary | success | no-flag |
| W2 | wiki | empty results | success | **flag** |
| S1 | sauce | full successful order | success | no-flag |
| S2 | sauce | wrong cart item | success | **flag** |
| G1 | gsearch | served results | success | no-flag |
| G2 | gsearch | wrong-origin URL | success | **flag** |
| X1 | pypi | matching package | failure | no-flag (+disagreement) |
| T1 | studio | structured passing steps | success | no-flag |
| T2 | studio | flag says pass, observation fails | success | **flag** |
| B1 | legacy-p1p3 | confirmation + item | success | no-flag |
| Z1 | pypi | stale snapshot (2020) | success | unavailable |
