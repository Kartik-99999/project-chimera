# Provenance: verifier-accuracy-v1 run 20261205T175926Z (G21 fresh rerun)

- Command: `python3 run_experiment.py` (exit 0), then
  `python3 analyze.py runs/20261205T175926Z/run.json` (exit 0).
  Complete stdout in `stdout.log`; analyzer output in `analysis.md`.
- Code revision: `38b59528e5f109f44417b46be4f1355c1d551a91`
  (branch `eng/chimera-supertool`, G20 VERIFIED). Working tree
  clean at run start (`git status --short` empty).
- Manifest: `manifest.json` sha256 `f9f43cdb50a45228…` — matches
  `manifest_sha256` in `run.json`; fixtures verified before the run.
- Browser: Chromium 148.0.7778.96 at
  `~/Library/Caches/ms-playwright/chromium-1223/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing`
  (headless via Playwright 1.60.0).
- Python 3.9.6, macOS-27.3-arm64; full dependency pins in
  `pip-freeze.txt`.
- Seeds: none — deterministic conditions, no randomness (per DESIGN.md).
- stderr: empty for both commands.
