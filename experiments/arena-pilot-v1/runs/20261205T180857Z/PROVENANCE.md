# Provenance: arena-pilot-v1 run 20261205T180857Z (G22)

- Command: `python3 run_pilot.py` (exit 0). Complete stdout in
  `stdout.log` (stderr empty).
- Code revision: HEAD at run start (recorded in `meta.json`).
  Working tree at run start: the arena package + preregistration
  (uncommitted new files); no modifications to existing code.
- Manifest: `manifest.json` (12 cells × 3 trials = 36 episodes);
  sha256 recorded in `meta.json` and `run.json`.
- Browser: real Chromium via Playwright (build in `meta.json`);
  fresh browser + NetGuard file-policy context per episode.
- Seeds: none — deterministic agents, fixed manifest order.
- Analysis: `arena/analysis.py` over `run.json` alone. The first
  analysis pass contained a confusion-matrix bug (honest failures
  coded as false negatives); its output is preserved verbatim in
  `analysis-superseded.md`. The corrected output is `analysis.md`.
  See REPORT.md "Analysis correction" for the before/after account.
