# Veritas — universal verification contract SDK (G07)

Declare what counts as done, judge it from captured observations,
explain the verdict. No model, no browser, no API key on the pure
path; predicates are data (never `eval`).

```python
from veritas import adapters, contracts

spec = {
    "name": "release", "version": 1, "input": {},
    "witnesses": [{"key": "tree", "kind": "fs",
                   "target": "/tmp/rel"}],
    "predicates": [
        {"id": "count", "op": "count", "witness": "tree",
         "path": "names", "equals": 1},
    ],
    "evidence": {},
}
contracts.register_contract(spec)
obs = adapters.fs_scan("/tmp/rel", task="t", run_id="r")
verdict = contracts.judge(spec, [obs], {}, run_id="r", task="t")
print(verdict.status)  # verified-success | verified-failure | unavailable
```

Predicate ops: `eq`, `count`, `member`, `range`, `transition`,
`hash`, `provenance`, `all`, `any`. Missing evidence abstains
(`None`); failures are decisive (`False`). Task input is strictly
typed; `{"input": name}` references splice expected values into
predicates without expressions.

CLI: `python -m veritas verify --contract C.json --observations O.json
--input I.json --run R --task T` (exit 0 success, 1 failure,
2 unavailable, 3 error). See `veritas/examples/quiz-grade/` for a
worked contract. Plugin trust rules: `veritas/trust.py` — reviewed
code under `veritas/plugins/` is privileged; everything else is
untrusted and refused execution.
