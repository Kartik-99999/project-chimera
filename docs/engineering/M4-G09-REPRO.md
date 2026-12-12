# M4-G09 — Browser research reproduction note

Date: 2026-12-12. Analyst: Muse Code (machine; independent re-analysis,
not a certification). Base commit: `2bfe6e8`.

## Scope

- Recompute verifier-accuracy-v1, matched-budget-v1, and arena-pilot-v1
  metrics from raw episodes via SEPARATE analysis paths (stdlib-only
  scripts that never import the experiments' own `analyze.py`).
- Execute fresh verifier-accuracy + matched-budget pilot runs; record
  full provenance.
- Genuine disk replay of a relocated bundle in a fresh process.
- Evaluate the Arena pilot against independent ground truth (oracle
  state, never verifier labels); assess scripted-vs-live framing.

## Independent recomputation

Scripts (kept OUTSIDE the experiment trees to keep the analysis
path separate; committed under `docs/engineering/m4g09-recompute/`
as the review-requested durable evidence — sha256:
verifier `a92fd072…`, mb `a2201950…`, arena `1dd9ebb9…`):

- `/tmp/m4g09_recompute_verifier.py` — 22/22 PASS. Manifest hash,
  13 labels, precision 6/6, recall 6/6, zero false alarms, H1/H2/H3,
  B2 disagreement, integrity leg, all 10 P1–P3 rows byte-match
  REPORT.md.
- `/tmp/m4g09_recompute_mb.py` — all PASS. 5 arms × 21 episodes with
  exactly 1 `warmup:` trial each; 4×5 outcome table matches REPORT
  §2.1 cell-for-cell; paired 10/10/0/0; McNemar exact p = 1.0;
  zero safety violations; RESULTS.json paired + mcnemar match.
- `/tmp/m4g09_recompute_arena.py` — all PASS. TP=12 FP=0 FN=0 TN=24
  against the ORACLE; self-report 24/36; McNemar b=12 c=0
  p=0.0005; Wilson CIs match; denials = 3; latency 161/249/5215;
  per-task 12/9/9/6 with 3/3/3/3 flags.

Warm-up rule note: matched-budget warm-ups are marked by the
`trial_id` prefix `warmup:`, not by a flag field — the recompute
implements the same rule independently (`analyze.py:46`
corroborates the convention).

## Fresh runs (this goal, new artifacts only)

1. Verifier-accuracy, full 13 conditions, real Chromium:
   `experiments/verifier-accuracy-v1/runs/20261212T130525Z/`
   → `analyze.py` over it: ALL LABELS MATCH (6/6, 6/6, H1–H3
   PASS, B2 disagreement, E1–E3 unavailable). Provenance in the
   run file: code_revision `2bfe6e8`, python 3.9.6,
   macOS-27.3-arm64, playwright 1.60.0, chromium 148.0.7778.96.
2. Matched-budget pilot, all 5 arms, executed into a CLEAN COPY
   (`/tmp/m4g09-mb`, frozen `runs/` untouched — the runner
   refuses overwrites): chimera 2/2, replay-100 0/2,
   replay-1000 0/2, replay-2500 2/2, replay-5000 2/2 —
   identical to the frozen pilot and consistent with the frozen
   main table at pilot scale. Raw outputs preserved at
   `/tmp/m4g09-mb/runs/`.

## Genuine relocated disk replay

- Built a verifying `sauce` bundle at `/tmp/m4g09-b2`
  (pre-move verdict `verified`, all_satisfied True).
- Moved it to `/tmp/m4g09-b2-reloc`, DELETED the original.
- Fresh process, cwd `/tmp` (no in-memory original):
  `PYTHONPATH=<repo> python -m chimera.cli replay
  /tmp/m4g09-b2-reloc --run-id r` → `verified`,
  all_satisfied true, checks S1/S3/S4/S5 satisfied, exit 0.
- Negative control: tampered snapshot copy → `unavailable`
  ("artifact 'snapshot' size mismatch"), exit 0.

## Arena pilot evaluation

Ground truth = oracle state evidence (independent of verifier
labels). All REPORT.md figures recomputed exactly (see above).
Paired McNemar b=12/c=0/p=0.0005 confirmed; the report's own
caveat (pooled across heterogeneous conditions) is appropriate.
Framing check: REPORT/DESIGN state "scripted deterministic
agents, not models" with a Limits section — no equation of
constructed cases with live model trials. No deviations, no
missing runs (36/36 judged).

## Errata (dated; frozen files NOT edited)

- **E1 (2026-12-12, cosmetic):** matched-budget REPORT.md §2.1
  prints the 0/5 Wilson interval as [0.0%, 43.5%]. The stored
  interval [0.0, 0.4345] is correct; the exact one-decimal
  percentage is 43.4% (0.43449149…×100). The printed 43.5% is a
  double-rounding artifact (rounding the already-rounded 0.4345).
  No analysis change needed; REPORT.md left frozen per policy.

## Frozen-evidence integrity

`git status` after all G09 work: the ONLY experiment-tree change
is the new untracked run dir
`experiments/verifier-accuracy-v1/runs/20261212T130525Z/`
(which will be committed as the fresh-run artifact). Zero
modifications to any frozen run, manifest, report, or figure.

## Limits

- Recomputation confirms internal consistency (raw → figures),
  not external validity: constructed states, scripted drivers,
  n=5 cells. No field-accuracy claims follow (none are made).
- Fresh pilot runs re-execute S-SLOW only (15 episodes); the
  full 105-execution main was NOT re-run (cost); its raw
  episodes recompute exactly instead.
- Review advisory (addressed): recompute scripts were /tmp-only;
  they are now committed under `docs/engineering/m4g09-recompute/`
  with hashes recorded above. Raw /tmp fresh-pilot outputs
  (`/tmp/m4g09-mb/runs/`) remain outside the repo; the fresh
  verifier run IS committed as `runs/20261212T130525Z/`.
