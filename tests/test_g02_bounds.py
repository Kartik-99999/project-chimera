"""G02: execution resource bounds and worker recovery.

Bounded admission (submit-level + HTTP 503), bounded handler
concurrency, per-run artifact accounting with a cap, the watchdog
ladder (cooperative stop -> browser-tree kill -> bounded wait), and
fencing of late writes. The real-Chromium wedge test at the bottom is
the G02 gate demonstration: a wedged worker is actually terminated,
its slot recovers automatically, and a subsequent job runs.
"""

import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from tests.test_workbench_executor import (
    _fake_baseline_factory,
    _fake_chimera_factory,
    _wait_terminal,
)
from workbench import proctree as proctree_module
from workbench.executor import Executor, ExecutorBusyError
from workbench.server import WorkbenchState, create_server
from workbench.store import Store


def _ok_project(name, url=None, trace_dir=None, cancel=None,
                observe=None, browser_factory=None):
    browser, context, wrapped = browser_factory(object())
    wrapped.goto(url)
    wrapped.get_by_label("Project Name").fill(name)
    wrapped.get_by_role("button", name="Create Project").click()
    observation = observe(wrapped) if observe else None
    trace_dir = Path(trace_dir)
    trace_dir.mkdir(parents=True, exist_ok=True)
    trace_path = trace_dir / "agent-run.json"
    trace_path.write_text(json.dumps({
        "run_id": "agent-run", "events": [
            {"sequence_number": 1, "timestamp": None,
             "event_type": "run_started", "action_type": None},
            {"sequence_number": 2,
             "timestamp": "2026-10-30T10:00:01.000Z",
             "event_type": "action", "action_type": "navigate",
             "action_outcome": "ok",
             "evidence_references": ["target=demo-url"]},
        ]}), encoding="utf-8")
    context.close()
    browser.close()
    return {"success": True, "status": "succeeded",
            "project_name": name, "error": None,
            "trace_path": str(trace_path), "run_id": "agent-run",
            "observation": observation}


def _executor(store, root, **kwargs):
    kwargs.setdefault("chimera_factory", _fake_chimera_factory)
    kwargs.setdefault("baseline_factory", _fake_baseline_factory)
    return Executor(store, root, **kwargs)


def _submit(ex):
    return ex.submit("create-project", "chimera",
                     {"project_name": "Acme", "scenario": "normal"})


# -- admission -----------------------------------------------------------


def test_admission_rejects_when_full(tmp_path, monkeypatch):
    store = Store(tmp_path / "w.db")
    try:
        gate = threading.Event()

        def blocked(name, **kwargs):
            assert gate.wait(30)
            return _ok_project(name, **kwargs)

        monkeypatch.setattr("workbench.executor.create_project", blocked)
        ex = _executor(store, tmp_path / "wb", max_workers=1,
                       max_queued=0)
        first = _submit(ex)
        with pytest.raises(ExecutorBusyError, match="server busy"):
            _submit(ex)
        assert store.count_open_executions() == 1
        gate.set()
        assert _wait_terminal(store, first)["status"] == "succeeded"
        # Admission recovers once the run settles.
        second = _submit(ex)
        assert _wait_terminal(store, second)["status"] == "succeeded"
    finally:
        store.close()


def test_admission_falls_back_when_count_fails(tmp_path, monkeypatch):
    """G06/m7: a failing COUNT query estimates from live worker
    tokens instead of skipping admission (fail closed, not open)."""
    store = Store(tmp_path / "w.db")
    try:
        gate = threading.Event()

        def blocked(name, **kwargs):
            assert gate.wait(30)
            return _ok_project(name, **kwargs)

        monkeypatch.setattr("workbench.executor.create_project", blocked)

        def _boom():
            raise RuntimeError("count query hiccup")

        monkeypatch.setattr(store, "count_open_executions", _boom)
        ex = _executor(store, tmp_path / "wb", max_workers=1,
                       max_queued=0)
        first = _submit(ex)
        with pytest.raises(ExecutorBusyError, match="server busy"):
            _submit(ex)
        gate.set()
        assert _wait_terminal(store, first)["status"] == "succeeded"
    finally:
        store.close()


