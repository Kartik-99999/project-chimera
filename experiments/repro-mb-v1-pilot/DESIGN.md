# Pilot reproduction — design (frozen before running)

**Question:** do the frozen matched-budget pilot results reproduce
with the current code on this machine?

**Method:** re-run the exact frozen pilot manifest
(`../matched-budget-v1/manifest-mb-v1-pilot.json`, referenced
read-only, never copied or edited) for all 5 arms via the stock
`run_manifest` entry point, into a fresh timestamped directory
under this experiment's `runs/`. No code is modified for the
reproduction; the current checkout (revision recorded) is what is
being tested.

**Comparison (by `compare.py`):** per-episode
`(agent_terminal_status, verification.status, all_satisfied)` for
the 2 measured trials of each arm, frozen vs reproduced.

**Success criterion:** all 10 measured episodes match. Any mismatch
is reported as a finding with the trace artifacts, not hidden or
re-run until green. Known fragility, stated upfront: replay-2500
sits 400 ms above the 2100 ms fault delay, so a slow machine can
flip it — a mismatch there measures margin fragility, and the
environment block (browser build, platform, revision) is recorded
for exactly that diagnosis.

**Scope honesty:** this reproduces the deterministic drivers
(Chimera + Baseline A replays) only — no model involved. A match
shows the pipeline still produces the pilot's outcomes; it does
not re-validate the historical live-model run.
