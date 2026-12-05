"""Arena: fair benchmarking with independent ground truth (G22).

Local, controlled, file-served browser tasks executed by
deterministic drivers through the production Guard + Veritas +
Chronicle path. Ground truth comes from fixture-internal state
(``window.__arena_state``) that agents never read and the DOM
verifier never sees — the two channels can genuinely disagree,
which is what makes the comparison meaningful.

Established environments (BrowserGym/MiniWoB/WebArena/WorkArena)
were inspected and reported unavailable in ENVIRONMENTS.md; no
fake adapters. The adapter interface reserves capability slots so
a future genuine integration plugs in without rewriting the
runner or the analysis.
"""

from __future__ import annotations

ARENA_VERSION = 1