def test_reap_covers_more_than_one_page(tmp_path):
    """G06/M4: restart reaping converges over >200 orphaned rows
    (page-1 refetch, not page++ which would skip survivors)."""
    store = Store(tmp_path / "w.db")
    try:
        for i in range(250):
            store.create_execution({
                "workflow_id": "create-project", "driver": "chimera",
                "scenario_id": "s", "trial_kind": "adhoc",
                "status": "running" if i % 2 else "queued",
                "verdict": "pending"})
        assert store.count_open_executions() == 250
        Executor(store, tmp_path / "wb")
        assert store.count_open_executions() == 0
    finally:
        store.close()


def test_flood_submit_bound_is_exact(tmp_path, monkeypatch):
    store = Store(tmp_path / "w.db")
    try:
        gate = threading.Event()

        def blocked(name, **kwargs):
            assert gate.wait(30)
            return _ok_project(name, **kwargs)

        monkeypatch.setattr("workbench.executor.create_project", blocked)
        # max_inflight = 1 worker + 2 queued = 3.
        ex = _executor(store, tmp_path / "wb", max_workers=1,
                       max_queued=2)
        admitted = [_submit(ex)]
        results: list = []
        barrier = threading.Barrier(9)

        def flood():
            barrier.wait()
            try:
                results.append(("ok", _submit(ex)))
            except ExecutorBusyError:
                results.append(("busy", None))

        threads = [threading.Thread(target=flood)
                   for _ in range(8)]
        for t in threads:
            t.start()
        barrier.wait()  # release together with the 8 flooders
        for t in threads:
            t.join(timeout=30)
        assert all(not t.is_alive() for t in threads)
        admitted += [i for kind, i in results if kind == "ok"]
        rejected = sum(1 for kind, _ in results if kind == "busy")
        # Exact: no overshoot from the race, no under-admit either.
        assert (len(admitted), rejected) == (3, 6)
        assert store.count_open_executions() == 3
        gate.set()
        for exec_id in admitted:
            assert _wait_terminal(store, exec_id)["status"] == \
                "succeeded"
        assert store.count_open_executions() == 0
    finally:
        store.close()


def _http_call(base, method, path, body=None):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data,
                                 headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"raw": raw}


