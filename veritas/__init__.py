"""Universal verification contract SDK (G07: Veritas).

Stable versioned API for declaring what counts as done, judging it
from captured observations, and explaining the verdict. Standard
library only; the pure evaluation path needs no model, no browser,
and no API key.

Pieces:

- :mod:`veritas.predicates` — the declarative predicate vocabulary
  (data, never code: no ``eval`` anywhere in this package).
- :mod:`veritas.observations` — observation envelopes bound to
  task/run/target/time/producer, observed-vs-inferred marked.
- :mod:`veritas.adapters` — deterministic pure adapters turning
  captured state (browser, HTTP, filesystem, git, read-only SQLite)
  into observations.
- :mod:`veritas.contracts` — contract specs (typed input, required
  witnesses, predicates, evidence requirements) + the judge.
- :mod:`veritas.plugins` — reviewer-owned Python predicate
  extensions live here; anything else is untrusted by construction.
- :mod:`veritas.trust` — plugin trust rules (reviewed vs untrusted,
  capability manifests, isolation refusals).
"""

from __future__ import annotations

#: SDK schema version. Bump on any breaking change to the contract,
#: observation, or predicate shapes; readers reject unknown majors.
VERITAS_VERSION = 1

__all__ = ["VERITAS_VERSION"]
