"""Explicit failure classification (allowlisted, never guessed).

A failure is transient only when its error type is on the
reviewed list AND no check contradicts success. Anything else is
permanent (a check proved failure) or unknown (missing evidence,
cancelled runs, unlisted errors) — and only transient failures
may retry. Unknown is fail-closed by design: an unrecognized
fault never earns an automatic second chance.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

# Error types whose retry is safe: timeouts and transport blips
# carry no partial-effect ambiguity at the run level (individual
# consequential effects still need idempotency keys to re-run).
TRANSIENT_ERRORS = frozenset({
    "TimeoutError",
    "TimeoutExpired",
    "TransportError",
    "TransportTimeout",
    "ConnectionError",
    "ConnectionResetError",
    "BrowserError",
    "TargetClosedError",
})

# Deliberate or environmental stops: never auto-retried.
MANUAL_ERRORS = frozenset({
    "RunCancelledError",
    "KeyboardInterrupt",
})


def classify(record: Mapping[str, Any]) -> Dict[str, Any]:
    """Classify a terminal run record.

    Returns {class, reason} with class in transient/permanent/
    unknown/manual. Live runs raise: classification needs a
    finished record.
    """
    status = record.get("status")
    if status in ("queued", "running", "paused"):
        raise ValueError("cannot classify a live run")
    checks = record.get("checks") or []
    satisfied = [c.get("satisfied") for c in checks
                 if isinstance(c, dict)]
    error_type = record.get("error_type") or ""
    if any(v is False for v in satisfied):
        return {"class": "permanent",
                "reason": "a check contradicts success"}
    if error_type in MANUAL_ERRORS or status == "cancelled":
        return {"class": "manual",
                "reason": f"deliberate stop ({error_type or status})"}
    if record.get("verdict") == "verified-success":
        return {"class": "none",
                "reason": "run already succeeded"}
    if error_type in TRANSIENT_ERRORS:
        return {"class": "transient",
                "reason": f"retryable {error_type} with no "
                          f"contradicting check"}
    return {"class": "unknown",
            "reason": f"unlisted error {error_type or '?'} "
                      f"with missing evidence"}


def retryable(classification: Mapping[str, Any]) -> bool:
    """Only transient failures may retry. Nothing else."""
    return classification.get("class") == "transient"
