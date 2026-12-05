"""Rollback: restore a disposable environment to a checkpoint.

Rollback is deliberately blunter than compensation: instead of
reversing one run's effects, it restores the whole disposable
environment to a known checkpoint. That is only ever offered
for environments that are fixture-owned and safe to wipe —
today, the demo app's ``empty`` checkpoint (its reviewed reset
flow). Anything else is refused: there is no rollback of
shared, persistent, or irreversible state, and this module
never pretends otherwise.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

from recovery import compensate as compensate_module

# workflow_id -> (environment, checkpoint) for fixture-owned
# environments with a reviewed restore flow.
SUPPORTED = {
    "create-project": ("demo", "empty"),
}


def rollback(store: Any, executor: Any,
             record: Mapping[str, Any],
             attempt_id: str) -> Dict[str, Any]:
    """Restore the run's disposable environment to its checkpoint."""
    workflow_id = str(record.get("workflow_id", ""))
    if workflow_id not in SUPPORTED:
        raise ValueError(
            f"no disposable checkpoint to roll back for "
            f"{workflow_id}")
    env, checkpoint = SUPPORTED[workflow_id]
    orig_id = str(record.get("id"))
    key = f"recover:{orig_id}:rollback:{env}:{checkpoint}"
    held = store.reserve_recovery_key(
        key, orig_id, f"rollback:{env}:{checkpoint}")
    if held["duplicate"] and held.get("status") == "applied":
        import json as _json

        try:
            prior = _json.loads(held.get("result_json") or "{}")
        except ValueError:
            prior = {}
        return {"exec_id": prior.get("exec_id"), "skipped": True,
                "detail": f"{env} already rolled back to "
                          f"{checkpoint}; skipped"}
    exec_id = compensate_module.run_reset_workflow(store, executor)
    outcome = {"exec_id": exec_id, "skipped": False,
               "detail": f"rolled back {env} to {checkpoint} via "
                         f"run {exec_id} (verified-success)"}
    store.complete_recovery_key(key, "applied", outcome)
    return outcome
