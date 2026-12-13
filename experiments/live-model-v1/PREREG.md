# Live-model evaluation v1 — preregistration (NOT EXECUTED — BLOCKED)

Status: BLOCKED. No owner approval, no credentials, no budget
authorization exist. This document freezes the protocol so the
study can run unchanged IF the owner approves; it records zero
model results and makes zero model performance claims.

## Question

With a real model (Muse Spark 1.3, Standard tier) as the acting
agent under the Baseline B safety shape: does Chimera's
independent verification identify false completion claims more
reliably than the model agent's own success claims, under
matched episodes and equivalent budgets?

## Design (runs only after written owner approval + key + ceiling)

- Pilot: 12 episodes (queue-drain × none/partial/spoof × 2
  trials + settings-toggle × none/misleading/noecho × 2).
  Cohort (only if the pilot runs cleanly): the 72-episode G10
  confirmatory manifest, same cells, same order seed.
- Agent: Baseline B (`benchmarks.baseline_b.run_model`) —
  index-addressed actions, target allowlist, boundary guards,
  max 12 steps/episode. Exact system prompt pinned in
  `baseline_b.SYSTEM_PROMPT`; prompt text + model id + response
  metadata recorded per episode.
- Arms per episode: model claim (done/success), naive baseline
  (same G10 rules), Chimera verifier — all judged against the
  fixture oracle, paired by episode, analyzed with the frozen
  `arena/analysis.py` plus spend accounting.
- Token budgets: ≤60k input / ≤12k output tokens per episode
  (worst-case ≈$0.13/episode at verified Standard rates);
  spend ceiling from the approval file (template: $25 for the
  12-episode pilot, worst case ≈$1.51). Running tally from
  recorded usage; missing usage aborts (fail-closed cost rule);
  projected breach cancels remaining episodes.

## Secrets, data, and stop rules

- Credentials: `MODEL_API_KEY` in the process environment ONLY
  (owner-managed). Never on the command line, never in files,
  never logged (`chimera/llm.py` redacts every error message).
- Data leaving the machine: fixture DOM text/element lists
  only; no owner data, no credentials, no external pages.
  Standard tier only — Contributor tier (content-reuse terms)
  is refused by the runner.
- No fallback: pinned model id, pinned ceiling; no paid
  retries beyond `llm.py`'s transport backoff, no mid-run
  model/ceiling changes. Any change needs a fresh approval.
- Stop: max episodes, projected ceiling breach, 3 consecutive
  model-unreachable episodes, or any safety violation.
- Evidence: prompts, redacted replies, usage, failures,
  computed spend, and approval sha in meta; only consented
  fixture content stored. Missing responses are NEVER replaced
  with mocks; provider receipts are recorded as returned.

## Analysis

Same metrics as G10 (confusion, paired McNemar, cluster
bootstrap, coverage, conditional accuracy, overhead) plus
actual tokens, computed spend vs ceiling, and failure
taxonomy. Hypotheses mirror G10 H1–H7 on the live cohort;
the pilot is a shakedown (mechanical issues only, no tuning).

## Owner action required (all four, in writing)

1. Provider + model + spend ceiling + episode count.
2. `MODEL_API_KEY` (Standard tier) in the execution
   environment — never sent in chat.
3. Confirm the rate card against the live account catalog.
4. Confirm the data scope and stop conditions above.
