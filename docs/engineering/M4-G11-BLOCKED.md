# M4-G11 — Live-model evaluation: BLOCKED (no approval / creds / budget)

Date: 2026-12-12. Status: BLOCKED — the keyless path is fully
prepared; zero live trials were run and zero model performance
claims are made.

## What was built (all keyless, all tested)

- `experiments/live-model-v1/cost.py` — verified rate card +
  worst-case estimator + ceiling enforcement + fail-closed
  actual-spend tally from Baseline B usage sidecars.
- `experiments/live-model-v1/run_live.py` — approval-gated
  runner: requires an owner approval file AND `MODEL_API_KEY`
  in the environment; `--estimate-only` needs no key;
  `--execute` refuses without both. No `--api-key` flag, no
  model fallback, no ceiling override.
- `experiments/live-model-v1/PREREG.md` — frozen pilot (12
  episodes) + cohort (72-episode G10 mirror) protocol: pinned
  prompt/model, token budgets, stop conditions, secret and
  data handling, analysis plan.
- `experiments/live-model-v1/APPROVAL-TEMPLATE.json` — the
  exact owner action (template default quotes worst-case
  $1.51 against a $25 ceiling for the pilot).
- `tests/test_m4g11_live.py` — 25 tests: estimation math,
  ceiling overrun refusal, Contributor-tier refusal,
  approval validation (every required field, key-material
  rejection), key-absence refusal, missing-usage abort.
  Refusal/estimation tests only — never live trials.

## Verified pricing (multi-source, Dec 2026)

Muse Spark 1.3 Standard (Meta Model API): $1.25 input /
$0.15 cached input / $4.25 output per 1M tokens, 1M context.
Converged across models.dev/tokenstat listings and pricing
aggregators dated Nov–Dec 2026. Contributor tier ($0.10/$0.20)
is deliberately excluded (content-reuse terms). The owner must
still confirm rates against their account's live catalog at
approval time — the template requires the source + date.

## Precise owner action to unblock (all four, in writing)

1. Provider + model + spend ceiling + episode count.
2. `MODEL_API_KEY` (Standard tier) in the execution
   environment — never sent in chat.
3. Confirm the rate card against the live account catalog.
4. Confirm the PREREG data scope and stop conditions.

Then: fill `APPROVAL-TEMPLATE.json`, run `--estimate-only`
to check the quote, then `--execute`. The runner records the
approval sha, prompt/version, usage, and spend in meta.

## Blocked-audit evidence

- `MODEL_API_KEY` absent from the environment; no `.env` file
  (checked 2026-12-12, presence only, nothing displayed).
- `--execute` against the template approval refuses with the
  BLOCKED message (covered by
  `test_main_execute_refused_without_key`).
- No model output, usage record, or receipt exists anywhere in
  the tree from this goal — only the prepared path above.
