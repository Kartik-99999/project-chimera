"""G20: bounded recovery — classify, authorize, retry, compensate.

A failed run is never edited: recovery creates NEW runs and
records every attempt. Only transient faults may retry (budget
3/run); unknown faults fail closed; compensation is supported
per workflow with idempotent effects and independent final
verification; everything else is manual (recorded, alerted,
never executed). Every recovery needs a Guard approval.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from recovery import classes as classes_module
from recovery import compensate as compensate_module
from recovery import plans as plans_module
# ruff: noqa: F811 — `server` is the imported live-server fixture;
# test parameters intentionally reuse its name for injection.
from tests.test_workbench_server import server  # noqa: F401
from workbench.store import Store


def _record(**over):
    base = {"status": "failed", "verdict": "unresolved",
            "error_type": "TimeoutError", "checks": []}
    base.update(over)
    return base


# -- classification ----------------------------------------------------


def test_classify_transient_needs_listed_error_and_clean_checks():
    out = classes_module.classify(_record())
    assert out["class"] == "transient"
    assert classes_module.retryable(out) is True


def test_classify_contradicting_check_is_permanent():
    out = classes_module.classify(_record(
        checks=[{"check_id": "P1", "satisfied": False}]))
    assert out["class"] == "permanent"
    assert classes_module.retryable(out) is False


def test_classify_unknown_error_fails_closed():
    out = classes_module.classify(_record(error_type="MysteryError"))
    assert out["class"] == "unknown"
    assert classes_module.retryable(out) is False


def test_classify_missing_error_fails_closed():
    out = classes_module.classify(_record(error_type=""))
    assert out["class"] == "unknown"
    assert classes_module.retryable(out) is False


def test_classify_cancelled_is_manual_never_retried():
    out = classes_module.classify(
        _record(status="cancelled", error_type="RunCancelledError"))
    assert out["class"] == "manual"
    assert classes_module.retryable(out) is False


def test_classify_success_is_none():
    out = classes_module.classify(
        _record(status="succeeded", verdict="verified-success",
                error_type=""))
    assert out["class"] == "none"
    assert classes_module.retryable(out) is False


def test_classify_live_run_raises():
    with pytest.raises(ValueError):
        classes_module.classify(_record(status="running"))


# -- plan validation ---------------------------------------------------


def test_validate_plan_accepts_minimal():
    plan = plans_module.validate_plan(
        {"strategy": "retry", "reason": "transient blip"})
    assert plan == {"strategy": "retry", "reason": "transient blip",
                    "approvals": {}}


def test_validate_plan_accepts_all_four_strategies():
    for strategy in ("retry", "compensate", "rollback", "manual"):
        plan = plans_module.validate_plan(
            {"strategy": strategy, "reason": "x"})
        assert plan["strategy"] == strategy


@pytest.mark.parametrize("raw", [
    None, [], "retry",
    {"strategy": "retry"},  # no reason
    {"strategy": "retry", "reason": "  "},  # blank reason
    {"strategy": "retry", "reason": "x" * 501},  # too long
    {"strategy": "explode", "reason": "x"},  # bad strategy
    {"strategy": "retry", "reason": "x", "extra": 1},  # unknown key
    {"strategy": "retry", "reason": "x", "approvals": []},  # bad type
    {"strategy": "retry", "reason": "x",
     "approvals": {"k": 1}},  # non-text token
])
def test_validate_plan_rejects(raw):
    with pytest.raises(plans_module.RecoveryError):
        plans_module.validate_plan(raw)


def test_plan_fingerprint_stable_and_sensitive():
    a = plans_module.validate_plan(
        {"strategy": "retry", "reason": "x"})
    b = plans_module.validate_plan(
        {"reason": "x", "strategy": "retry", "approvals": {}})
    c = plans_module.validate_plan(
        {"strategy": "retry", "reason": "y"})
    assert plans_module.plan_fingerprint(a) == \
        plans_module.plan_fingerprint(b)
    assert plans_module.plan_fingerprint(a) != \
        plans_module.plan_fingerprint(c)


# -- checkpoints and keys (store level) --------------------------------


@pytest.fixture()
def store(tmp_path):
    handle = Store(tmp_path / "r.db")
    try:
        yield handle
    finally:
        handle.close()


def _failed_run(store, **over):
    base = {"workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "status": "failed",
            "verdict": "unresolved", "error": "boom",
            "error_type": "TimeoutError",
            "submit_params_json": json.dumps(
                {"project_name": "Acme", "scenario": "normal"})}
    base.update(over)
    return store.create_execution(base)


def test_checkpoint_freezes_terminal_record(store):
    exec_id = _failed_run(store)
    frozen = plans_module.checkpoint(store, exec_id)
    assert frozen["exec_id"] == exec_id
    assert frozen["verdict"] == "unresolved"
    assert frozen["error_type"] == "TimeoutError"
    assert frozen["actions_count"] == 0


def test_checkpoint_refuses_live_and_unknown(store):
    live = store.create_execution(
        {"workflow_id": "create-project", "driver": "chimera",
         "scenario_id": "S-NORM", "status": "running"})
    with pytest.raises(plans_module.RecoveryError):
        plans_module.checkpoint(store, live)
    with pytest.raises(plans_module.RecoveryError):
        plans_module.checkpoint(store, "missing")


def test_recovery_keys_are_idempotent(store):
    exec_id = _failed_run(store)
    first = store.reserve_recovery_key("k1", exec_id, "retry:x")
    assert first["duplicate"] is False
    store.complete_recovery_key("k1", "applied", {"new_exec_id": "n"})
    second = store.reserve_recovery_key("k1", exec_id, "retry:x")
    assert second["duplicate"] is True
    assert second["status"] == "applied"


def test_attempt_lifecycle_and_retry_count(store):
    exec_id = _failed_run(store)
    assert store.count_recovery_retries(exec_id) == 0
    aid = store.create_recovery_attempt(
        {"exec_id": exec_id, "strategy": "retry",
         "status": "running"})
    assert store.count_recovery_retries(exec_id) == 1
    store.update_recovery_attempt(
        aid, {"status": "done", "new_exec_id": "n1"})
    rows = store.list_recovery_attempts(exec_id)
    assert [r["status"] for r in rows] == ["done"]
    # Refused attempts never consume the budget.
    store.create_recovery_attempt(
        {"exec_id": exec_id, "strategy": "retry",
         "status": "refused"})
    assert store.count_recovery_retries(exec_id) == 1


# -- compensation unit -------------------------------------------------


def test_compensation_definition_validates():
    from workbench import studio as studio_module

    definition = compensate_module.compensation_definition(
        "create-project")
    assert studio_module.validate_definition(
        {**definition, "environment": "demo"}) == []


def test_compensation_unsupported_raises():
    with pytest.raises(ValueError):
        compensate_module.compensation_definition("fill-contact-form")


def test_compensate_skips_already_applied(store):
    calls = []

    class _Executor:
        def submit(self, *args, **kwargs):
            calls.append((args, kwargs))
            return "never"

    exec_id = _failed_run(store)
    key = f"recover:{exec_id}:compensate:create-project"
    store.reserve_recovery_key(key, exec_id, "compensate")
    store.complete_recovery_key(
        key, "applied", {"exec_id": "old-run"})
    out = compensate_module.compensate(
        store, _Executor(),
        {"id": exec_id, "workflow_id": "create-project"}, "a1")
    assert out["skipped"] is True
    assert out["exec_id"] == "old-run"
    assert calls == []


def test_compensate_refuses_unverified_final_state(store,
                                                   monkeypatch):
    class _Executor:
        def submit(self, *args, **kwargs):
            return "run-x"

    monkeypatch.setattr(
        compensate_module, "_wait_terminal",
        lambda store, exec_id: {"verdict": "verified-failure"})
    exec_id = _failed_run(store)
    with pytest.raises(ValueError, match="did not verify"):
        compensate_module.compensate(
            store, _Executor(),
            {"id": exec_id, "workflow_id": "create-project"}, "a1")


def test_rollback_supported_only_for_disposable_env(store):
    from recovery import rollback as rollback_module

    assert rollback_module.SUPPORTED == {
        "create-project": ("demo", "empty")}
    with pytest.raises(ValueError, match="no disposable checkpoint"):
        rollback_module.rollback(
            store, None,
            {"id": "x", "workflow_id": "fill-contact-form"}, "a1")


def test_rollback_skips_already_restored(store):
    from recovery import rollback as rollback_module

    class _Executor:
        def submit(self, *args, **kwargs):
            raise AssertionError("must not execute")

    exec_id = _failed_run(store)
    key = f"recover:{exec_id}:rollback:demo:empty"
    store.reserve_recovery_key(key, exec_id, "rollback")
    store.complete_recovery_key(
        key, "applied", {"exec_id": "old-run"})
    out = rollback_module.rollback(
        store, _Executor(),
        {"id": exec_id, "workflow_id": "create-project"}, "a1")
    assert out["skipped"] is True
    assert out["exec_id"] == "old-run"


def test_rollback_restores_and_records(store, monkeypatch):
    from recovery import rollback as rollback_module

    monkeypatch.setattr(
        compensate_module, "run_reset_workflow",
        lambda store, executor: "run-r")
    submitted = []

    class _Executor:
        def submit(self, *args, **kwargs):
            submitted.append(True)
            return "run-r"

    exec_id = _failed_run(store)
    out = rollback_module.rollback(
        store, _Executor(),
        {"id": exec_id, "workflow_id": "create-project"}, "a1")
    assert out["skipped"] is False
    assert out["exec_id"] == "run-r"
    assert "rolled back demo to empty" in out["detail"]
    held = store.reserve_recovery_key(
        f"recover:{exec_id}:rollback:demo:empty", exec_id, "x")
    assert held["duplicate"] is True
    assert held["status"] == "applied"


def test_binding_is_single_source_for_recover(store):
    exec_id = _failed_run(store)
    bound = plans_module.binding(
        exec_id, {"strategy": "retry", "reason": "x"})
    assert bound["action"] == "recovery.execute"
    assert bound["scope"] == {"run": exec_id, "strategy": "retry"}
    assert bound["params"]["exec_id"] == exec_id
    assert bound["params"]["plan"] == bound["fingerprint"]
    with pytest.raises(plans_module.RecoveryError):
        plans_module.binding(exec_id, {"strategy": "retry"})


# -- HTTP: reads -------------------------------------------------------


def test_recoveries_reports_classification_and_budget(server):
    call, store = server
    exec_id = _failed_run(store)
    status, body = call(
        "GET", f"/api/workbench/executions/{exec_id}/recoveries")
    assert status == 200
    assert body["classification"]["class"] == "transient"
    assert body["retryable"] is True
    assert (body["retries_used"], body["retry_budget"]) == (0, 3)
    assert body["attempts"] == []
    status, _ = call("GET", "/api/workbench/executions/missing"
                            "/recoveries")
    assert status == 404


def test_recovery_binding_endpoint(server):
    call, store = server
    exec_id = _failed_run(store)
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/recovery-binding",
        {"plan": {"strategy": "manual", "reason": "look by hand"}})
    assert status == 200
    assert body["action"] == "recovery.execute"
    status, _ = call(
        "POST", "/api/workbench/executions/missing/recovery-binding",
        {"plan": {"strategy": "manual", "reason": "x"}})
    assert status == 404
    status, _ = call(
        "POST", f"/api/workbench/executions/{exec_id}/recovery-binding",
        {"plan": {"strategy": "manual"}})
    assert status == 400


# -- HTTP: recover -----------------------------------------------------


def _approve(call, exec_id, strategy, reason):
    """Real Guard flow: binding -> request -> approve -> token."""
    _, bound = call(
        "POST", f"/api/workbench/executions/{exec_id}/recovery-binding",
        {"plan": {"strategy": strategy, "reason": reason}})
    status, created = call("POST", "/api/workbench/approvals", {
        "action": bound["action"], "scope": bound["scope"],
        "params": bound["params"]})
    assert status == 201, created
    status, approved = call(
        "POST", f"/api/workbench/approvals/{created['id']}/approve",
        {"max_uses": 1})
    assert status == 200, approved
    return approved["token"]


def _wait(call, exec_id, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, body = call(
            "GET", f"/api/workbench/executions/{exec_id}")
        assert status == 200
        record = body["execution"]
        if record["status"] not in ("queued", "running", "paused"):
            return record
        time.sleep(0.05)
    raise AssertionError("execution never finished")


def test_recover_validates_target_and_plan(server):
    call, store = server
    exec_id = _failed_run(store)
    status, _ = call("POST", "/api/workbench/executions/missing/recover",
                     {"plan": {"strategy": "manual", "reason": "x"}})
    assert status == 404
    status, _ = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "manual"}})
    assert status == 400
    status, _ = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "manual", "reason": "x", "zzz": 1}})
    assert status == 400


def test_recover_refuses_live_run(server):
    call, store = server
    live = store.create_execution(
        {"workflow_id": "create-project", "driver": "chimera",
         "scenario_id": "S-NORM", "status": "running"})
    status, body = call(
        "POST", f"/api/workbench/executions/{live}/recover",
        {"plan": {"strategy": "manual", "reason": "x"}})
    assert status == 400
    assert "still open" in body["error"]


def test_recover_needs_approval_and_records_refusal(server):
    call, store = server
    exec_id = _failed_run(store)
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "manual", "reason": "no token"}})
    assert status == 200
    assert body["status"] == "refused"
    assert "approval" in body["detail"]
    attempts = store.list_recovery_attempts(exec_id)
    assert len(attempts) == 1
    assert attempts[0]["status"] == "refused"


def test_retry_transient_replays_params_as_new_run(server):
    call, store = server
    exec_id = _failed_run(store)
    before = store.get_execution(exec_id)
    token = _approve(call, exec_id, "retry", "timeout blip")
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "retry", "reason": "timeout blip"},
         "approval": token})
    assert status == 200, body
    assert body["status"] == "done"
    new_id = body["new_exec_id"]
    assert new_id != exec_id
    record = _wait(call, new_id)
    assert record["status"] not in ("queued", "running", "paused")
    # The new run replayed the stored submit params.
    assert record["project_name"] == "Acme"
    # The original is untouched: same verdict, error, status.
    after = store.get_execution(exec_id)
    assert after["status"] == before["status"] == "failed"
    assert after["verdict"] == before["verdict"] == "unresolved"
    assert after["error_type"] == "TimeoutError"
    attempts = store.list_recovery_attempts(exec_id)
    assert len(attempts) == 1
    assert attempts[0]["new_exec_id"] == new_id
    frozen = json.loads(attempts[0]["checkpoint_json"])
    assert frozen["verdict"] == "unresolved"


def test_retry_duplicate_returns_first_attempt(server):
    call, store = server
    exec_id = _failed_run(store)
    token = _approve(call, exec_id, "retry", "same plan twice")
    plan = {"strategy": "retry", "reason": "same plan twice"}
    status, first = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": plan, "approval": token})
    assert status == 200 and first["status"] == "done"
    # The identical plan needs no new approval: it returns the
    # first attempt instead of launching a duplicate run.
    status, second = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": plan})
    assert status == 200
    assert second["duplicate"] is True
    assert store.count_recovery_retries(exec_id) == 1
    _wait(call, first["new_exec_id"])


def test_retry_refuses_permanent_unknown_and_manual(server):
    call, store = server
    permanent = _failed_run(
        store, verdict="verified-failure", error_type="")
    store.replace_verification(
        permanent, [{"check_id": "P1", "satisfied": False,
                     "detail": "nope"}])
    unknown = _failed_run(store, error_type="MysteryError")
    manual = _failed_run(store, status="cancelled",
                         error_type="RunCancelledError")
    for exec_id, needle in ((permanent, "not retryable"),
                            (unknown, "not retryable"),
                            (manual, "not retryable")):
        token = _approve(call, exec_id, "retry", "should refuse")
        status, body = call(
            "POST",
            f"/api/workbench/executions/{exec_id}/recover",
            {"plan": {"strategy": "retry", "reason": "should refuse"},
             "approval": token})
        assert status == 200, body
        assert body["status"] == "refused", body
        assert needle in body["detail"]
    assert store.count_recovery_retries(permanent) == 0


def test_submit_params_redact_studio_secrets(tmp_path):
    from tests.test_studio import (
        FakeStudioPage,
        _baseline_factory,
        _chimera_factory,
        _wait_terminal,
    )
    from workbench.executor import Executor

    store = Store(tmp_path / "s.db")
    try:
        wid = store.create_studio_workflow(
            {"name": "Login", "environment": "demo",
             "env_params": {}})
        store.save_studio_version(wid, {
            "variables": [
                {"name": "pw", "label": "Password",
                 "secret": True}],
            "steps": [
                {"key": "go", "type": "navigate", "url": "demo"},
            ]})
        executor = Executor(
            store, tmp_path / "wb",
            chimera_factory=_chimera_factory(FakeStudioPage()),
            baseline_factory=_baseline_factory(FakeStudioPage()))
        exec_id = executor.submit(
            f"studio:{wid}", "chimera",
            {"variables": {"pw": "super-secret-pw"}})
        _wait_terminal(store, exec_id)
        record = store.get_execution(exec_id)
        blob = json.dumps(record)
        assert "super-secret-pw" not in blob
        assert json.loads(
            record["submit_params_json"])["variables"] == {
                "pw": "***"}
    finally:
        store.close()


def test_retry_refuses_redacted_secret_replay(server):
    call, store = server
    exec_id = store.create_execution({
        "workflow_id": "studio:deadbeef", "driver": "chimera",
        "scenario_id": "studio:demo:v1", "status": "failed",
        "verdict": "unresolved", "error": "boom",
        "error_type": "TimeoutError",
        "submit_params_json": json.dumps(
            {"variables": {"pw": "***"}, "version": 1})})
    token = _approve(call, exec_id, "retry", "secret replay")
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "retry", "reason": "secret replay"},
         "approval": token})
    assert status == 200
    assert body["status"] == "refused"
    assert "secret inputs" in body["detail"]


def test_retry_budget_exhausted(server):
    call, store = server
    exec_id = _failed_run(store)
    for _ in range(3):
        store.create_recovery_attempt(
            {"exec_id": exec_id, "strategy": "retry",
             "status": "done"})
    token = _approve(call, exec_id, "retry", "one too many")
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "retry", "reason": "one too many"},
         "approval": token})
    assert status == 200
    assert body["status"] == "refused"
    assert "budget exhausted" in body["detail"]


def test_manual_records_intent_alerts_and_runs_nothing(server):
    call, store = server
    exec_id = _failed_run(store)
    token = _approve(call, exec_id, "manual", "operator will inspect")
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "manual",
                  "reason": "operator will inspect"},
         "approval": token})
    assert status == 200
    assert body["status"] == "done"
    assert "new_exec_id" not in body
    attempts = store.list_recovery_attempts(exec_id)
    assert len(attempts) == 1
    assert "operator will inspect" in attempts[0]["detail"]
    alerts = store.list_alerts(page=1, page_size=100)["rows"]
    assert any("operator will inspect" in a["summary"]
               for a in alerts if a["kind"] == "policy")


def test_compensate_unsupported_workflow_refused(server):
    call, store = server
    exec_id = _failed_run(store, workflow_id="fill-contact-form")
    token = _approve(call, exec_id, "compensate", "undo it")
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "compensate", "reason": "undo it"},
         "approval": token})
    assert status == 200
    assert body["status"] == "refused"
    assert "no supported compensation" in body["detail"]


def test_cli_recover_runs_and_reports_refusal(server):
    call, store = server
    exec_id = _failed_run(store)
    root = Path(__file__).resolve().parent.parent

    def run_cli(*argv):
        return subprocess.run(
            [sys.executable, "-m", "chimera", *argv],
            capture_output=True, text=True, timeout=120,
            cwd=str(root))

    # Without a token the plan is refused: exit 1, JSON explains.
    done = run_cli("recover", exec_id, "--strategy", "manual",
                   "--reason", "cli no token", "--server", call.base)
    assert done.returncode == 1, done.stderr
    assert json.loads(done.stdout)["status"] == "refused"
    # With a token the same CLI records the manual recovery.
    token = _approve(call, exec_id, "manual", "cli token")
    done = run_cli("recover", exec_id, "--strategy", "manual",
                   "--reason", "cli token", "--approval", token,
                   "--server", call.base)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["status"] == "done"
    assert any("cli token" in (a.get("detail") or "")
               for a in store.list_recovery_attempts(exec_id))


def test_rollback_unsupported_workflow_refused(server):
    call, store = server
    exec_id = _failed_run(store, workflow_id="fill-contact-form")
    token = _approve(call, exec_id, "rollback", "undo it all")
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "rollback", "reason": "undo it all"},
         "approval": token})
    assert status == 200
    assert body["status"] == "refused"
    assert "no disposable checkpoint" in body["detail"]


def test_rollback_records_attempt_on_success(server, monkeypatch):
    # The reset machinery itself is proven by the compensate
    # browser test; here the seam is stubbed (same process) to
    # prove the HTTP attempt/key recording around it.
    monkeypatch.setattr(
        compensate_module, "run_reset_workflow",
        lambda store, executor: "run-r")
    call, store = server
    exec_id = _failed_run(store)
    token = _approve(call, exec_id, "rollback", "fresh demo")
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "rollback", "reason": "fresh demo"},
         "approval": token})
    assert status == 200, body
    assert body["status"] == "done"
    assert body["new_exec_id"] == "run-r"
    attempts = store.list_recovery_attempts(exec_id)
    assert len(attempts) == 1
    assert attempts[0]["strategy"] == "rollback"
    assert attempts[0]["new_exec_id"] == "run-r"


def test_refused_plan_can_be_approved_on_resubmit(server):
    # F1: a refusal must not tombstone the key — the same plan
    # with a token afterwards executes instead of "duplicating".
    call, store = server
    exec_id = _failed_run(store)
    plan = {"strategy": "manual", "reason": "refuse then approve"}
    status, first = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": plan})
    assert status == 200 and first["status"] == "refused"
    token = _approve(call, exec_id, "manual", "refuse then approve")
    status, second = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": plan, "approval": token})
    assert status == 200, second
    assert second["duplicate"] is False
    assert second["status"] == "done"
    attempts = store.list_recovery_attempts(exec_id)
    assert [a["status"] for a in attempts] == ["refused", "done"]


def test_duplicate_returns_prior_attempt_record(server):
    # F4: the duplicate answer carries the first attempt, not null.
    call, store = server
    exec_id = _failed_run(store)
    token = _approve(call, exec_id, "manual", "dup lookup")
    plan = {"strategy": "manual", "reason": "dup lookup"}
    status, first = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": plan, "approval": token})
    assert status == 200 and first["status"] == "done"
    status, second = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": plan})
    assert status == 200
    assert second["duplicate"] is True
    assert second["attempt"] is not None
    assert second["attempt"]["id"] == first["attempt_id"]


def test_recoveries_on_live_run_is_409(server):
    # F5: classification needs a terminal record; the API says so
    # as JSON instead of dropping the connection.
    call, store = server
    live = store.create_execution(
        {"workflow_id": "create-project", "driver": "chimera",
         "scenario_id": "S-NORM", "status": "running"})
    status, body = call(
        "GET", f"/api/workbench/executions/{live}/recoveries")
    assert status == 409
    assert "live" in body["error"]


def test_wrong_approval_token_is_refused(server):
    call, store = server
    exec_id = _failed_run(store)
    other = _failed_run(store)
    token = _approve(call, other, "manual", "bound elsewhere")
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/recover",
        {"plan": {"strategy": "manual", "reason": "wrong token"},
         "approval": token})
    assert status == 200
    assert body["status"] == "refused"
    assert "approval rejected" in body["detail"]
