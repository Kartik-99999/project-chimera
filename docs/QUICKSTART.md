# Chimera Quickstart

Install the core product, verify the flagship claim demo, run a
browser task, and drive all three slice outcomes through the
server. Every command below was executed verbatim against a fresh
virtualenv; nothing needs credentials or a model key.

Prerequisites: CPython 3.9–3.12, `git`, network access for the
one-time installs.

```sh
git clone https://github.com/Kartik-99999/project-chimera
cd project-chimera
git checkout eng/chimera-release-assurance
python3 -m venv .qs
.qs/bin/pip install --upgrade pip setuptools wheel
.qs/bin/pip install . ".[dev]"
.qs/bin/chimera doctor
```

`chimera doctor` reports the interpreter, the ten shipped
packages, and browser readiness. Real-browser runs need one
Chromium download (cached afterwards):

```sh
.qs/bin/python -m playwright install chromium
```

## 1. Flagship demo (no server, no browser)

```sh
.qs/bin/chimera codecheck --demo
```

Builds a synthetic repository and judges seven scenarios: one
true fix, a regression, a missing commit, stale CI, missing
evidence (abstains), a denied tool, and a harness failure.
Expect seven `[ok]` lines.

## 2. Browser task through the server

```sh
.qs/bin/chimera serve --port 8130 &
.qs/bin/chimera run --workflow create-project --driver chimera \
  --param project_name=Quickstart --param scenario=normal
```

The run prints JSON with an `id` and a `verified-success`
verdict. Inspect it (replace the id):

```sh
.qs/bin/chimera inspect <id>
```

Open `http://127.0.0.1:8130/workbench/` for the same run with its
timeline, evidence graph, and receipt.

## 3. Code claims through the server (the slice)

Build the synthetic repo and submit all three outcome variants:

```sh
.qs/bin/chimera codecheck --demo-repo /tmp/qsrepo
```

Note the printed `repo`, `fix`, and `regression` SHAs, then write
three claims (replace the SHAs):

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
  --claim /tmp/claim-pass.json --server http://127.0.0.1:8130
.qs/bin/chimera codecheck --repo /tmp/qsrepo/codecheck-demo \
  --claim /tmp/claim-fail.json --server http://127.0.0.1:8130
.qs/bin/chimera codecheck --repo /tmp/qsrepo/codecheck-demo \
  --claim /tmp/claim-unknown.json --server http://127.0.0.1:8130 \
  --timeout 5
```

Expect `verified-success`, `verified-failure`, and
`unavailable` (the slow test yields no result in 5 s, so the
behavior check abstains — missing evidence is never a pass).
Each prints a run `id`; inspect any of them, or open the run in
the workbench UI to walk from the verdict back to the test log.

## 4. Stop the server

```sh
kill %1
```

Next steps: [`docs/CLI.md`](CLI.md) for every command,
[`docs/openapi.json`](openapi.json) for the API, and
`examples/external_agent_claim.py` for a zero-dependency agent
integration.
