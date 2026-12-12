# Chimera Quickstarts

Three runnable paths from zero to a verified result. Every
command below was executed verbatim against a fresh
virtualenv on 2026-12-12 (commit `60cb1d5`); nothing needs
credentials or a model key.

Prerequisites: CPython 3.9–3.12, `git`, network access for
the one-time installs. macOS and Linux only.

```sh
git clone https://github.com/Kartik-99999/project-chimera
cd project-chimera
git checkout eng/chimera-release-assurance
python3 -m venv .qs
.qs/bin/pip install --upgrade pip setuptools wheel
.qs/bin/pip install . ".[dev]"
.qs/bin/chimera doctor
.qs/bin/python -m playwright install chromium
```

(`eng/chimera-release-assurance` tracks the preview
candidate; the verified revision is recorded in
`docs/engineering/M5-STATUS.md`. `chimera doctor`
reports the interpreter, the ten shipped packages, the
OS-sandbox posture, and browser readiness.)

## QS-1 · Local browser verification

Run a real browser task, judge it, inspect the evidence.

```sh
.qs/bin/chimera serve --port 8130 --root /tmp/qsroot &
.qs/bin/chimera run --workflow create-project --driver chimera \
  --param project_name=Quickstart --param scenario=normal
```

(State lands under `/tmp/qsroot`, so the checkout stays
clean; QS-3 reads the database from there.)

The run prints an `id` and a `verified-success` verdict.
Inspect it (replace the id) or open
`http://127.0.0.1:8130/workbench/` for the timeline,
evidence graph, and receipt.

```sh
.qs/bin/chimera inspect <id>
```

Proves: the installed product drives a real Chromium,
judges checks deterministically, and records replayable
evidence. Does not prove: behavior on live third-party
sites (this task runs against a bundled fixture page).

## QS-2 · External coding-agent claim check

An agent claims commit `<sha>` fixes `calc.py` in some
repo. Verify the claim against a disposable copy — true,
false, and missing-evidence variants. The synthetic repo
below stands in for the disposable copy; it is explicitly
local and trusted, hence `--trust-local` (without it,
claims about repos you did not author are refused on
hosts with no OS sandbox).

```sh
.qs/bin/chimera codecheck --demo-repo /tmp/qsrepo
```

Note the printed `repo`, `fix`, and `regression` SHAs,
then write three claims (replace the SHAs):

```sh
cat > /tmp/claim-pass.json <<EOF
{"sha": "<fix>", "expected_paths": ["calc.py"],
 "test_file": "tests/test_calc.py", "test_command": "pytest-file"}
EOF
cat > /tmp/claim-fail.json <<EOF
{"sha": "<regression>", "expected_paths": ["calc.py"],
 "test_file": "tests/test_calc.py", "test_command": "pytest-file"}
EOF
cat > /tmp/claim-unknown.json <<EOF
{"sha": "<fix>", "expected_paths": ["calc.py"],
 "test_file": "tests/test_slow.py", "test_command": "pytest-file"}
EOF
.qs/bin/chimera codecheck --repo /tmp/qsrepo/codecheck-demo \
  --claim /tmp/claim-pass.json --server http://127.0.0.1:8130 \
  --trust-local
.qs/bin/chimera codecheck --repo /tmp/qsrepo/codecheck-demo \
  --claim /tmp/claim-fail.json --server http://127.0.0.1:8130 \
  --trust-local
.qs/bin/chimera codecheck --repo /tmp/qsrepo/codecheck-demo \
  --claim /tmp/claim-unknown.json --server http://127.0.0.1:8130 \
  --trust-local --timeout 5
```

Expect `verified-success`, `verified-failure`, and
`unavailable` (the slow test yields no result in 5 s, so
the behavior check abstains — missing evidence is never
a pass). Each prints a run `id` for `chimera inspect` or
the workbench UI.

Proves: pinned-SHA checkout, pre/post test comparison,
CI/review binding, and honest abstention. Does not prove:
that the tests are meaningful (a vacuous suite passes —
Chimera judges the claim against the evidence given, not
the evidence's quality).

Stop the server when done: `kill %1`.

## QS-3 · Read-only MCP/SDK verification

Drive policy checks and verdict reads with no mutations —
suitable for wiring an external agent as a consumer.

MCP (stdio; exactly three read-only tools):

```sh
printf '%s\n' \
 '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"qs","version":"0"}}}' \
 '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
 '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"policy_check","arguments":{"action":"run.local","scope":{}}}}' \
 '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"policy_check","arguments":{"action":"run.external","scope":{}}}}' \
 | .qs/bin/python -m mcp.server
```

Expect `run.local → allow` and `run.external →
require-approval` (with its reason). Read a verdict from
a workbench database (replace the run id with one from
QS-1; `--db` points at the server's SQLite file):

```sh
printf '%s\n' \
 '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"qs","version":"0"}}}' \
 '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
 '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_verdict","arguments":{"run_id":"<id>"}}}' \
 | .qs/bin/python -m mcp.server --db /tmp/qsroot/data/workbench.db
```

SDK (same reads from Python):

```py
from chimera.sdk import Client
c = Client("http://127.0.0.1:8130", timeout=60)
r = c.get("<id>")
print(r.verdict, [(x.check_id, x.satisfied) for x in r.checks])
print(len(c.events(r.id, page_size=500)), "events")
```

Proves: external consumers can check policy and read
verdicts without any write path (the MCP server exposes
zero mutations). Does not prove: multi-agent
orchestration — each call is one synchronous read.

Next steps: [`docs/CLI.md`](CLI.md) for every command,
[`docs/openapi.json`](openapi.json) for the API, and
`examples/external_agent_claim.py` for a zero-dependency
agent integration.
