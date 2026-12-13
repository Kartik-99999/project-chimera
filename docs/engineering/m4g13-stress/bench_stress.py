"""G13 bounded stress benchmarks (local workloads, raw numbers).

Five bounded scenarios with explicit budgets, no network, no
models. Prints a table and writes RESULTS.json beside itself.
All state lives in a tmp dir; nothing is committed except this
script and its results file. Each scenario runs once (the
replay loop gives the only distribution); hardware is recorded
in the output — no invented speedups, no SLA claims.
"""

import json
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(ROOT))

from chimera.safety import (  # noqa: E402
    CancellationToken,
    RunCancelledError,
)
from workbench.store import Store  # noqa: E402


def _record(source="stress"):
    return {"source": source, "source_ref": "bench",
            "workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "normal"}


def bench_concurrent_create(tmp):
    """32 threads x 25 executions: admission throughput + errors."""
    store = Store(tmp / "conc.db")
    errors = []

    def worker(n):
        try:
            for _ in range(25):
                store.create_execution(_record())
        except Exception as exc:  # noqa: BLE001 — counted
            errors.append(repr(exc))

    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=32) as pool:
        list(pool.map(worker, range(32)))
    wall = time.monotonic() - start
    total = store.count_open_executions()
    store.close()
    return {"wall_s": wall, "created": total, "errors": errors,
            "per_exec_ms": wall * 1000 / max(total, 1)}


def bench_cancel_roundtrip():
    """1M token checks + pause/resume cycles: cancellation cost."""
    token = CancellationToken()
    start = time.monotonic()
    for _ in range(1000000):
        token.check()
    check_s = time.monotonic() - start
    start = time.monotonic()
    for _ in range(10000):
        token.pause(3600)
        token.resume()
    cycle_s = time.monotonic() - start
    token.request("bench")
    raised = False
    try:
        token.check()
    except RunCancelledError:
        raised = True
    return {"check_1M_s": check_s, "pause_resume_10k_s": cycle_s,
            "cancel_raises": raised}


def bench_large_artifact(tmp):
    """1 MiB action payload write + readback integrity."""
    store = Store(tmp / "big.db")
    wid = store.create_execution(_record())
    blob = "x" * (1024 * 1024)
    payload = [{"seq": 0, "action_type": "fill",
                "target_summary": blob, "outcome": "ok"}]
    start = time.monotonic()
    store.replace_actions(wid, payload)
    write_s = time.monotonic() - start
    row = store.get_execution(wid)
    actions = row.get("actions") or []
    ok = (len(actions) == 1
          and actions[0].get("target_summary") == blob)
    store.close()
    size = (tmp / "big.db").stat().st_size
    return {"write_s": write_s, "roundtrip_ok": ok,
            "db_bytes": size}


def bench_repeated_replay(tmp):
    """20 CLI replays of a verifying bundle from disk."""
    from benchmarks import bundles as bundles_module
    from benchmarks import contracts as contracts_module
    contracts_module.default_registry()
    bundle_dir = tmp / "bundle"
    bundle_dir.mkdir()
    backpack = "Sauce Labs Backpack"
    stages = [
        {"stage": "login", "state": {"logged_in": True}},
        {"stage": "inventory", "state": {"items": [
            {"name": backpack, "price": "$29.99"}]}},
        {"stage": "cart", "state": {"reached": True, "items": [
            {"name": backpack, "qty": "1"}]}},
        {"stage": "info", "state": {"accepted": True}},
        {"stage": "complete", "state": {
            "confirmation_visible": True,
            "confirmation_text": "Thank you for your order!"}},
    ]
    expected = {"username": "standard_user", "items": [backpack],
                "sort": "none"}
    snapshot = {"run_id": "bench",
                "captured_at": "2026-12-12T12:00:00Z"}
    bpath = bundles_module.build_bundle(
        str(bundle_dir), run_id="bench", contract="sauce",
        origin="m4g13", snapshot=snapshot,
        stages=stages, expected=expected)
    import os
    child = dict(os.environ)
    child["PYTHONPATH"] = str(ROOT) + os.pathsep + child.get(
        "PYTHONPATH", "")
    lat = []
    for _ in range(20):
        start = time.monotonic()
        done = subprocess.run(
            [sys.executable, "-m", "chimera.cli", "replay",
             str(bpath), "--run-id", "bench"],
            capture_output=True, text=True, timeout=120, cwd=tmp,
            env=child)
        lat.append(time.monotonic() - start)
        assert done.returncode == 0, done.stderr[-500:]
        assert '"verified"' in done.stdout
    return {"n": 20, "min_ms": min(lat) * 1000,
            "median_ms": statistics.median(lat) * 1000,
            "max_ms": max(lat) * 1000}


def bench_backup_restore(tmp):
    """Populate 500 rows, backup, reopen, verify row count."""
    store = Store(tmp / "w.db")
    for _ in range(500):
        store.create_execution(_record())
    start = time.monotonic()
    snap = store.backup_to(tmp / "snap" / "w.db")
    backup_s = time.monotonic() - start
    store.close()
    start = time.monotonic()
    reopened = Store(snap)
    count = reopened.count_open_executions()
    reopen_s = time.monotonic() - start
    reopened.close()
    return {"backup_s": backup_s, "reopen_s": reopen_s,
            "rows": count, "snap_bytes": snap.stat().st_size}


def main():
    tmp = Path(tempfile.mkdtemp(prefix="m4g13-stress-"))
    try:
        results = {
            "repeats_note": "each scenario runs once; "
                            "distributions come from the "
                            "20-replay loop where noted",
            "environment": {
                "python": platform.python_version(),
                "platform": platform.platform(),
            },
            "concurrent_create": bench_concurrent_create(tmp),
            "cancel_roundtrip": bench_cancel_roundtrip(),
            "large_artifact": bench_large_artifact(tmp),
            "repeated_replay": bench_repeated_replay(tmp),
            "backup_restore": bench_backup_restore(tmp),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    (HERE / "RESULTS.json").write_text(
        json.dumps(results, indent=2, sort_keys=True),
        encoding="utf-8")
    for name, vals in results.items():
        if name == "environment":
            continue
        print(f"== {name}")
        if isinstance(vals, dict):
            for key, val in vals.items():
                print(f"   {key}: {val}")
        else:
            print(f"   {vals}")
    print(f"wrote {HERE / 'RESULTS.json'}")


if __name__ == "__main__":
    main()
