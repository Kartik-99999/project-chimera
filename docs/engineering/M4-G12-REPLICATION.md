# M4-G12 — External replication instructions (one experiment)

Repeat the G10 dev-pilot loop without trusting the original
builder: fresh clone, fresh browser, independent analysis, and
a separate-path recompute. Fully keyless; ~3 minutes on a
laptop. No account, no credentials, no network beyond the
initial clone and package install.

## 0. Prerequisites

- git, Python 3.9+, Node (for Playwright's browser fetch only).
- This repo at `eng/chimera-release-assurance` (or any commit
  containing `experiments/verifier-benchmark-v1/`).

## 1. Clone and install (reviewer-observed)

```sh
git clone https://github.com/Kartik-99999/project-chimera
cd project-chimera
git checkout eng/chimera-release-assurance
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/python -m playwright install chromium --only-shell
```

## 2. Verify the frozen inputs (trust nothing)

```sh
# Manifests regenerate byte-identically from committed seeds:
.venv/bin/python experiments/verifier-benchmark-v1/make_manifests.py --check
# Prereg predates every measurement (inspect the ORDER yourself —
# all same-day commits, so the sequence below, oldest last, is the
# evidence, not the dates):
git log --format='%h %ad %s' --date=short -- experiments/verifier-benchmark-v1/ | tail -3
```

## 3. Execute the 42-episode dev pilot (fresh run, your machine)

```sh
.venv/bin/python experiments/verifier-benchmark-v1/run_benchmark.py \
  experiments/verifier-benchmark-v1/manifest-dev.json
# → runs/dev/<your-stamp>/run.json (42 episodes, fresh Chromium per cell)
```

The runner refuses hash-mismatched manifests and records its
own code revision + browser build in `meta.json`.

## 4. Analyze with the frozen analyzer

```sh
.venv/bin/python arena/analysis.py runs/dev/<your-stamp>/run.json
```

Expected shape (exact timings vary): 42/42 judged, verifier
TP=12 FP=0 FN=0, baseline fooled on all 12 false claims,
6 policy denials. Any deviation in JUDGMENTS (not timings) is
a finding — report it; do not re-run to make it match.

## 5. Recompute via the separate path

```sh
.venv/bin/python docs/engineering/m4g10-recompute/m4g10_recompute.py .
```

This stdlib-only script never imports `arena/analysis.py` yet
must agree on every figure (26/26 PASS on the reference run).
Point it at your run by editing the run path, or re-derive the
confusion counts by hand from `run.json` — the file is plain
JSON with `claim`/`evidence`/`oracle`/`flagged` per episode.

## 6. What this proves (and does not)

- Proves: the harness executes real browser cells, the oracle
  labels independently of the verifier, and the figures follow
  from the raw episodes through two independent code paths.
- Does not prove: live-model behavior, field accuracy, or
  generality beyond constructed fixtures (see REPORT §5 —
  machine review remains machine review).
