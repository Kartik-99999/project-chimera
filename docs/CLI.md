# Chimera CLI and SDK

Install, run, verify, and inspect from a terminal. Every command
below was executed against the wheel built from this tree; nothing
here needs credentials, a model key, or network access beyond
`localhost` (browser binaries download once at setup).

## Install

```sh
python3 -m pip install .
chimera doctor
```

Supported runtimes: CPython 3.9–3.12 (CI matrix). `chimera doctor`
reports the interpreter, the six shipped packages, and whether a
Playwright Chromium is usable. Real-browser runs need one:

```sh
python3 -m playwright install chromium
```

Third-party licenses: see `THIRD-PARTY-NOTICES.md`.

## The local server

```sh
chimera serve --port 8130
```

Loopback-only by construction (binds `127.0.0.1`, refuses
non-loopback `Host` and cross-origin requests with 403). The API
reference is [`docs/openapi.json`](openapi.json), also served live
at `/api/workbench/openapi.json`. The workbench UI is served from
the install at `/workbench/`; research-console extras
(`/research/`, `/site/`) need a source checkout.

## Run a synthetic task

```sh
chimera run --workflow create-project --driver chimera \
  --param project_name=Acme --param scenario=normal
```

Submits to the local server, waits for the terminal state, and
prints the verdict with per-check results. Exit `0` on
`verified-success`, `1` on any other terminal verdict, `3` on
infrastructure failure. Full params can come from `--params-json`;
`--server` points at another loopback server; `--timeout` bounds
the wait.

## Verify a claim offline (no browser, no model)

```sh
EX=$(python3 -c "from importlib import resources; print(resources.files('veritas') / 'examples' / 'quiz-grade')")
chimera verify --contract $EX/contract.json \
  --observations $EX/observations-pass.json \
  --input $EX/input-pass.json \
  --run demo-run --task grade-amy --now 2026-12-05T13:00:00Z
```

Exit `0` verified-success, `1` verified-failure (try
`input-fail.json`), `2` unavailable (empty observations), `3`
error. See `veritas/examples/quiz-grade/` for the contract format.

## Replay an evidence bundle

```sh
chimera replay ./run.bundle --run-id <run-id>
```

Recomputes the verdict from the bundle alone and prints the result
(`status: verified` with per-check agreement, or `unavailable`
with the reason — tampered, moved, or incomplete bundles abstain).

## Receipts

```sh
chimera receipt show ./run.receipt.json
chimera receipt verify ./run.receipt.json --key mykey:deadbeef...
chimera receipt sign ./run.receipt.json --key mykey:@/path/to/key --output signed.json
chimera receipt redact signed.json --output redacted.json
```

The worker emits unsigned receipts; operators sign. `verify`
exits `1` unless the receipt is signed-valid, and always reports
unsigned/unverifiable status explicitly instead of implying truth.

## Authorization dry-run

```sh
chimera policy check --action run.local --scope-json '{}'
chimera policy check --action deploy.prod --scope-json '{}'
```

Evaluates the default Guard policy without side effects. Exit `0`
on `allow`, `1` on `deny`/`require-approval`. Unknown actions deny.

## Inspect a run

```sh
chimera inspect <execution-id>
chimera inspect <execution-id> --format json
```

Prints status/verdict, per-check outcomes, the failure location,
the event count, and the offline-replay status. The JSON form
carries the full event list and graph counts for scripting.

## Recover a finished run

```sh
chimera recover <execution-id> --strategy retry --reason "timeout blip" --approval <token>
```

Runs one authorized recovery plan on a terminal run: `retry`
replays the stored submit params as a new run (transient faults
only, budget 3/run), `compensate` runs the reviewed reversal for
reversible workflows, `rollback` restores a disposable
environment to its checkpoint, `manual` records intent and alerts
without executing anything. Get the token via the run page's Recovery
panel (Request + approve) or the approvals API. The original run
keeps its verdict either way. Exit 1 when the plan is refused.
Note: retry replays submit params without run-level tokens, so
retrying external/profile runs fails closed — resubmit those
fresh with a new approval.