def test_submit_maps_busy_to_503(tmp_path, monkeypatch):
    store = Store(tmp_path / "w.db")
    try:
        gate = threading.Event()

        def blocked(name, **kwargs):
            assert gate.wait(30)
            return _ok_project(name, **kwargs)

        monkeypatch.setattr("workbench.executor.create_project", blocked)
        ex = _executor(store, tmp_path / "wb", max_workers=1,
                       max_queued=0)
        state = WorkbenchState(tmp_path, store=store, executor=ex)
        httpd = create_server(tmp_path, 0, state, static_dir=tmp_path)
        thread = threading.Thread(target=httpd.serve_forever,
                                  daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            body = {"workflow_id": "create-project", "driver": "chimera",
                    "params": {"project_name": "A",
                               "scenario": "normal"}}
            assert _http_call(base, "POST", "/api/workbench/executions",
                              body)[0] == 201
            status, payload = _http_call(
                base, "POST", "/api/workbench/executions", body)
            assert status == 503
            assert "server busy" in payload["error"]
        finally:
            gate.set()
            httpd.shutdown()
            httpd.server_close()
    finally:
        store.close()


def test_handler_slots_reject_flood_with_503(tmp_path, monkeypatch):
    store = Store(tmp_path / "w.db")
    try:
        ex = _executor(store, tmp_path / "wb")
        state = WorkbenchState(tmp_path, store=store, executor=ex)
        httpd = create_server(tmp_path, 0, state, static_dir=tmp_path)
        # Drain every handler slot, then ask for one more with a
        # short wait: the excess request gets an explicit 503, not a
        # parked thread.
        monkeypatch.setattr(
            "workbench.server.Handler.SLOT_WAIT_S", 0.1)
        for _ in range(32):
            assert httpd.handler_slots.acquire(blocking=False)
        thread = threading.Thread(target=httpd.serve_forever,
                                  daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            status, _ = _http_call(base, "GET", "/api/workbench/health")
            assert status == 503
        finally:
            httpd.shutdown()
            httpd.server_close()
    finally:
        store.close()


# -- cancel / fencing ----------------------------------------------------


def test_cancel_terminal_is_noop_and_late_writes_refused(
        tmp_path, monkeypatch):
    store = Store(tmp_path / "w.db")
    try:
        monkeypatch.setattr("workbench.executor.create_project",
                            _ok_project)
        ex = _executor(store, tmp_path / "wb")
        exec_id = _submit(ex)
        record = _wait_terminal(store, exec_id)
        assert record["status"] == "succeeded"
        assert ex.cancel(exec_id) is False
        # Cancellation cannot resurrect a terminal job, and the
        # conditional settle refuses every late write.
        assert store.complete_execution_if_open(
            exec_id, {"status": "cancelled"}) is False
        after = store.get_execution(exec_id)
        assert (after["status"], after["verdict"]) == (
            record["status"], record["verdict"])
    finally:
        store.close()


def test_queued_cancel_settles_without_touching_runner(
        tmp_path, monkeypatch):
    store = Store(tmp_path / "w.db")
    try:
        gate = threading.Event()

        def blocked(name, **kwargs):
            assert gate.wait(30)
            return _ok_project(name, **kwargs)

        monkeypatch.setattr("workbench.executor.create_project", blocked)
        ex = _executor(store, tmp_path / "wb", max_workers=1,
                       max_queued=2)
        first = _submit(ex)
        queued = _submit(ex)
        assert ex.cancel(queued) is True
        record = _wait_terminal(store, queued)
        assert record["status"] == "cancelled"
        assert record["verdict"] == "insufficient-evidence"
        assert record["error_type"] == "RunCancelledError"
        assert ex.cancel(queued) is False
        gate.set()
        assert _wait_terminal(store, first)["status"] == "succeeded"
    finally:
        store.close()


# -- artifact accounting -------------------------------------------------


def _sealed_total(record):
    total = 0
    for key in ("trace_path", "snapshot_path", "actions_path",
                "screenshot_path", "seal_path"):
        path = record.get(key)
        if path:
            total += Path(path).stat().st_size
    bundle = record.get("bundle_path")
    if bundle:
        total += sum(p.stat().st_size for p in Path(bundle).iterdir()
                     if p.is_file())
    return total


def test_artifact_bytes_accounted(tmp_path, monkeypatch):
    store = Store(tmp_path / "w.db")
    try:
        monkeypatch.setattr("workbench.executor.create_project",
                            _ok_project)
        ex = _executor(store, tmp_path / "wb")
        record = _wait_terminal(store, _submit(ex))
        assert record["status"] == "succeeded"
        assert record["artifact_bytes"] == _sealed_total(record) > 0
    finally:
        store.close()


def test_artifact_cap_breach_fails_but_preserves_evidence(
        tmp_path, monkeypatch):
    store = Store(tmp_path / "w.db")
    try:
        monkeypatch.setattr("workbench.executor.create_project",
                            _ok_project)
        monkeypatch.setattr(
            "workbench.executor.MAX_ARTIFACT_BYTES_PER_RUN", 10)
        ex = _executor(store, tmp_path / "wb")
        record = _wait_terminal(store, _submit(ex))
        assert record["status"] == "failed"
        assert record["verdict"] == "insufficient-evidence"
        assert record["error_type"] == "ArtifactBudgetError"
        assert record["failure_category"] == "artifact-over-cap"
        assert "artifact budget exceeded" in record["error"]
        assert record["artifact_bytes"] == _sealed_total(record) > 10
        # The evidence is preserved and sealed, not deleted.
        assert Path(record["seal_path"]).is_file()
        assert Path(record["trace_path"]).is_file()
    finally:
        store.close()


def test_migration_adds_artifact_bytes(tmp_path):
    path = tmp_path / "w.db"
    store = Store(path)
    exec_id = store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "s", "trial_kind": "adhoc",
        "status": "succeeded", "verdict": "verified-success"})
    store.close()
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE executions DROP COLUMN artifact_bytes")
    conn.commit()
    conn.close()
    store = Store(path)
    try:
        cols = [r[1] for r in store._conn.execute(
            "PRAGMA table_info(executions)").fetchall()]
        assert "artifact_bytes" in cols
        old = store.get_execution(exec_id)
        assert old["status"] == "succeeded"
        assert old["artifact_bytes"] is None
    finally:
        store.close()


# -- watchdog ladder -----------------------------------------------------


