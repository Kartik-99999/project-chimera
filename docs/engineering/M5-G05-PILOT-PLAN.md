# M5-G05 — Live-model pilot plan: BLOCKED (no approval / creds)

Date: 2026-12-12. Status: BLOCKED — the pilot is fully planned
and keyless-verified; zero live calls were made and zero spend
incurred.

## 1. M4-G11 prep recheck (all intact on the current tree)

- `experiments/live-model-v1/{cost.py,run_live.py,PREREG.md,
  APPROVAL-TEMPLATE.json}` all present.
- `tests/test_m4g11_live.py`: 25/25 pass (`pytest`, 2026-12-12).
- `--estimate-only` against the template approval, just now:
  12 episodes, model `muse-spark-1.3`, worst-case quote
  **$1.512** ($0.126/episode) against a **$25.00** ceiling.
  No key required, no network touched.
- `M4-G11-BLOCKED.md` (frozen M4 record) still accurate.

## 2. Credentials recheck (presence only, nothing displayed)

- `MODEL_API_KEY`: unset in the environment (2026-12-12).
- Project `.env`: absent; `.env` is git-ignored.
- No other provider keys set either. No secret material was
  read, printed, or transmitted at any point.

## 3. Authoritative provider confirmation (new in M5)

M4 sourced the rate card from aggregators. M5 confirms it
first-party (fetched 2026-12-12):

- Provider: Meta Model API. Endpoint base `https://api.meta.ai/v1`
  (Chat Completions protocol) — source: `dev.meta.ai/docs`.
- Model: `muse-spark-1.3` (matches the `CHIMERA_MODEL` default)
  — source: `dev.meta.ai/models/muse-spark`.
- Rate card (Standard, per 1M tokens): $1.25 input / $0.15 cached
  input / $4.25 output; 1M context — source: `dev.meta.ai/docs/
  pricing-rate-limits` and the model page. Matches `cost.py`'s
  pinned `RATE_CARD` exactly.
- Rate limits: 3,000 RPM / 4,000,000 TPM, per team — source:
  same pricing page. The 12-episode pilot is orders of magnitude
  under both.
- Contributor tier ($0.10/$0.20) remains deliberately excluded
  (content-reuse terms); the runner refuses Contributor model IDs.

The owner must still confirm rates against their account's live
catalog at approval time (the template requires source + date).

## 4. Bounded pilot plan (unchanged from frozen PREREG)

- 12 episodes, pinned prompt/model/token budgets, stop after
  12 episodes / projected ceiling breach / 3 consecutive
  model-unreachable episodes / any safety violation. Never raise
  the ceiling or switch models mid-run.
- Cohort (72-episode G10 mirror) stays frozen for a later phase;
  it is NOT approved by this plan.
- Analysis: usage sidecars + deterministic verifier verdicts;
  spend tallied fail-closed from reported usage.

## 5. Precise owner action to unblock (all four, in writing)

1. Provider + model + spend ceiling + episode count.
2. `MODEL_API_KEY` (Standard tier) in the execution
   environment — never sent in chat.
3. Confirm the rate card against the live account catalog.
4. Confirm the PREREG data scope and stop conditions.

Then: fill `APPROVAL-TEMPLATE.json`, re-run `--estimate-only`,
then `--execute`. The runner records approval sha,
prompt/version, usage, and spend in run meta.

## 6. Blocked-audit evidence

- Key absent + no `.env` (§2); `--execute` refuses without both
  approval and key (covered by
  `test_main_execute_refused_without_key`).
- Zero live calls, zero spend, zero model output anywhere in the
  tree from this goal — only this plan and the M4-prepared path.
