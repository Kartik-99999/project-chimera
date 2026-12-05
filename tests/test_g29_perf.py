"""G29: performance budgets and stress behavior.

Budgets are loose by design (they catch order-of-magnitude
regressions, not noise): exact measured numbers live in
docs/PERF.md with their environment. Stress tests pin saturation,
quota, and flood behavior at the seams that enforce them.
"""

import threading
import time

from workbench.store import Store


def _seed(store, n):
    for i in range(n):
        store.create_execution({
            "workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "project_name": f"P-{i}",
            "status": "succeeded", "verdict": "verified-success"})


def test_list_scales_to_500_rows(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        _seed(store, 500)
        started = time.monotonic()
        page = store.list_executions(page=1, page_size=50)
        elapsed = time.monotonic() - started
        assert page["total"] == 500
        assert elapsed < 5.0
    finally:
        store.close()


def test_single_reads_stay_fast(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        _seed(store, 200)
        exec_id = store.create_execution({
            "workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "status": "succeeded",
            "verdict": "verified-success"})
        for _ in range(5):
            store.record_event(exec_id, "goal", "system", "s")
        started = time.monotonic()
        for _ in range(20):
            assert store.get_execution(exec_id) is not None
            assert len(store.list_events(exec_id)["rows"]) == 5
        assert time.monotonic() - started < 5.0
    finally:
        store.close()


def test_concurrent_readers_and_writers_stay_consistent(tmp_path):
    store = Store(tmp_path / "w.db")
    errors = []
    try:
        _seed(store, 20)

        def writer(n):
            try:
                for i in range(10):
                    store.record_alert(
                        "policy", "info", f"w{n}-{i}")
            except Exception as exc:  # noqa: BLE001 — collected
                errors.append(exc)

        def reader():
            try:
                for _ in range(20):
                    store.list_executions(page=1, page_size=50)
                    store.list_alerts(page_size=50)
            except Exception as exc:  # noqa: BLE001 — collected
                errors.append(exc)

        threads = ([threading.Thread(target=writer, args=(n,))
                    for n in range(4)]
                   + [threading.Thread(target=reader)
                      for _ in range(4)])
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert not errors
        assert store.list_alerts(page_size=1000)["total"] == 40
    finally:
        store.close()


def test_alert_log_stays_bounded(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        for i in range(1050):
            store.record_alert("busy", "info", f"flood-{i}")
        assert store.list_alerts(page_size=2000)["total"] == 1000
    finally:
        store.close()
