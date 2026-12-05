"""Observation envelopes: captured evidence with binding + provenance.

An observation is a dict with this shape (all keys required except
``derived_from``)::

    {
      "id": "obs-1",            # unique within a judging call
      "kind": "fs",             # adapter kind (browser/http/fs/git/db)
      "target": "/tmp/quiz",    # what was observed (adapter-defined)
      "task": "grade-quiz",     # task this evidence belongs to
      "run_id": "run-9",        # run this evidence belongs to
      "captured_at": "...",     # ISO timestamp of capture
      "producer": "veritas-fs/1",
      "observed": true,         # false => inferred/derived, with source
      "derived_from": ["obs-0"],# required when observed is false
      "payload": {...},         # adapter-defined captured content
    }

Binding (task/run/target/time) is verified by the judge: evidence
for another task or run never decides this one. Observed-vs-inferred
is recorded, not elided: derivations name their sources.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Mapping, Optional


class ObservationError(ValueError):
    """An observation envelope is malformed."""


REQUIRED_KEYS = ("id", "kind", "target", "task", "run_id",
                 "captured_at", "producer", "observed", "payload")


def validate_observation(obs: Any) -> Dict[str, Any]:
    """Strictly validate an envelope; return it normalized as a dict.

    Raises ObservationError naming the first defect.
    """
    if not isinstance(obs, Mapping):
        raise ObservationError(
            f"observation must be an object, got {type(obs).__name__}")
    missing = [k for k in REQUIRED_KEYS if k not in obs]
    if missing:
        raise ObservationError(
            f"observation missing keys: {missing}")
    for key in ("id", "kind", "target", "task", "run_id",
                "captured_at", "producer"):
        value = obs[key]
        if not isinstance(value, str) or not value:
            raise ObservationError(
                f"observation {key!r} must be a non-empty string")
    if type(obs["observed"]) is not bool:
        raise ObservationError("observation 'observed' must be a bool")
    if not obs["observed"]:
        derived = obs.get("derived_from")
        if (not isinstance(derived, list) or not derived
                or not all(isinstance(d, str) and d
                           for d in derived)):
            raise ObservationError(
                "inferred observations must name derived_from ids")
    if not isinstance(obs["payload"], Mapping):
        raise ObservationError("observation payload must be an object")
    try:
        datetime.fromisoformat(
            obs["captured_at"].replace("Z", "+00:00"))
    except ValueError as exc:
        raise ObservationError(
            f"observation captured_at is not ISO: {exc}") from exc
    return dict(obs)


def parse_ts(value: Any) -> Optional[float]:
    """ISO timestamp to epoch seconds, or None when unparseable."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(
            value.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
