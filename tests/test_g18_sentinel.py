"""G18: Sentinel runtime controls — pause, stop, workers, alerts,
streams, telemetry.

Slow studio flows (long waits) stand in for real running workers:
pausing, resuming, cancelling, and emergency-stopping them must
show true state at every step. HTTP endpoint tests live in
test_workbench_server.py; UI truthfulness in test_g17_studio_ui.py.
"""

import json
import time

import pytest

from workbench.executor import Executor
from workbench.store import Store


@pytest.fixture()
def live(tmp_path):
    store = Store(tmp_path / "w.db")
    executor = Executor(store, tmp_path / "wb")
    yield store, executor, tmp_path


def _slow_flow(store):
    wid = store.create_studio_workflow({
        "name": "Slow", "description": "",
        "environment": "demo", "env_params": {}})
    store.save_studio_version(wid, {"steps": [
        {"key": "go", "type": "navigate", "url": "demo"},
        {"key": "linger", "type": "wait", "condition": "visible",
         "selector": "#never-appears", "timeout_ms": 60000},
    ]})
    return wid


def _wait_status(store, exec_id, states, timeout=60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        record = store.get_execution(exec_id)
        if record["status"] in states:
            return record
        time.sleep(0.1)
    raise AssertionError(
        f"run {exec_id} never reached {states}")


def test_pause_resume_holds_at_step_boundary(live):
    store, executor, _ = live
    wid = _slow_flow(store)
    exec_id = executor.submit(f"studio:{wid}", "chimera",
                              {"variables": {}})
    try:
        _wait_status(store, exec_id, ("running",))
        assert executor.pause(exec_id, 120.0) is True
        assert store.get_execution(exec_id)["status"] == "paused"
        health = executor.workers()
        assert health["open_executions"] >= 1
        row = [w for w in health["workers"]
               if w["id"] == exec_id][0]
        assert row["status"] == "paused"
        assert row["paused"] is True
        assert executor.resume(exec_id) is True
        assert store.get_execution(exec_id)["status"] == "running"
    finally:
        executor.cancel(exec_id)
        _wait_status(store, exec_id,
                     ("cancelled", "failed", "error", "succeeded"))


def test_pause_refuses_non_studio_and_idle(live):
    store, executor, _ = live
    exec_id = executor.submit(
        "create-project", "chimera",
        {"project_name": "P", "scenario": "normal"})
    try:
        _wait_status(store, exec_id, ("running",))
        with pytest.raises(Exception, match="studio"):
            executor.pause(exec_id, 60.0)
        assert executor.resume(exec_id) is False
    finally:
        executor.cancel(exec_id)
        _wait_status(store, exec_id,
                     ("cancelled", "failed", "error", "succeeded"))


def test_pause_expiry_flips_row_back(live):
    store, executor, _ = live
    wid = _slow_flow(store)
    exec_id = executor.submit(f"studio:{wid}", "chimera",
                              {"variables": {}})
    try:
        _wait_status(store, exec_id, ("running",))
        assert executor.pause(exec_id, 5.0) is True
        record = _wait_status(store, exec_id, ("running",),
                              timeout=30.0)
        assert record["status"] == "running"
    finally:
        executor.cancel(exec_id)
        _wait_status(store, exec_id,
                     ("cancelled", "failed", "error", "succeeded"))


def test_cancel_stops_real_worker_and_frees_slot(live):
    store, executor, _ = live
    wid = _slow_flow(store)
    exec_id = executor.submit(f"studio:{wid}", "chimera",
                              {"variables": {}})
    _wait_status(store, exec_id, ("running",))
    assert executor.workers()["slots_held"] >= 1
    assert executor.cancel(exec_id) is True
    record = _wait_status(store, exec_id, ("cancelled",),
                          timeout=90.0)
    assert record["status"] == "cancelled"
    # Worker truly unwound: no token, no held slot, not open.
    # The row settles inside the worker's try; the slot/token
    # release in its finally can lag by a scheduling quantum
    # (observed on loaded CI), so await the unwind with a bound
    # instead of asserting instantly — a leaked slot still fails.
    deadline = time.monotonic() + 30.0
    while True:
        health = executor.workers()
        unwound = health["slots_held"] == 0 and all(
            w["id"] != exec_id for w in health["workers"])
        if unwound or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    assert health["slots_held"] == 0
    assert all(w["id"] != exec_id
               for w in health["workers"])


def test_emergency_stop_freezes_and_clears(live):
    from workbench.executor import ExecutorBusyError

    store, executor, _ = live
    wid = _slow_flow(store)
    exec_id = executor.submit(f"studio:{wid}", "chimera",
                              {"variables": {}})
    try:
        _wait_status(store, exec_id, ("running",))
        done = executor.emergency_stop("test stop")
        assert done["frozen"] is True
        assert exec_id in done["cancelled"]
        with pytest.raises(ExecutorBusyError, match="frozen"):
            executor.submit(f"studio:{wid}", "chimera",
                            {"variables": {}})
        _wait_status(store, exec_id, ("cancelled",), timeout=90.0)
        assert executor.emergency_clear() is True
        assert executor.emergency_clear() is False
        exec_id2 = executor.submit(
            f"studio:{wid}", "chimera", {"variables": {}})
        executor.cancel(exec_id2)
        _wait_status(store, exec_id2,
                     ("cancelled", "failed", "error", "succeeded"))
    finally:
        executor.emergency_clear()
        executor.cancel(exec_id)


def test_workers_reports_capacity_truthfully(live):
    store, executor, _ = live
    health = executor.workers()
    assert health["slots_total"] >= 1
    assert health["slots_free"] == health["slots_total"]
    assert health["open_executions"] == 0
    assert health["frozen"] is False
    assert health["workers"] == []


def test_alerts_record_prune_and_list(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        for i in range(1005):
            store.record_alert("error", "warn", f"boom {i}")
        page = store.list_alerts(page_size=200)
        assert page["total"] == 1000
        assert page["rows"][0]["summary"] == "boom 1004"
        with pytest.raises(ValueError):
            store.record_alert("nope", "warn", "x")
        with pytest.raises(ValueError):
            store.record_alert("error", "nope", "x")
        long_id = store.record_alert("denial", "critical", "x" * 500,
                                     ref_kind="run", ref_id="r1")
        assert long_id > 0
        assert len(store.list_alerts(
            page_size=1)["rows"][0]["summary"]) == 280
    finally:
        store.close()


def test_telemetry_opt_in_writes_redacted_jsonl(tmp_path, monkeypatch):
    path = tmp_path / "tele.jsonl"
    monkeypatch.setenv("WORKBENCH_TELEMETRY_FILE", str(path))
    store = Store(tmp_path / "w.db")
    executor = Executor(store, tmp_path / "wb")
    exec_id = executor.submit(
        "create-project", "chimera",
        {"project_name": "SecretName", "scenario": "normal"})
    _wait_status(store, exec_id,
                 ("succeeded", "failed", "error", "cancelled"),
                 timeout=120.0)
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0])
    assert event["id"] == exec_id
    assert event["workflow_id"] == "create-project"
    assert event["status"] in ("succeeded", "failed", "error")
    blob = json.dumps(event)
    assert "SecretName" not in blob
    assert "params" not in event


def test_telemetry_unset_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("WORKBENCH_TELEMETRY_FILE", raising=False)
    store = Store(tmp_path / "w.db")
    executor = Executor(store, tmp_path / "wb")
    exec_id = executor.submit(
        "create-project", "chimera",
        {"project_name": "P", "scenario": "normal"})
    _wait_status(store, exec_id,
                 ("succeeded", "failed", "error", "cancelled"),
                 timeout=120.0)
    assert list(tmp_path.glob("*.jsonl")) == []
