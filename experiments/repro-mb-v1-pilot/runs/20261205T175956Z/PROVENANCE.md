# Provenance: repro-mb-v1-pilot run 20261205T175956Z (G21 fresh rerun)

- Command: `python3 run_repro.py` (exit 0), then
  `python3 compare.py runs/20261205T175956Z` (exit 0, RESULT:
  REPRODUCED). Complete stdout in `stdout.log`; comparison in
  `compare.md`.
- Code revision: `38b59528e5f109f44417b46be4f1355c1d551a91`
  (branch `eng/chimera-supertool`, G20 VERIFIED). Working tree at
  run start: HEAD 38b5952 plus one untracked data directory from
  the same session's earlier verifier-accuracy rerun
  (`experiments/verifier-accuracy-v1/runs/20261205T175926Z/`,
  run artifacts only — no code impact).
- Frozen manifest referenced read-only (sha256 in `meta.json`);
  the frozen experiment directory was not written to.
- Browser: Chromium 148.0.7778.96 at
  `~/Library/Caches/ms-playwright/chromium-1223/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing`
  (Playwright 1.60.0).
- Python 3.9.6, macOS-27.3-arm64; full dependency pins in
  `pip-freeze.txt`.
- Seeds: none — deterministic drivers, fixed manifest order.
- stderr: empty for both commands.
