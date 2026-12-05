"""No-key deterministic demo task: fill a toy form exactly.

A fake (or stub) planner proposes ``fill`` actions; the executor
applies them to an in-memory form; a deterministic verifier
compares against the expected entries. No model, browser, key, or
network — the workflow the G14 gate reruns.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

OPS = {"fill": {"field": str, "value": str}}


def new_state(expected: Mapping[str, str]) -> Dict[str, Any]:
    return {"expected": dict(expected), "fields": {}}


def execute(action: Any, state: Dict[str, Any]) -> str:
    state["fields"][action.args["field"]] = action.args["value"]
    return f"filled {action.args['field']}"


def verify(state: Dict[str, Any]) -> str:
    if state["fields"] == state["expected"]:
        return "verified-success"
    if not state["fields"]:
        return "insufficient-evidence"
    return "verified-failure"


def script_for(expected: Mapping[str, str]) -> list:
    """Fake-provider script that fills every expected field, then
    finishes — the deterministic happy path."""
    return [{"op": "fill", "args": {"field": field, "value": value}}
            for field, value in expected.items()] + [
                {"op": "finish", "args": {}}]
