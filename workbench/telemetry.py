"""Opt-in local telemetry export (G18).

Nothing leaves the machine: when ``WORKBENCH_TELEMETRY_FILE`` names
a writable path, each in-process run settle appends one redacted
JSON line (ids, workflow/driver names, status, verdict, duration,
error type, check counts — never params, values, or secrets).
Unset (the default) means zero telemetry I/O. No OpenTelemetry
dependency: the stdlib-only core speaks JSONL, which any collector
can tail. External delivery does not exist in this codebase.
"""

from __future__ import annotations

import json
import os
from typing import Any, Mapping

ENV_VAR = "WORKBENCH_TELEMETRY_FILE"


def enabled() -> bool:
    return bool(os.environ.get(ENV_VAR))


def install(store: Any) -> bool:
    """Register the settle hook when the operator opted in."""
    path = os.environ.get(ENV_VAR)
    if not path:
        return False
    try:
        handle = open(path, "a", encoding="utf-8")
    except OSError:
        return False

    def write(exec_id: str, updates: Mapping[str, Any]) -> None:
        try:
            record = store.get_execution(exec_id) or {}
            checks = record.get("checks") or []
            line = {
                "ts": record.get("completed_at"),
                "id": exec_id,
                "workflow_id": record.get("workflow_id"),
                "driver": record.get("driver"),
                "status": updates.get("status"),
                "verdict": updates.get("verdict"),
                "duration_ms": updates.get("duration_ms"),
                "error_type": updates.get("error_type"),
                "checks": len(checks),
                "failed": sum(1 for c in checks
                              if c.get("satisfied") is False),
                "undecided": sum(
                    1 for c in checks
                    if c.get("satisfied") is None),
            }
            handle.write(json.dumps(line) + "\n")
            handle.flush()
        except Exception:  # noqa: BLE001 — telemetry never blocks
            pass

    store.on_terminal(write)
    return True
