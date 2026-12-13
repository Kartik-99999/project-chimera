"""Recovery plans: validated, authorized, budgeted, recorded.

Entry point :func:`recover`: takes a terminal run, an UNTRUSTED
plan dict, and an optional approval token, and either refuses
with a recorded attempt or executes exactly one strategy:

- ``retry``: transient failures only, inside a 3-per-run budget,
  replaying the stored submit params as a NEW run (the original
  keeps its verdict forever). Double recovery reserves the same
  idempotency key and returns the first attempt instead of
  launching a duplicate.
- ``compensate``: supported reversible workflows only
  (``create-project`` demo reset today); each effect carries its
  own key so re-running skips applied effects, and the final
  state is verified independently.
- ``rollback``: restores a fixture-owned disposable environment
  to its known checkpoint (demo ``empty`` today); refused for
  anything shared, persistent, or irreversible.
- ``manual``: records the operator's stated intent, files an
  alert, executes nothing.

New policy action ``recovery.execute`` (default require-approval):
no recovery runs without an explicit operator decision.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Dict, List, Mapping, Optional

from guard import authz as authz_module
from recovery import classes as classes_module

MAX_RETRIES = 3
ACTION = "recovery.execute"


class RecoveryError(ValueError):
    pass


class RecoveryRefused(RecoveryError):
    """The plan is understood but forbidden (recorded, not run)."""


def validate_plan(raw: Any) -> Dict[str, Any]:
    """Strict plan validation (plans are untrusted input)."""
    if not isinstance(raw, Mapping):
        raise RecoveryError("plan must be an object")
    if set(raw) - {"strategy", "reason", "approvals"}:
        raise RecoveryError(
            f"plan has unknown keys "
            f"{sorted(set(raw) - {'strategy', 'reason', 'approvals'})}")
    strategy = raw.get("strategy")
    if strategy not in ("retry", "compensate", "rollback", "manual"):
        raise RecoveryError(
            "strategy must be retry|compensate|rollback|manual")
    reason = raw.get("reason")
    if not isinstance(reason, str) or not reason.strip() \
            or len(reason) > 500:
        raise RecoveryError(
            "reason must be 1..500 chars of operator intent")
    approvals = raw.get("approvals", {})
    if not isinstance(approvals, dict):
        raise RecoveryError("approvals must be an object")
    for key, token in approvals.items():
        if not isinstance(key, str) or not isinstance(token, str):
            raise RecoveryError("approvals must map text to text")
    return {"strategy": strategy, "reason": reason.strip(),
            "approvals": dict(approvals)}


def plan_fingerprint(plan: Mapping[str, Any]) -> str:
    canonical = json.dumps(dict(plan), sort_keys=True,
                           ensure_ascii=False,
                           separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def checkpoint(store: Any, exec_id: str) -> Dict[str, Any]:
    """Freeze the completed-prefix audit for a terminal run.

    Checkpoints never edit the run: they snapshot what finished
    (checks, actions count, version) so compensation targets the
    right effects and reviewers see exactly what recovery saw.
    """
    record = store.get_execution(exec_id)
    if record is None:
        raise RecoveryError(f"unknown execution {exec_id!r}")
    if record.get("status") in ("queued", "running", "paused"):
        raise RecoveryError("cannot checkpoint a live run")
    return {
        "exec_id": exec_id,
        "workflow_id": record.get("workflow_id"),
        "driver": record.get("driver"),
        "status": record.get("status"),
        "verdict": record.get("verdict"),
        "error_type": record.get("error_type"),
        "checks": [{"check_id": c.get("check_id"),
                    "satisfied": c.get("satisfied")}
                   for c in (record.get("checks") or [])],
        "actions_count": len(record.get("actions") or []),
    }


def binding(exec_id: str, raw_plan: Any) -> Dict[str, Any]:
    """The exact Guard binding a recovery plan must be approved
    under (single source: :func:`recover` authorizes against this)."""
    plan = validate_plan(raw_plan)
    fingerprint = plan_fingerprint(plan)
    return {
        "action": ACTION,
        "scope": {"run": exec_id, "strategy": plan["strategy"]},
        "params": {"exec_id": exec_id, "strategy": plan["strategy"],
                   "plan": fingerprint},
        "fingerprint": fingerprint}


def _guard(authz: Any, exec_id: str, plan: Mapping[str, Any],
           approval: Optional[str]) -> Optional[str]:
    """Run the recovery Guard check; refusal reason or None.

    Single source for the execute path. The duplicate path
    deliberately skips this check (see recover(): idempotent
    replays of already-authorized attempts need no fresh
    approval).
    """
    bound_all = binding(exec_id, plan)
    scope = bound_all["scope"]
    bound = bound_all["params"]
    decision = authz.decide(ACTION, scope)
    if decision.effect == "deny":
        return f"policy denies {ACTION}: {decision.reason}"
    if decision.effect == "require-approval":
        if not approval:
            return f"{ACTION} needs operator approval"
        try:
            authz.authorize(approval, ACTION, scope, bound)
        except authz_module.AuthzError as exc:
            return f"approval rejected: {exc}"
    return None


def recover(store: Any, executor: Any, authz: Any, exec_id: str,
            raw_plan: Any, approval: Optional[str] = None
            ) -> Dict[str, Any]:
    """Validate, authorize, and execute one recovery plan."""
    plan = validate_plan(raw_plan)
    record = store.get_execution(exec_id)
    if record is None:
        raise RecoveryError(f"unknown execution {exec_id!r}")
    if record.get("status") in ("queued", "running", "paused"):
        raise RecoveryError("run is still open; recovery needs a "
                            "terminal record")
    frozen = checkpoint(store, exec_id)
    strategy = plan["strategy"]
    # Idempotency first: the same plan twice returns the first
    # attempt instead of launching a duplicate recovery.
    fingerprint = plan_fingerprint(plan)
    key = f"recover:{exec_id}:{strategy}:{fingerprint[:16]}"
    owner = uuid.uuid4().hex
    effect = f"{strategy}:{record.get('workflow_id')}"
    held = store.reserve_recovery_key(
        key, exec_id, effect, owner=owner)
    if held.get("takeover"):
        # Crash recovery: the prior owner died mid-recovery. Its
        # attempt is marked (outcome UNKNOWN — never assumed),
        # and this resubmission re-drives only under the fresh
        # operator approval checked below. Nothing repeats
        # automatically: this call IS the explicit resubmission.
        _mark_orphaned(store, exec_id, fingerprint[:16], key)
    # Resubmission after a refusal works because every refusal
    # path releases the key (the refused attempt row stays as
    # audit); no tombstone branch is needed — key statuses are
    # only ever reserved/applied (no writer emits "skipped").
    if held["duplicate"]:
        # No Guard re-check here, deliberately: the duplicate
        # path never executes — it replays metadata of an
        # already-authorized attempt to the same loopback
        # operator (also readable via GET recoveries, which
        # takes no approval). Requiring a fresh approval would
        # defeat the idempotent client retry this key exists
        # for (pinned by
        # test_retry_duplicate_returns_first_attempt).
        return {"duplicate": True,
                "attempt": _prior_attempt(
                    store, exec_id, held, fingerprint),
                "key": key, "status": held["status"]}
    attempt_id = store.create_recovery_attempt({
        "exec_id": exec_id, "strategy": strategy,
        "status": "proposed",
        "detail": f"{fingerprint[:16]}: {plan['reason']}",
        "checkpoint_json": json.dumps(frozen),
    })

    def _refuse(reason: str) -> Dict[str, Any]:
        store.update_recovery_attempt(
            attempt_id, {"status": "refused", "detail": reason})
        store.release_recovery_key(key, owner=owner, fenced=True)
        return {"duplicate": False, "attempt_id": attempt_id,
                "status": "refused", "detail": reason}

    # Guard: every recovery is an explicit operator decision.
    refused = _guard(authz, exec_id, plan, approval)
    if refused is not None:
        return _refuse(refused)
    if strategy == "retry":
        return _retry(store, executor, record, plan, attempt_id,
                      key, owner)
    if strategy == "compensate":
        return _compensate(store, executor, record, plan,
                           attempt_id, key, owner)
    if strategy == "rollback":
        return _rollback(store, executor, record, plan,
                         attempt_id, key, owner)
    return _manual(store, attempt_id, key, plan, owner)


def _retry(store: Any, executor: Any, record: Mapping[str, Any],
           plan: Mapping[str, Any], attempt_id: str, key: str,
           owner: str) -> Dict[str, Any]:
    exec_id = str(record.get("id"))
    classification = classes_module.classify(record)
    if not classes_module.retryable(classification):
        return _finish_refused(
            store, attempt_id, key, owner,
            f"not retryable: {classification['class']} "
            f"({classification['reason']})")
    if store.count_recovery_retries(exec_id) >= MAX_RETRIES:
        return _finish_refused(
            store, attempt_id, key, owner,
            f"retry budget exhausted ({MAX_RETRIES}/run)")
    raw_params = record.get("submit_params_json")
    if not raw_params:
        return _finish_refused(
            store, attempt_id, key, owner,
            "no stored submit params; resubmit manually")
    try:
        params = json.loads(raw_params)
    except ValueError:
        return _finish_refused(
            store, attempt_id, key, owner,
            "stored submit params corrupt")
    if not isinstance(params, dict):
        return _finish_refused(
            store, attempt_id, key, owner,
            "stored submit params corrupt")
    if str(record.get("workflow_id", "")).startswith("studio:"):
        from workbench import studio as studio_module

        stored_vars = params.get("variables") or {}
        if isinstance(stored_vars, dict) and any(
                v == studio_module.REDACTED
                for v in stored_vars.values()):
            # Secrets never reach the disk, so a redacted replay
            # would submit "***" as the credential: refuse instead
            # of running with silently wrong inputs.
            return _finish_refused(
                store, attempt_id, key, owner,
                "run used secret inputs; resubmit manually with "
                "fresh credentials")
        params = {**params, "approvals": plan["approvals"]}
    # Authoritative budget gate: the atomic claim (not the
    # fast-path count above) decides, so concurrent retries
    # cannot both slip under a 2/3 reading.
    if not store.claim_retry_slot(attempt_id, exec_id,
                                  MAX_RETRIES):
        return _finish_refused(
            store, attempt_id, key, owner,
            f"retry budget exhausted ({MAX_RETRIES}/run)")
    try:
        new_id = executor.submit(
            str(record.get("workflow_id")),
            str(record.get("driver", "chimera")), params)
    except Exception as exc:  # noqa: BLE001 — recorded, not raised
        store.update_recovery_attempt(
            attempt_id, {"status": "error",
                         "detail": f"resubmit failed: {exc}"})
        store.release_recovery_key(key, owner=owner, fenced=True)
        return {"duplicate": False, "attempt_id": attempt_id,
                "status": "error", "detail": f"resubmit failed: {exc}"}
    _finish_applied(
        store, attempt_id, key, owner,
        {"attempt_id": attempt_id, "new_exec_id": new_id},
        f"retrying as {new_id}", exec_id=exec_id,
        new_exec_id=new_id)
    return {"duplicate": False, "attempt_id": attempt_id,
            "status": "done", "new_exec_id": new_id}


def _mark_orphaned(store: Any, exec_id: str, fp_prefix: str,
                   key: str) -> None:
    """Mark the attempt orphaned by a crashed recovery owner.

    Outcome UNKNOWN: the owner may have submitted the retry,
    applied some compensation effects, or died before any
    effect. The detail says exactly that so the operator
    checks for orphaned runs before resubmitting. Best effort:
    a missing attempt row (never created) is not an error.
    """
    try:
        prior = [a for a in store.list_recovery_attempts(exec_id)
                 if (a.get("detail") or "").startswith(fp_prefix)]
    except Exception:  # noqa: BLE001 — marking never blocks
        return
    for attempt in prior:
        if attempt.get("status") == "done":
            # Crash between the attempt update and the key
            # completion: the effect DID run, so the status
            # stands — but the resubmission re-drives, so the
            # done row is annotated with the duplicate risk.
            note = (" (note: plan key was never completed; a "
                    "later resubmission re-drove this plan — "
                    "check for a duplicate effect)")
            if note not in (attempt.get("detail") or ""):
                try:
                    store.update_recovery_attempt(
                        attempt["id"],
                        {"detail": (attempt.get("detail") or "")
                         + note})
                except Exception:  # noqa: BLE001 — never blocks
                    pass
            continue
        if attempt.get("status") not in ("proposed", "running"):
            continue
        try:
            store.update_recovery_attempt(
                attempt["id"],
                {"status": "error",
                 "detail": f"owner lost mid-recovery (key {key}): "
                           f"outcome unknown — the retry may or may "
                           f"not have submitted; check for orphaned "
                           f"runs before resubmitting"})
        except Exception:  # noqa: BLE001 — marking never blocks
            pass


def _finish_applied(store: Any, attempt_id: str, key: str,
                    owner: str, result: Dict[str, Any],
                    detail: str, exec_id: Optional[str] = None,
                    new_exec_id: Optional[str] = None
                    ) -> None:
    """Record success and complete the plan key (fenced).

    On a lost fencing race (we held past the lease and a taker
    re-drove while our effect ran) the attempt is flagged and
    an alert is filed: our effect ran AND a duplicate may
    exist. Never silently double.
    """
    update: Dict[str, Any] = {"status": "done", "detail": detail}
    if new_exec_id is not None:
        update["new_exec_id"] = new_exec_id
    store.update_recovery_attempt(attempt_id, update)
    if store.complete_recovery_key(
            key, "applied", result, owner=owner, fenced=True):
        return
    store.update_recovery_attempt(attempt_id, {
        "detail": detail + " WARNING: plan key was taken over "
                  "mid-flight (slow owner); a duplicate effect "
                  "may exist — investigate before resubmitting"})
    try:
        store.record_alert(
            "error", "warn",
            f"recovery key {key} taken over mid-flight: "
            f"possible duplicate effect (attempt {attempt_id})",
            ref_kind="run" if exec_id else None,
            ref_id=exec_id)
    except Exception:  # noqa: BLE001 — alerting never blocks
        pass


def _prior_attempt(store: Any, exec_id: str, held: Mapping[str, Any],
                   fingerprint: str) -> Optional[Dict[str, Any]]:
    """Resolve the first attempt behind a duplicate key."""
    prior = store.list_recovery_attempts(exec_id)
    try:
        result = json.loads(held.get("result_json") or "{}")
    except ValueError:
        result = {}
    target = result.get("attempt_id")
    if target:
        match = next(
            (a for a in prior if a.get("id") == target), None)
        if match is not None:
            return match
    # In-flight attempts have no completion record yet; their
    # detail still carries the plan fingerprint prefix.
    return next(
        (a for a in prior
         if (a.get("detail") or "").startswith(fingerprint[:16])),
        None)


def _finish_refused(store: Any, attempt_id: str, key: str,
                    owner: str, reason: str) -> Dict[str, Any]:
    store.update_recovery_attempt(
        attempt_id, {"status": "refused", "detail": reason})
    store.release_recovery_key(key, owner=owner, fenced=True)
    return {"duplicate": False, "attempt_id": attempt_id,
            "status": "refused", "detail": reason}


def _compensate(store: Any, executor: Any, record: Mapping[str, Any],
                plan: Mapping[str, Any], attempt_id: str, key: str,
                owner: str) -> Dict[str, Any]:
    from recovery import compensate as compensate_module

    workflow_id = str(record.get("workflow_id", ""))
    if workflow_id not in compensate_module.SUPPORTED:
        return _finish_refused(
            store, attempt_id, key, owner,
            f"no supported compensation for {workflow_id}")
    store.update_recovery_attempt(attempt_id, {"status": "running"})
    try:
        outcome = compensate_module.compensate(
            store, executor, record, attempt_id)
    except Exception as exc:  # noqa: BLE001 — recorded, not raised
        store.update_recovery_attempt(
            attempt_id, {"status": "error",
                         "detail": f"compensation failed: {exc}"})
        store.release_recovery_key(key, owner=owner, fenced=True)
        return {"duplicate": False, "attempt_id": attempt_id,
                "status": "error", "detail": f"compensation failed: {exc}"}
    _finish_applied(
        store, attempt_id, key, owner,
        {**outcome, "attempt_id": attempt_id},
        outcome.get("detail", ""),
        exec_id=str(record.get("id")),
        new_exec_id=outcome.get("exec_id"))
    return {"duplicate": False, "attempt_id": attempt_id,
            "status": "done",
            "new_exec_id": outcome.get("exec_id"), **outcome}


def _rollback(store: Any, executor: Any, record: Mapping[str, Any],
              plan: Mapping[str, Any], attempt_id: str, key: str,
              owner: str) -> Dict[str, Any]:
    from recovery import rollback as rollback_module

    workflow_id = str(record.get("workflow_id", ""))
    if workflow_id not in rollback_module.SUPPORTED:
        return _finish_refused(
            store, attempt_id, key, owner,
            f"no disposable checkpoint to roll back for "
            f"{workflow_id}")
    store.update_recovery_attempt(attempt_id, {"status": "running"})
    try:
        outcome = rollback_module.rollback(
            store, executor, record, attempt_id)
    except Exception as exc:  # noqa: BLE001 — recorded, not raised
        store.update_recovery_attempt(
            attempt_id, {"status": "error",
                         "detail": f"rollback failed: {exc}"})
        store.release_recovery_key(key, owner=owner, fenced=True)
        return {"duplicate": False, "attempt_id": attempt_id,
                "status": "error", "detail": f"rollback failed: {exc}"}
    _finish_applied(
        store, attempt_id, key, owner,
        {**outcome, "attempt_id": attempt_id},
        outcome.get("detail", ""),
        exec_id=str(record.get("id")),
        new_exec_id=outcome.get("exec_id"))
    return {"duplicate": False, "attempt_id": attempt_id,
            "status": "done",
            "new_exec_id": outcome.get("exec_id"), **outcome}


def _manual(store: Any, attempt_id: str, key: str,
            plan: Mapping[str, Any], owner: str) -> Dict[str, Any]:
    detail = f"manual recovery recorded: {plan['reason']}"
    _finish_applied(
        store, attempt_id, key, owner,
        {"attempt_id": attempt_id, "manual": plan["reason"]},
        detail)
    try:
        store.record_alert(
            "policy", "warn",
            f"manual recovery proposed: {plan['reason']}"[:280])
    except Exception:  # noqa: BLE001 — alerting never blocks
        pass
    return {"duplicate": False, "attempt_id": attempt_id,
            "status": "done", "detail": detail}


#: Default reap lease — must equal
#: ``workbench.store.RECOVERY_KEY_LEASE_S`` (pinned by test;
#: plans takes any store, so the value is copied, not imported).
REAP_LEASE_S = 600.0


def reap_stale_recovery_keys(store: Any,
                             ttl_s: float = REAP_LEASE_S
                             ) -> List[str]:
    """Release abandoned recovery reservations (operator cleanup).

    For each stale ``reserved`` key: take it over through the
    same single-winner CAS as :func:`recover`, mark the orphaned
    attempt (outcome unknown), and release the key so the plan
    may be resubmitted explicitly. Reaping NEVER executes a
    recovery itself — resubmission needs a fresh operator
    decision + approval. Returns the reaped key ids. Safe to run
    concurrently with live recoveries (takeover losers skip).
    """
    reaped: List[str] = []
    for row in store.list_stale_recovery_keys(ttl_s):
        owner = uuid.uuid4().hex
        try:
            held = store.reserve_recovery_key(
                row["key"], row["exec_id"], row["effect"],
                owner=owner, ttl_s=ttl_s)
        except Exception:  # noqa: BLE001 — next candidate
            continue
        if not held.get("takeover"):
            continue
        parts = str(row["key"]).split(":")
        fp_prefix = parts[3] if len(parts) == 4 else ""
        if fp_prefix:
            _mark_orphaned(store, row["exec_id"], fp_prefix,
                           row["key"])
        try:
            store.release_recovery_key(
                row["key"], owner=owner, fenced=True)
        except Exception:  # noqa: BLE001 — next candidate
            continue
        reaped.append(row["key"])
    return reaped