## Claim ledger

```sh
chimera lab claims [--status SUPPORTED] [--type experimental-data]
chimera lab show --id arena-h1-precision
chimera lab verify --id arena-h1-precision
```

Lists ledger claims, traces one claim to its evidence trail, or
re-runs its checks. Verification only ever demotes (toward
CONTRADICTED/PARTIAL); nothing is promoted automatically.

## Coding-agent claims

```sh
chimera codecheck --demo
chimera codecheck --repo ./myrepo --claim claim.json \
  --approvals approvals.json --receipt-out receipt.json
```

Verifies a coding-agent claim (pinned commit SHA, expected paths,
regression test, approved test command, optional CI/review) against
a controlled repository: each condition is judged from independent
observations, the tests execute in a disposable worktree under a
scrubbed environment (plus an OS network sandbox where one probes
alive), and every condition lands in the receipt with an evidence
pointer. Requires `pytest` in the running interpreter
(`pip install -e ".[dev]"`). Exit `0` verified-success, `1`
verified-failure, `3` error.

Remote hosting integration (GitHub API/CI reads) is **blocked**:
without credentials codecheck reads local git plus explicitly
provided files only, and claimant-pasted CI is judged as data
(binding + staleness), never as behavioral proof.

Approvals and reviews, server mode: reviews attest from the
server owner's `codecheck-approvals.json` (`{sha: approver}` in
the server `--root`); the request cannot supply approvals. When
policy gates `codecheck.run` behind approval, request it with the
exact claim object plus the repo:

```sh
curl -s -X POST http://127.0.0.1:8130/api/workbench/approvals \
  -H 'Content-Type: application/json' \
  -d '{"action": "codecheck.run",
       "scope": {"repo": "/tmp/qsrepo/codecheck-demo", "sha": "<fix>"},
       "params": {"repo": "/tmp/qsrepo/codecheck-demo", <claim...>}}'
```

then approve at `POST /approvals/<id>/approve` and pass the token
as `chimera codecheck --approval <token>`. Capabilities bind the
exact params: any substitution refuses.

`--require-sandbox` refuses to run unless an OS network sandbox
probed alive (macOS `sandbox-exec` with file-write containment,
or a Linux network namespace). Trust scoping (M5-G01): claims
are `untrusted` by default and are refused without an OS
sandbox; pass `--trust-local` only for repos you authored and
trust — the run then proceeds with an explicit `sandbox`
label (`none(...)` where no sandbox exists). The server and
SDK take the same declaration as the `trust` field
(`untrusted`/`local`).

## Benchmarks

```sh
chimera benchmark --list
chimera benchmark --validate dev
```

Lists the registered verification contracts and validates the
shipped benchmark manifests (schema + policy alignment) without
running episodes. Episode execution lives in workbench campaigns.

## Spec

```sh
chimera openapi              # print the OpenAPI document
chimera openapi --write docs/openapi.json   # regenerate the file
```

## Python SDK

```python
from chimera.sdk import Client, SubmitRequest

client = Client("http://127.0.0.1:8130")
exec_id = client.submit(SubmitRequest(
    workflow_id="create-project", driver="chimera",
    params={"project_name": "Acme", "scenario": "normal"}))
record = client.wait(exec_id, timeout=300)
print(record.verdict, [(c.check_id, c.satisfied) for c in record.checks])
print([e.summary for e in client.events(exec_id)])
```

Standard library only; refuses non-loopback hosts unless
`allow_remote=True`. See `examples/external_agent_claim.py` for a
complete agent integration that imports no Chimera code at all.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | ok / verified-success / allow |
| 1 | domain-false: verified-failure, deny/require-approval, non-success terminal |
| 2 | usage error |
| 3 | infrastructure/IO error |