def test_timeout_settles_nonbrowser_wedge_and_reports(
        tmp_path, monkeypatch):
    store = Store(tmp_path / "w.db")
    try:
        def wedge_forever(name, **kwargs):
            # Ignores the token: a non-browser wedge. Sleeps past any
            # suite duration (daemon: dies with the process) so the
            # parked thread never wakes mid-suite and touches a
            # closed store.
            time.sleep(3600)
            raise AssertionError("unreachable")

        monkeypatch.setattr("workbench.executor.create_project",
                            wedge_forever)
        ex = _executor(store, tmp_path / "wb", max_workers=1,
                       max_queued=1, run_timeout_s=0.5,
                       kill_grace_s=0.2, await_worker_s=1.0)
        exec_id = _submit(ex)
        record = _wait_terminal(store, exec_id, timeout=15)
        assert record["status"] == "failed"
        assert record["error_type"] == "RunTimeoutError"
        assert record["failure_category"] == "run-timeout"
        assert "wall-clock budget" in record["error"]
        # Nothing was tracked (fake factory spawns nothing), so the
        # kill is a healthy no-op and the report says exactly that.
        # The kill fires one grace after the settle: poll for it.
        report = None
        deadline = time.time() + 10
        while time.time() < deadline and report is None:
            report = ex.kill_report(exec_id)
            time.sleep(0.05)
        assert report is not None
        assert report["supported"] is True
        assert report["signalled"] == []
        assert report["survivors"] == []
        # The terminal row frees admission even though the wedged
        # thread itself is parked until process exit.
        assert store.count_open_executions() == 0
        # The monitor gives up (bounded wait) instead of spinning.
        deadline = time.time() + 10
        while time.time() < deadline:
            alive = [t for t in threading.enumerate()
                     if t.name == f"workbench-mon-{exec_id[:8]}"
                     and t.is_alive()]
            if not alive:
                break
            time.sleep(0.05)
        else:
            raise AssertionError("monitor never gave up")
    finally:
        store.close()


# -- proctree ------------------------------------------------------------


def _tracked(pid):
    table = proctree_module.proc_table()
    starts = proctree_module.proc_starts([pid])
    return proctree_module.TrackedProc(
        pid=pid, comm=table[pid][1], ppid=os.getpid(),
        started=starts.get(pid))


def test_proctree_kills_verified_tree_and_reaps():
    table = proctree_module.proc_table()
    assert table, "process listing works on this platform"
    assert isinstance(proctree_module.direct_children(), dict)
    # Recorded identity + lineage authorizes the kill; the command
    # NAME is deliberately not gated (the real driver reports
    # "node" on macOS but "MainThread" on Linux, so any name gate
    # false-positives on some platform — found via CI).
    victim = subprocess.Popen(["sleep", "60"])
    try:
        report = proctree_module.kill_tree([_tracked(victim.pid)],
                                           grace_s=0.5)
        assert report["supported"] is True
        assert report["signalled"] == [victim.pid]
        assert report["survivors"] == []
        assert victim.wait(timeout=10) is not None
    finally:
        if victim.poll() is None:
            victim.kill()
            victim.wait()


def test_proctree_refuses_stale_identity():
    # Stale command (PID recycled or comm changed): refused, and
    # the live process survives.
    other = subprocess.Popen(["sleep", "60"])
    try:
        report = proctree_module.kill_tree(
            [proctree_module.TrackedProc(pid=other.pid,
                                         comm="chrome-bogus",
                                         ppid=os.getpid())],
            grace_s=0.1)
        assert report["refused"] == [other.pid]
        assert report["signalled"] == []
        assert other.poll() is None
    finally:
        other.terminate()
        other.wait()
    # Correct command but stale start-time (PID recycled by a
    # same-named process): refused as well.
    again = subprocess.Popen(["sleep", "60"])
    try:
        recorded = _tracked(again.pid)
        stale = proctree_module.TrackedProc(
            pid=recorded.pid, comm=recorded.comm,
            ppid=recorded.ppid, started="bogus-start")
        report = proctree_module.kill_tree([stale], grace_s=0.1)
        assert report["refused"] == [again.pid]
        assert again.poll() is None
    finally:
        again.terminate()
        again.wait()


def _spawn_tree():
    """A recorded root with one UNRECORDED grandchild (sweep test)."""
    launcher = subprocess.Popen(
        [sys.executable, "-c",
         "import subprocess, time; "
         "subprocess.Popen(['sleep', '60']); time.sleep(60)"])
    deadline = time.time() + 10
    while time.time() < deadline:
        table = proctree_module.proc_table()
        kids = [p for p, (pp, _c) in table.items()
                if pp == launcher.pid]
        if kids:
            return launcher, kids[0]
        time.sleep(0.05)
    launcher.terminate()
    launcher.wait()
    raise AssertionError("launcher never forked")


