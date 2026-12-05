"""Research Lab: claim ledger with evidence tracing (G24).

Claims are structured records with text, type, source, support
locations, method, artifact ids, provenance, limitations, and a
status. Nothing here certifies scientific truth: automated
checks flag inconsistent denominators, missing artifacts,
mismatched revisions, and unsupported certainty — and anything
they cannot verify stays UNVERIFIED. Deliberately inconsistent
examples ship WITH the ledger (marked as examples) so the
flagging itself is testable.
"""

from __future__ import annotations

LAB_VERSION = 1
