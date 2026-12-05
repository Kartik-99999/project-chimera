"""Recovery: bounded self-healing with honest books (G20).

A failed run is never edited in place: recovery creates NEW runs
and records every attempt. Failure classes decide what is even
allowed — transient faults may retry inside a budget, permanent
and unknown faults may not. Consequential effects carry
idempotency keys so a retried or doubled recovery cannot apply
anything twice. Compensation runs reviewed, effect-checked
reversals for the workflows that support them, then verifies the
final state independently. Anything else is manual recovery:
recorded, alerted, never auto-executed.

Recovery plans are untrusted proposals: validated strictly and
authorized through the same Guard policy as everything else.
"""

from __future__ import annotations

RECOVERY_VERSION = 1
