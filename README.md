# Project Chimera

**Muse Spark proposes. Chimera proves.**

Chimera is a local-first AI-agent supertool: it runs browser and
coding tasks, then hands the verdict to a deterministic,
**model-free referee** — an independent verifier that re-reads
state from snapshots the harness captured itself, an action
observer that checks every step against an allowlist, and a
sealed evidence bundle (trace, snapshot, action log) for every
run. When an agent claims a success that never happened, Chimera
counts it as a **false success**. No model is ever used in
verification.

Everything below runs **without an API key**. Model features
(Baseline B web agent) need `MODEL_API_KEY`; live-model
evaluation is currently BLOCKED pending owner approval, and the
keyless product is fully useful without it.

## Quickstart (no key, ~5 minutes)

Prerequisites: CPython 3.9–3.12 (3.11+ recommended;
3.9 is upstream-EOL — see `docs/RELEASE.md`), `git`, network
for the one-time installs.

```sh
git clone https://github.com/Kartik-99999/project-chimera
cd project-chimera
git checkout eng/chimera-release-assurance
python3 -m venv .venv && .venv/bin/pip install . ".[dev]"
.venv/bin/python -m playwright install chromium
.venv/bin/chimera doctor
```

Flagship demo — seven claim scenarios, all verified (no server,
no browser):

```sh
.venv/bin/chimera codecheck --demo
# demo: all seven scenarios behaved as specified
```

Browser task through the server:

```sh
.venv/bin/chimera serve --port 8130 &
.venv/bin/chimera run --workflow create-project --driver chimera \
  --param project_name=Quickstart --param scenario=normal
# prints JSON with an id and a verified-success verdict
.venv/bin/chimera inspect <id>
```

Open `http://127.0.0.1:8130/workbench/` for the same run with
its timeline, evidence graph, and receipt. Full walkthrough
(with the code-claim slice): [`docs/QUICKSTART.md`](docs/QUICKSTART.md).

Uninstall / update: no in-place upgrade is supported. Remove
the venv and state, then reinstall from a fresh clone:

```sh
.venv/bin/pip uninstall -y chimera  # removes the package only
rm -rf .venv                        # removes the environment
```

Runtime state (`data/` inside the checkout) is never touched
by uninstall; a fresh clone starts clean.

## Architecture

```
agent proposes ──► Guard allows/denies ──► executor runs ──► observer records
                                                                    │
snapshot captured ──► independent verifier judges ──► sealed bundle + verdict
```

- **Guard** (`guard/`): every consequential action is
  authorized before execution; denials are recorded, never
  silent.
- **Executors** (`chimera/`, `workbench/`): deterministic
  browser drivers, Studio flows, schedules, bounded recovery
  (retry/compensate/rollback/manual).
- **Veritas** (`veritas/`): contract judgments with replayable
  evidence; `chimera verify` judges any contract offline.
- **Evidence** (`benchmarks/`, `recovery/`, `lab/`): bundles,
  receipts, Chronicle retention, claim ledger.
- **Interfaces**: CLI (`chimera`), loopback HTTP API
  (`docs/openapi.json`), Python SDK (`chimera/sdk.py`), and a
  narrow read-only MCP server (`python -m mcp.server`, stdio).

## Module status

| Area | Status | Proof |
|---|---|---|
| Verification, contracts, replay | ships | G07/G10 suites + benchmark |
| Guard, targets, approvals | ships | G03/G08 suites |
| Browser drivers, Studio, schedules | ships | G14–G18 suites |
| Receipts, Chronicle, retention | ships | G09/G10 suites |
| SDK / CLI / OpenAPI / UI | ships | G11/G26 suites + e2e |
| Coding-agent verification | ships | G12/G13 suites + demo above |
| Sandboxed rehearsal | ships | G19 suite |
| Bounded recovery | ships | G20 suite |
| Arena keyless benchmark (H1–H7) | ships | G10 report + recompute |
| Backup/restore, loopback binding | ships | G27 suite + drill |
| Live-model evaluation | BLOCKED (no creds/budget) | G11 prep only |
| Human adjudication results | 0/184, no reviewers | G12 tooling ready |
| External benchmark integrations | unavailable (documented) | `arena/ENVIRONMENTS.md` |
| Multi-tenant / public SaaS | explicitly unsupported | `docs/DEPLOYMENT.md` |

## CLI / API / SDK / MCP examples

```sh
EX=$(python3 -c "from importlib import resources; \
  print(resources.files('veritas') / 'examples' / 'quiz-grade')")
chimera verify --contract $EX/contract.json \
  --observations $EX/observations-pass.json \
  --input $EX/input-pass.json \
  --run demo-run --task grade-amy --now 2026-12-05T13:00:00Z
chimera replay <bundle-dir> --run-id <id>   # offline re-verdict
chimera benchmark --validate dev
```

