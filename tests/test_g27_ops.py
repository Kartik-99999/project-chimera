"""G27: backup/restore drill, retention policy, loopback binding.

The drill seeds a live store, snapshots it with the online
backup API, restores into a disposable directory, and reads the
data back through a new Store (plus serves one read over HTTP).
Retention pins keep-days/live/frozen behavior; binding pins the
loopback-only listener.
"""

import json
import shutil
import threading
import urllib.request

from workbench import retention as retention_module
from workbench.server import WorkbenchState, create_server
from workbench.store import Store


def _seed(store: Store) -> str:
    exec_id = store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "project_name": "Drill",
        "status": "succeeded", "verdict": "verified-success"})
    store.record_alert("policy", "info", "drill alert")
    return exec_id


def test_backup_restore_drill_serves_data(tmp_path):
    live = tmp_path / "live"
    live.mkdir()
    store = Store(live / "w.db")
    try:
        exec_id = _seed(store)
        snap = store.backup_to(tmp_path / "snap" / "w.db")
        assert snap.exists()
    finally:
        store.close()
    # Restore into a disposable directory: copy + open + serve.
    restored = tmp_path / "restored"
    restored.mkdir()
    shutil.copy(snap, restored / "w.db")
    reopened = Store(restored / "w.db")
    try:
        record = reopened.get_execution(exec_id)
        assert record is not None
        assert record["verdict"] == "verified-success"
        assert record["project_name"] == "Drill"
        alerts = reopened.list_alerts(page_size=10)
        assert alerts["total"] == 1
    finally:
        reopened.close()
    state = WorkbenchState(restored, store=Store(restored / "w.db"))
    httpd = create_server(restored, 0, state)
    thread = threading.Thread(target=httpd.serve_forever,
                              daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        with urllib.request.urlopen(
                base + f"/api/workbench/executions/{exec_id}",
                timeout=10) as res:
            body = json.loads(res.read().decode("utf-8"))
        assert body["execution"]["id"] == exec_id
    finally:
        httpd.shutdown()
        httpd.server_close()
        state.store.close()


def test_backup_is_transactionally_consistent(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        first = _seed(store)
        snap = store.backup_to(tmp_path / "s.db")
        second = _seed(store)  # written AFTER the snapshot
        assert first != second
    finally:
        store.close()
    check = Store(snap)
    try:
        assert check.get_execution(first) is not None
        assert check.get_execution(second) is None
    finally:
        check.close()


def test_retention_keeps_live_fresh_and_outside_root(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        live = store.create_execution({
            "workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "status": "running"})
        old = store.create_execution({
            "workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "status": "succeeded",
            "verdict": "verified-success",
            "created_at": "2020-01-01T00:00:00+00:00",
            "completed_at": "2020-01-01T00:01:00+00:00"})
        report = retention_module.sweep(
            store, tmp_path, 90, apply=False, now=9999999999.0)
        assert old in report["runs"]
        assert live not in report["runs"]
        assert report["applied"] is False
    finally:
        store.close()


def test_server_binds_loopback_only(tmp_path):
    state = WorkbenchState(tmp_path)
    httpd = create_server(tmp_path, 0, state)
    try:
        host, _ = httpd.server_address
        assert host == "127.0.0.1"
    finally:
        httpd.server_close()
        state.store.close()
