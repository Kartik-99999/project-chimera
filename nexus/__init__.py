"""Nexus: model-agnostic task orchestration (G14).

The model is only ever a proposer: it suggests plan steps, and
deterministic validation, execution, and verification decide what
runs and whether anything succeeded. Provider support is typed and
contractual; live integrations run only where explicitly
authorized, and every behavior here is provable with labeled
fakes plus a local stub server.
"""

from __future__ import annotations

NEXUS_VERSION = 1
