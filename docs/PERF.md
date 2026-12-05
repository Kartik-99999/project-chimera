# Performance record (G29)

Environment for every number below: macOS 27.3 arm64, Python
3.9.6, Chromium 148.0.7778.96 (Playwright 1.60.0), single user,
loopback only. Sample design: fixed small-n controlled runs
(stated per row); figures are descriptive, not benchmarks with
error bars.

## Measured (2026-12-05)

| Workload | n | Result |
|---|---|---|
| Import + Store + Executor ready | 1 | 5 ms |
| Submit → settled, fake-browser run | 10 | min 53 / med 56 / max 62 ms |
| `list_executions` over 500 rows (page 50) | 1 | 0.3 ms |
| `get_execution` single read | 1 | 0.1 ms |
| Process RSS after 10 runs + 500 rows | 1 | ~30 MB |
| SQLite file after 510 rows | 1 | 336 KB |
| Real-Chromium arena episode (fresh browser + NetGuard + judge + oracle) | 36 | min 161 / upper-middle 249 / max 5215 ms (from `experiments/arena-pilot-v1/runs/20261205T180857Z/run.json`) |

## Conclusion: no optimization warranted

- Storage and API layers are sub-millisecond at 500 rows; the
  suite pins loose budgets (`tests/test_g29_perf.py`) against
  order-of-magnitude regressions.
- End-to-end latency is dominated by real browser work (episode
  max 5.2 s on delay-fault cells), which is the measured
  phenomenon, not overhead to remove.
- Memory is flat (~30 MB Python; browsers are per-episode
  children, verified leak-free across repeated runs during G20).
- UI: static files + small JSON; no client-side profiling signal
  needed (page loads measured in existing e2e within seconds).

No bottleneck was demonstrated, so no optimization was made —
deliberately, per the "optimize demonstrated bottlenecks" rule.
Before/after: not applicable (nothing changed for performance).

## Stress behavior (tested, not just documented)

- Admission flood → exact bound + 503 mapping (`test_g02_bounds`).
- Handler flood → 32 slots + 503 (`test_handler_slots_...`).
- Artifact quota 25 MB/run enforced, evidence preserved on breach.
- Alert log pruned past 1000 rows (pinned in `test_g29_perf`).
- 8-thread reader/writer mix stays consistent (pinned).
- Wedged browser killed, slot recovers; queued-cancel settles;
  timeout settles non-browser wedges (G02 battery).

## Residual limits (not promised)

- Single-machine, 2 browser workers: throughput ≈ 2 concurrent
  episodes. No horizontal scaling.
- SQLite single-writer under one process lock: fine for
  operator-scale use, not for high-concurrency serving.
- Long soak (days) and 100k-row scale not measured; retention
  exists to keep the working set bounded.

## Maintainability review (2026-12-05)

Largest modules: `chimera/agent.py` (4115), `workbench/executor.py`
(2553), `workbench/studio.py` (2400), `workbench/server.py`
(1493), `workbench/store.py` (1216). All sit behind tested seams
(driver functions; Executor/Store/endpoint units; studio
validation) with full-suite coverage green. No refactor
performed: splitting working, covered modules without a
demonstrated defect would add risk for no measured gain. If a
module must shrink later, the seams are: per-driver functions in
`chimera/agent.py`, per-endpoint handlers in `workbench/server.py`,
per-domain method groups in `workbench/store.py`.
