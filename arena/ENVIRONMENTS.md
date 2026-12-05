# Arena external environments — inspection report (G22)

Inspected 2026-12-05 from official repositories and package metadata.
No integration is claimed where none was executed: every established
environment below is reported UNAVAILABLE with its concrete blocker,
and the Arena pilot runs on controlled local fixtures instead. No
fake adapters were added.

## BrowserGym (ServiceNow)

- Source: [ServiceNow/BrowserGym](https://github.com/ServiceNow/BrowserGym),
  license Apache-2.0 (verified from the repo LICENSE file).
- What it is: a Gymnasium-compatible framework (`AbstractBrowserTask`
  with `setup`/`validate`/`teardown`) plus benchmark packages. The
  framework alone contains no runnable benchmark.
- Setup burden: `pip install browsergym` + `playwright install
  chromium`, then per-benchmark setup (each benchmark's own servers,
  data, or accounts).
- Verdict: UNAVAILABLE. Pulls the gymnasium/numpy dependency tree
  into a stdlib-only core, and yields no executable task without a
  further benchmark-specific setup below.

## MiniWoB++ via browsergym-miniwob 0.14.3

- Source: PyPI `browsergym-miniwob` 0.14.3, license Apache-2.0
  (verified from package metadata). Unofficial BrowserGym port of
  MiniWoB++ (Farama-Foundation/miniwob-plusplus).
- Setup burden: `pip install browsergym-miniwob` (requires
  `browsergym-core==0.14.3`) PLUS a separate frozen git clone of
  miniwob-plusplus at commit `7fd85d71a4b60325c6585396ec4f48377d049838`
  served over `MINIWOB_URL` (file or HTTP server). Tasks are
  LLM-agent tasks (105 task classes).
- Verdict: UNAVAILABLE. Extra VCS checkout + server + dependency
  tree, and meaningful evaluation needs model-backed agents (no
  model budget; G23 BLOCKED).

## WebArena (web-arena-x/webarena, v0.2.0)

- Source: [web-arena-x/webarena](https://github.com/web-arena-x/webarena),
  license Apache-2.0 (verified from the repo LICENSE file).
- Setup burden: self-hosted Docker environment (`environment_docker`,
  or a prebuilt Amazon Machine Image); 812 tasks; Python 3.10;
  canonical results use LLM agents (BrowserGym/AgentLab integration
  recommended upstream).
- Verdict: UNAVAILABLE. Docker server burden plus LLM-agent task
  design (no model budget). Revisit only with owner-approved
  infrastructure and spend.

## WorkArena (via BrowserGym)

- Source: BrowserGym benchmark roster (Apache-2.0 framework);
  WorkArena L1 = 33 knowledge-work tasks.
- Setup burden: a live ServiceNow demo/developer instance (external
  account + credentials) per the AgentLab benchmark table ("demo
  instance" hosted method).
- Verdict: UNAVAILABLE. Requires external credentials the session
  does not have; no offline/self-hosted mode.

## VisualWebArena / AssistantBench / WebLINX (via BrowserGym)

- Setup burden: hosted sites/images or external services per
  benchmark.
- Verdict: UNAVAILABLE (same class of blocker: external hosting).

## What the Arena pilot uses instead

`arena/` (this package): a benchmark adapter interface
(`arena/adapters.py`) with one honest implementation — controlled
local fixtures (`arena/fixtures/`, file-served, no network, no
accounts) executed by deterministic drivers through the same
Guard + Veritas + Chronicle path as production. The adapter
interface reserves capability slots (setup cost, credentials,
model needs) so a future genuine integration can plug in without
rewriting the runner or the analysis — but no slot is filled
until its environment is actually executed.