def test_proctree_sweep_gate_for_unrecorded_helpers(monkeypatch):
    # The unrecorded grandchild has no identity on file, so the
    # browser-name gate is its only protection: a non-browser name
    # survives the sweep while the recorded root still dies.
    launcher, grandchild = _spawn_tree()
    try:
        table = proctree_module.proc_table()
        assert "sleep" in table[grandchild][1]
        report = proctree_module.kill_tree(
            [_tracked(launcher.pid)], grace_s=0.5)
        assert report["signalled"] == [launcher.pid]
        assert launcher.wait(timeout=10) is not None
        assert grandchild not in report.get("signalled", [])
        # Still alive (reparented): the sweep refused it. A live PID
        # cannot have been recycled, so kill(0) proves survival.
        os.kill(grandchild, 0)
    finally:
        if launcher.poll() is None:
            launcher.kill()
            launcher.wait()
        try:
            os.kill(grandchild, 9)
        except ProcessLookupError:
            pass
    # ... while a killable-named unrecorded helper IS swept.
    monkeypatch.setattr(proctree_module, "_KILLABLE_COMMS",
                        proctree_module._KILLABLE_COMMS + ("sleep",))
    launcher2, grandchild2 = _spawn_tree()
    try:
        report = proctree_module.kill_tree(
            [_tracked(launcher2.pid)], grace_s=0.5)
        assert launcher2.pid in report["signalled"]
        assert grandchild2 in report["signalled"]
        assert report["survivors"] == []
    finally:
        if launcher2.poll() is None:
            launcher2.kill()
            launcher2.wait()
        try:
            os.kill(grandchild2, 9)
        except ProcessLookupError:
            pass


# -- G02 gate: real wedged browser is terminated, slot recovers ---------


def _blackhole():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]

    def serve():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            # Accept and hold: the client wedges in "load".
            threading.Thread(target=lambda c=conn: time.sleep(300),
                             daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    return srv, f"http://127.0.0.1:{port}/"


def test_wedged_browser_killed_and_slot_recovers(tmp_path, monkeypatch):
    """Gate demo: wedge -> SIGTERM/SIGKILL -> unwind -> next job runs."""
    from playwright.sync_api import sync_playwright

    srv, blackhole = _blackhole()
    store = Store(tmp_path / "w.db")
    try:
        def wedge_browser(name, url=None, trace_dir=None, cancel=None,
                          observe=None, browser_factory=None):
            assert browser_factory is not None
            with sync_playwright() as pw:
                browser, context, page = browser_factory(pw)
                try:
                    page.goto(blackhole, timeout=600_000)
                finally:
                    for close in (context.close, browser.close):
                        try:
                            close()
                        except Exception:  # noqa: BLE001 — dead tree
                            pass
            raise AssertionError("goto returned from a black hole")

        monkeypatch.setattr("workbench.executor.create_project",
                            wedge_browser)
        # Real Chromium factory (None): the run launches an actual
        # browser tree for the watchdog to terminate.
        ex = Executor(store, tmp_path / "wb",
                      baseline_factory=_fake_baseline_factory,
                      max_workers=1, max_queued=1, run_timeout_s=3.0,
                      kill_grace_s=1.0, await_worker_s=15.0)
        wedged = _submit(ex)
        record = _wait_terminal(store, wedged, timeout=40)
        assert record["status"] == "failed"
        assert record["error_type"] == "RunTimeoutError"
        # The kill fires one grace after the settle: poll for it.
        report = None
        deadline = time.time() + 15
        while time.time() < deadline and report is None:
            report = ex.kill_report(wedged)
            time.sleep(0.05)
        assert report is not None
        assert report["supported"] is True
        assert len(report["signalled"]) >= 2, report  # driver+browser
        assert report["survivors"] == [], report
        for pid in report["signalled"]:
            deadline = time.time() + 5
            while time.time() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            else:
                raise AssertionError(f"signalled pid {pid} survived")
        # The slot recovered automatically: a subsequent job runs.
        monkeypatch.setattr("workbench.executor.create_project",
                            _ok_project)
        ex._chimera_factory = _fake_chimera_factory
        nxt = _submit(ex)
        assert _wait_terminal(store, nxt)["status"] == "succeeded"
        assert store.count_open_executions() == 0
    finally:
        srv.close()
        store.close()
