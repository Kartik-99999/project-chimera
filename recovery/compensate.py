"""Reviewed compensations for supported reversible workflows.

Only workflows with a proven idempotent reversal are listed
(``create-project`` demo reset today). Each compensation runs as
its own fully judged execution under a per-effect idempotency
key — re-running skips applied effects — and the final state is
verified independently by that run's own checks. Irreversible
workflows are refused outright, never approximated.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Mapping

SUPPORTED = ("create-project",)


def compensation_definition(workflow_id: str) -> Dict[str, Any]:
    """The reviewed reversal flow for a supported workflow."""
    if workflow_id == "create-project":
        return {
            "variables": [],
            "steps": [
                {"key": "go", "type": "navigate", "url": "demo"},
                {"key": "reset", "type": "click",
                 "selector": "#reset-btn"},
                {"key": "empty", "type": "verify-count",
                 "selector": "#project-list li", "op": "eq",
                 "count": 0},
            ],
        }
    raise ValueError(f"no supported compensation for {workflow_id}")


def _wait_terminal(store: Any, exec_id: str,
                   timeout: float = 180.0) -> Dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        record = store.get_execution(exec_id)
        if record is not None and record.get("status") not in (
                "queued", "running", "paused"):
            return record
        time.sleep(0.5)
    raise TimeoutError(f"compensation run {exec_id} never finished")


def _ensure_compensation_workflow(store: Any) -> str:
    from workbench import studio as studio_module

    name = "compensation: reset demo projects"
    for row in store.list_studio_workflows():
        if row.get("name") == name:
            wid = row["id"]
            break
    else:
        wid = store.create_studio_workflow({
            "name": name,
            "description": "Reviewed reversal: reset the demo app "
                           "and verify the project list is empty.",
            "environment": "demo", "env_params": {}})
    definition = compensation_definition("create-project")
    problems = studio_module.validate_definition(
        {**definition, "environment": "demo"})
    if problems:
        raise ValueError(
            f"compensation definition invalid: {problems[0]}")
    current = store.get_studio_workflow(wid)
    if current.get("definition") != definition:
        store.save_studio_version(wid, definition)
    return wid


def run_reset_workflow(store: Any, executor: Any) -> str:
    """Run the reviewed demo-reset flow to verified-success.

    Shared machinery: compensation reverses one run's effects and
    rollback restores the whole disposable environment, but today
    both mean resetting the demo app and independently verifying
    the list is empty. Anything less than verified-success
    raises — the caller records the failure, never the wish.
    """
    wid = _ensure_compensation_workflow(store)
    exec_id = executor.submit(f"studio:{wid}", "chimera",
                              {"variables": {}})
    final = _wait_terminal(store, exec_id)
    if final.get("verdict") != "verified-success":
        raise ValueError(
            f"reset run {exec_id} did not verify: "
            f"{final.get('verdict')}")
    return exec_id


def compensate(store: Any, executor: Any,
               record: Mapping[str, Any],
               attempt_id: str) -> Dict[str, Any]:
    """Run the reversal and verify the end state independently."""
    workflow_id = str(record.get("workflow_id", ""))
    if workflow_id not in SUPPORTED:
        raise ValueError(
            f"no supported compensation for {workflow_id}")
    orig_id = str(record.get("id"))
    key = f"recover:{orig_id}:compensate:{workflow_id}"
    held = store.reserve_recovery_key(
        key, orig_id, f"compensate:{workflow_id}")
    if held["duplicate"] and held.get("status") == "applied":
        import json as _json

        try:
            prior = _json.loads(held.get("result_json") or "{}")
        except ValueError:
            prior = {}
        return {"exec_id": prior.get("exec_id"), "skipped": True,
                "detail": "compensation already applied; skipped"}
    exec_id = run_reset_workflow(store, executor)
    outcome = {"exec_id": exec_id, "skipped": False,
               "detail": f"compensated via run {exec_id} "
                         f"(verified-success)"}
    store.complete_recovery_key(key, "applied", outcome)
    return outcome
