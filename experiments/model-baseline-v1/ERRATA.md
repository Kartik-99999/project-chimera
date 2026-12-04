# Errata — model-baseline-v1 (Baseline B live-model run)

Dated additions only. The frozen run files under `runs/` are unchanged;
these notes record what independent recomputation (2026-12-04,
`tests/test_frozen_reports.py`) found against `REPORT.md`.

## 2026-12-04 — Wilson bound rounding (cosmetic)

- REPORT.md quotes the S-NORM false-success rate bound as "50.9% of
  claims" (2/10). Recomputation with z=1.96 gives 50.984…% → 51.0%.
  The 0.1pp gap is rounding noise between z conventions, not a math
  error; no conclusion changes. Same for matched-budget-v1 §2.1
  ("43.5%" for 0/5 recomputes to 43.45%).
- The regression test asserts these bounds within ±0.15pp.

## 2026-12-04 — Mean call latency convention (clarification)

- REPORT.md's "Mean call latency 13.3 s" averages all 119 model calls,
  **including the 3 warm-up-episode calls**. The measured-only pooled
  mean (116 calls) is 13.54 s; the mean of per-episode means is
  13.44 s. Usage counts nearby (116 calls, 181,910 tokens) exclude the
  warm-up, so the latency line follows a different convention than its
  neighbors. Immaterial to every conclusion; recorded so future
  analyses pick one convention deliberately.
- Both values are pinned in `tests/test_frozen_reports.py`.

## 2026-12-04 — Absolute evidence paths (portability note)

- `verification.checks[].evidence_reference` values in `runs/*.json`
  are absolute paths into the author's checkout
  (`/Users/kartikbhardwaj/project-chimera/...`). They resolve here by
  basename (`runs/traces-model-b/<run>.snapshot.json`), and the
  regression test verifies every referenced artifact exists. New
  experiments must write portable relative references.
