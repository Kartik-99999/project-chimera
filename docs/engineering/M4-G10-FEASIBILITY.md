# M4-G10 — Established-benchmark integration feasibility

Date: 2026-12-12. Analyst: Muse Code (machine). Re-evaluation
from current official sources (prior: G22, 2026-12-05).

## Verdict

No bounded integration implemented. License is compatible
everywhere (Apache-2.0); the blockers are infrastructure,
model budget, and evaluation mismatch. No fake adapter created;
no leaderboard equivalence implied. The G10 question (does
independent verification beat self-report?) needs an
oracle-instrumented fixture design, which the external suites do
not provide — they measure agent task success, not verification
quality.

## MiniWoB++ via browsergym-miniwob (closest, still blocked)

- Current official metadata (PyPI JSON API, 2026-12-12):
  latest `0.14.3`, Apache-2.0, requires
  `browsergym-core==0.14.3`. Setup still requires a frozen
  `miniwob-plusplus` clone at `7fd85d7` plus `MINIWOB_URL`
  (file:// or HTTP server). Unchanged since G22.
- Blockers: (1) pulls the gymnasium/numpy dependency tree into
  a stdlib-only core; (2) extra VCS checkout + server/env
  wiring for reproducibility; (3) tasks are LLM-agent tasks
  (100+ open-ended micro-tasks) — keyless scripted drivers
  cannot meaningfully attempt them, and hand-writing scripted
  solvers for a subset would test solver-writing, not
  verification, while inviting leaderboard misreading. A
  "bounded integration" here would be state without signal.

## WebArena (blocked)

- Current roster (AgentLab benchmark table, 2026): 812 tasks,
  Docker self-hosted environment, manual reset, canonical
  results via LLM agents (BrowserGym/AgentLab upstream).
- Blockers: Docker server burden + LLM-agent task design with
  no model budget (G11 BLOCKED unless owner authorizes).

## WorkArena (blocked)

- Current roster: L1 33 (+L2/L3 341 each) tasks on a live
  ServiceNow demo/developer instance with Playwright oracles.
- Blocker: requires external ServiceNow instance + credentials;
  no offline/self-hosted mode; none available to this session.

## What would unblock a genuine integration

Owner-approved model budget (G11) + infrastructure for at least
one suite + a preregistered verifier-vs-self-report protocol on
that suite's tasks (whose oracles would need independent
verification instrumentation beyond stock task reward). Until
then the local oracle-instrumented fixtures remain the honest
instrument, and the adapter slots in `arena/adapters.py` stay
visibly unfilled.
