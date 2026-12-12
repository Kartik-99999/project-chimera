"""Vertical-slice bridge: code-claim verification as a workbench run.

One flow connects the core pieces: Guard authorizes the run,
the execution lifecycle tracks it, Veritas (codecheck) judges the
claim from independent observations, the Chronicle records every
step, and Proof seals a per-condition receipt — all visible in the
run view through the same backend contracts as browser runs.

Three outcome variants: verified-success (true claim),
verified-failure (false claim), insufficient-evidence (the test
run produced no result — missing evidence abstains, never passes).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from guard import authz as authz_module
from veritas import codecheck as codecheck_module
from workbench.store import utcnow

WORKFLOW_ID = "code-claim"
DRIVER = "codecheck"
SCENARIO_ID = "code-claim"
ACTION = "codecheck.run"


class CodeclaimError(ValueError):
    """The bridge request is unusable (maps to 400/403, never judged)."""


class CodecheckBusyError(CodeclaimError):
    """No free codecheck lane (maps to 503, retryable)."""


# Test runs are synchronous and long: at most four concurrent
# codeclaims, so a flood of slow claims cannot occupy all 32 HTTP
# handler slots and 503 the rest of the API/UI.
_LANES: Any = None


def _lanes() -> Any:
    import threading

    global _LANES
    if _LANES is None:
        _LANES = threading.BoundedSemaphore(4)
    return _LANES


def require_policy(authz: Any, repo: str, sha: str,
                   raw_params: Mapping[str, Any],
                   approval: Optional[str]) -> Dict[str, Any]:
    """Enforce the gateway; return the decision record for receipts.

    The capability binds the RAW request params (exactly what the
    operator approved — normalization must not invalidate it) plus
    the repo (an approval minted for one repo never redeems on
    another, even with an empty request scope).
    """
    scope = {"repo": repo, "sha": sha}
    bound = {"repo": repo, **dict(raw_params)}
    decision = authz.decide(ACTION, scope)
    if decision.effect == "allow":
        return {"action": ACTION, "scope": scope,
                "decision": "allow", "at": utcnow()}
    if decision.effect == "deny":
        raise authz_module.ApprovalDeniedError(
            f"policy denies {ACTION}: {decision.reason}")
    if not approval:
        raise authz_module.ApprovalRequiredError(
            f"{ACTION} needs operator approval: request one at "
            f"POST /api/workbench/approvals with params "
            f"{{\"repo\": ..., ...claim}} ({decision.reason})")
    authz.authorize(approval, ACTION, scope, bound)
    return {"action": ACTION, "scope": scope,
            "decision": "approved", "at": utcnow()}


def _emit(store: Any, exec_id: str, kind: str, source: str,
          summary: str, **kwargs: Any) -> None:
    try:
        store.record_event(exec_id, kind, source, summary, **kwargs)
    except Exception:  # noqa: BLE001 — telemetry never fails runs
        pass


def _verdict_map(status: str) -> tuple:
    if status == "verified-success":
        return "succeeded", "verified-success"
    if status == "verified-failure":
        return "failed", "verified-failure"
    return "succeeded", "insufficient-evidence"


def submit(store: Any, authz: Any, repo: str, claim: Any, *,
           approvals: Any = None,
           approval: Optional[str] = None,
           timeout: float = 300.0,
           artifacts_root: Any = None,
           worktree_parent: Any = None,
           trust: str = "untrusted") -> str:
    """Authorize, execute, judge, record, and receipt one code claim.

    Synchronous: the run leaves queued/running before this returns
    (bounded by ``timeout`` plus git overhead). Raises CodeclaimError
    for bad requests, authz errors for refused ones; mid-run
    failures mark the row ``error`` instead of raising.
    """
    if not isinstance(claim, Mapping):
        raise CodeclaimError("claim must be an object")
    raw = dict(claim)
    try:
        clean = codecheck_module.validate_claim(claim)
    except codecheck_module.ClaimError as exc:
        raise CodeclaimError(str(exc)) from exc
    if not isinstance(repo, str) or not repo:
        raise CodeclaimError("repo must be a directory path")
    if not Path(repo).is_dir():
        raise CodeclaimError(f"repo is not a directory: {repo!r}")
    if approvals is not None and not isinstance(approvals, Mapping):
        raise CodeclaimError("approvals must be an object")
    try:
        timeout_f = float(timeout)
    except (TypeError, ValueError):
        raise CodeclaimError("timeout must be a number") from None
    if not 1.0 <= timeout_f <= 3600.0:
        raise CodeclaimError("timeout must be within 1..3600s")
    if trust not in codecheck_module.TRUST_VALUES:
        raise CodeclaimError(
            f"trust must be one of "
            f"{list(codecheck_module.TRUST_VALUES)}, "
            f"got {trust!r}")
    # Authorization LAST among validations: a 400 for a bad timeout
    # or repo must not burn the operator's single-use token.
    policy_log = [require_policy(authz, repo, clean["sha"], raw,
                                 approval)]
    if not _lanes().acquire(blocking=False):
        raise CodecheckBusyError(
            "codecheck is busy (4/4 lanes); retry shortly")
    started = utcnow()
    try:
        return _execute(store, repo, clean, approvals,
                        worktree_parent, timeout_f, policy_log,
                        artifacts_root, started, trust)
    finally:
        _lanes().release()


def _execute(store: Any, repo: str, clean: Dict[str, Any],
             approvals: Any, worktree_parent: Any,
             timeout_f: float, policy_log: Any,
             artifacts_root: Any, started: str,
             trust: str = "untrusted") -> str:
    """Create the row, run codecheck, record everything."""
    exec_id = store.create_execution({
        "workflow_id": WORKFLOW_ID, "driver": DRIVER,
        "origin": "local", "session": "clean",
        "scenario_id": SCENARIO_ID,
        "project_name": f"code claim {clean['sha'][:12]}",
        "status": "queued",
        "progress_json": json.dumps({
            "phase": "queued", "started_at": started,
            "params": {"repo": repo, "claim": clean,
                       "trust": trust},
            "submitted": {"repo": repo, "claim": clean,
                          "trust": trust}}),
    })
    _emit(store, exec_id, "goal", "executor",
          f"submitted {WORKFLOW_ID} ({DRIVER})",
          correlation_id=exec_id, ref_kind="run", ref_id=exec_id)
    for decision in policy_log:
        _emit(store, exec_id, "policy", "executor",
              f"policy {decision['action']}: {decision['decision']}",
              correlation_id=exec_id)
    store.update_execution(exec_id, {"status": "running"})
    _emit(store, exec_id, "lifecycle", "worker", "worker started",
          correlation_id=exec_id)
    run_started = time.monotonic()
    try:
        result = codecheck_module.verify_claim(
            repo, clean, task=WORKFLOW_ID, run_id=exec_id,
            approvals=approvals, worktree_parent=worktree_parent,
            timeout=timeout_f, trust=trust)
    except Exception as exc:  # noqa: BLE001 — every failure lands typed
        # Any mid-run surprise (bad worktree parent, harness skew,
        # DB hiccup) marks the row error — never judged, never
        # stuck running, never a dropped connection.
        completed = utcnow()
        store.complete_execution_if_open(exec_id, {
            "status": "error", "verdict": "insufficient-evidence",
            "completed_at": completed,
            "duration_ms": int((time.monotonic() - run_started) * 1000),
            "error": str(exc)[:500],
            "error_type": type(exc).__name__})
        _emit(store, exec_id, "execution", "worker",
              f"codecheck errored: {type(exc).__name__}",
              correlation_id=exec_id)
        return exec_id
    checks = [{"check_id": c["check_id"], "satisfied": c["satisfied"],
               "detail": c["detail"]} for c in result["checks"]]
    store.replace_verification(exec_id, checks)
    record = result["test_record"]
    if record.get("sandbox") != "not-run":
        outcome = "ok" if record.get("exit_code") == 0 else "error"
        store.replace_actions(exec_id, [{
            "seq": 1, "action_type": record.get("command_id", "?"),
            "target_summary": clean["test_file"],
            "outcome": outcome,
            "elapsed_ms": int(record.get("elapsed_s", 0) * 1000),
            "error_type": "TimeoutExpired"
            if record.get("timed_out") else None}])
    status, verdict = _verdict_map(result["status"])
    completed = utcnow()
    receipt_path = _write_receipt(
        store, exec_id, result, status, verdict, started,
        completed, policy_log, artifacts_root)
    store.complete_execution_if_open(exec_id, {
        "status": status, "verdict": verdict,
        "completed_at": completed,
        "duration_ms": int((time.monotonic() - run_started) * 1000),
        "receipt_path": receipt_path})
    n_actions = 1 if record.get("sandbox") != "not-run" else 0
    _emit(store, exec_id, "observation", "judge",
          f"judged {n_actions} actions, snapshot missing, "
          f"{len(checks)} checks",
          correlation_id=exec_id)
    for check in checks:
        satisfied = check["satisfied"]
        _emit(store, exec_id, "condition", "judge",
              f"{check['check_id']}: "
              f"{'satisfied' if satisfied is True else 'failed' if satisfied is False else 'undecided'}",
              correlation_id=exec_id, ref_kind="check",
              ref_id=str(check["check_id"]))
    _emit(store, exec_id, "verdict", "judge",
          f"verdict {verdict} (run {result['status']})",
          correlation_id=exec_id)
    _emit(store, exec_id, "receipt", "worker",
          "receipt emitted" if receipt_path else "receipt unavailable",
          correlation_id=exec_id,
          ref_kind="receipt" if receipt_path else None,
          ref_id=receipt_path)
    return exec_id


def _write_receipt(store: Any, exec_id: str, result: Mapping[str, Any],
                   status: str, verdict: str, started: str,
                   completed: str, policy_log: Any,
                   artifacts_root: Any) -> Optional[str]:
    try:
        receipt = codecheck_module.build_result_receipt(result)
    except Exception:  # noqa: BLE001 — receipts never fail a run
        return None
    receipt["execution"]["status"] = status
    receipt["verification"]["verdict"] = verdict
    receipt["claim"] = (
        f"{WORKFLOW_ID} {DRIVER} run: {verdict}")
    receipt["policy_decisions"] = [
        {"action": d["action"], "decision": d["decision"]}
        for d in policy_log]
    try:
        if artifacts_root is not None:
            root = Path(artifacts_root)
        else:
            import tempfile

            root = Path(tempfile.gettempdir()) / "chimera-codeclaims"
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"{exec_id}.receipt.json"
        path.write_text(json.dumps(receipt, indent=2, sort_keys=True),
                        encoding="utf-8")
        return str(path)
    except OSError:
        return None
