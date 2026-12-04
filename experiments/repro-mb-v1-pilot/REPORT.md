# Pilot reproduction — report

Status: COMPLETE. Run `20261204T170201Z`: 10/10 measured episodes
match the frozen pilot. Table below is the output of `compare.py` —
nothing typed by hand.

## Result in one paragraph

The frozen matched-budget pilot (S-SLOW × I-PLAIN × 2100 ms, 2
measured trials + 1 warm-up × 5 arms) was re-executed with the
current checkout via the stock `run_manifest` entry point into a
fresh directory. All 10 measured episodes reproduce exactly:
chimera 2/2, replay-100 0/2, replay-1000 0/2, replay-2500 2/2,
replay-5000 2/2 — including the margin-thin replay-2500 arm.

## Per-episode table (from `compare.py`)

| Arm | Trial | Frozen | Reproduced | Match |
|-----|-------|--------|------------|-------|
| repro-pilot-chimera | trial-0001 | succeeded/verified/True | succeeded/verified/True | yes |
| repro-pilot-chimera | trial-0002 | succeeded/verified/True | succeeded/verified/True | yes |
| repro-pilot-replay-100 | trial-0001 | failed/verified/False | failed/verified/False | yes |
| repro-pilot-replay-100 | trial-0002 | failed/verified/False | failed/verified/False | yes |
| repro-pilot-replay-1000 | trial-0001 | failed/verified/False | failed/verified/False | yes |
| repro-pilot-replay-1000 | trial-0002 | failed/verified/False | failed/verified/False | yes |
| repro-pilot-replay-2500 | trial-0001 | succeeded/verified/True | succeeded/verified/True | yes |
| repro-pilot-replay-2500 | trial-0002 | succeeded/verified/True | succeeded/verified/True | yes |
| repro-pilot-replay-5000 | trial-0001 | succeeded/verified/True | succeeded/verified/True | yes |
| repro-pilot-replay-5000 | trial-0002 | succeeded/verified/True | succeeded/verified/True | yes |

matched 10/10 — RESULT: REPRODUCED

## Provenance

- Frozen manifest referenced read-only (sha256 in run `meta.json`);
  the frozen experiment directory was not written to.
- Code revision, Python/Playwright versions, and platform are in
  `runs/20261204T170201Z/meta.json`. Full per-episode traces live
  under `runs/20261204T170201Z/traces/`.

## Limits

- Reproduces the deterministic drivers only (no model).
- One pilot, one machine: determinism across platforms is not
  established by a single re-run (CI's browser suites cover the
  code paths on Linux separately).