```sh
curl -s http://127.0.0.1:8130/api/workbench/health
python3 examples/external_agent_claim.py --server http://127.0.0.1:8130
python3 -m mcp.server   # read-only verification tools over stdio
```

Full command reference: [`docs/CLI.md`](docs/CLI.md). API:
[`docs/openapi.json`](docs/openapi.json).

## Privacy and threat model

- Local-first: the server binds loopback only and checks Host
  and Origin. Do not expose it to a network, and do not put it
  behind a proxy as a shortcut to multi-user serving — public
  SaaS needs real auth, tenant isolation, and per-user
  sandboxes that do not exist (prerequisites in
  [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)).
- Nothing leaves the machine except: Baseline B calls to the
  Meta Model API when you configure a key (Standard tier,
  fixture content only), and the sites the workflows you run
  visit. No telemetry.
- Page text is untrusted input to models; model output is
  untrusted input to Chimera. Full model:
  [`docs/threat_model.md`](docs/threat_model.md).
- Report security issues per [`SECURITY.md`](SECURITY.md).

## Limitations (current)

- Verification checks the app presenting consistent state, not
  ground truth behind it: a fully DOM-consistent lie passes
  (demonstrated by the benchmark's `spoof` cell, by design).
- One benchmarked workflow on local fixtures; results do not
  transfer to other sites. Research scope below.
- Single-user tool: same-user file reads, persistent profiles
  hold live cookies, no multi-user auth.
- Python 3.9 is supported but upstream-EOL (3.11+ recommended).
- Research Console figures derive from frozen evidence; the
  Results page's 16/17 live-smoke table (n=1 per workflow, no
  statistics) is caveated on the page as not an evaluation.

## Research scope (what was measured, honestly)

- **Keyless benchmark** (`experiments/verifier-benchmark-v1/`):
  preregistered 3-arm study (self-report vs naive baseline vs
  verifier), 72-episode confirmatory run: verifier 24 TP / 0 FP
  (6 predicted `spoof` misses), baseline fooled on all 30 false
  claims, paired b=24/c=0. All figures recompute via an
  independent script; one mechanical deviation (D1) recorded.
- **Reproduced**: verifier-accuracy (13/13 fresh run),
  matched-budget pilot arms, arena pilot (36/36) — see
  `docs/engineering/M4-G09-REPRO.md` (one cosmetic erratum).
- **Not measured**: live-model behavior (G11 BLOCKED), human
  adjudication (0/184, G12 PARTIAL), external benchmarks.

## Tests

1749 pytest tests (+38 subtests) and 106 Node tests, green on
Python 3.9/3.11/3.12 in CI (10/10 jobs); 1744 passed + 5
platform-skipped locally:

```sh
.venv/bin/python -m pytest -q
node --test research/js/*.test.mjs research/js/viz/*.test.mjs \
  research/js/pages/*.render.test.mjs research/sigil/*.test.mjs \
  workbench/web/js/*.test.mjs
```

Browser tests need Chromium and a bindable local port. Tests
are a regression suite: no performance figure may be derived
from them.

## Repository map

| Path | What it is |
|---|---|
| `chimera/` | CLI, SDK, deterministic agent, safety, tracing, LLM client |
| `guard/` | Authorization policy, targets, approvals |
| `benchmarks/` | Harness, verifier, observer, baselines, bundles, replay |
| `veritas/` | Semantic contracts + judges + examples |
| `arena/` | Keyless benchmark tasks, fixtures, oracle, analysis |
| `workbench/` | Server, API, workflows, Studio, campaigns, store, UI |
| `recovery/` / `nexus/` / `sandbox/` / `mcp/` / `lab/` / `tools/` | Recovery, orchestration, isolation, MCP server, ledger, operator tools |
| `adapters/` | Site adapters with origin guards + allowlists |
| `artifacts/` / `experiments/` | Frozen evidence and preregistered studies |
| `docs/` | Guides, design, threat model, ADRs, engineering notes |

## History

Meta Global AI Developer Hackathon entry (theme **Push the
Frontier**, Oct–Nov 2026): [demo video](https://github.com/Kartik-99999/project-chimera/releases/tag/v1.0-demo),
[Muse Spark integration](docs/evaluation.md), prior-work
disclosure in git history. A Workflow Studio model planner was
once planned but never built (only `benchmarks/baseline_b.py`
uses the model client). The M4 release-assurance program
(`docs/engineering/M4-STATUS.md`) hardened it into this
preview. Historical reports are preserved intact under
`docs/` and `artifacts/`.

## Release

Developer preview candidate (unpublished): version 0.1.0,
[`docs/RELEASE.md`](docs/RELEASE.md) + [`CHANGELOG.md`](CHANGELOG.md).
No merge, tag, or deploy without owner approval.

## Licence

MIT. See [`LICENSE`](LICENSE).
