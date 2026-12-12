"""M5-G02 golden path on the INSTALLED wheel (any cell).

Usage: <cell-python> docs/engineering/m5g02_golden.py [port]
from any cwd EXCEPT the repo (the driver refuses a repo
import). Steps: serve -> create-project -> verdict ->
timeline -> export -> offline replay -> denied action ->
cancel/recovery -> receipt valid/tampered/unsigned ->
backup/restore -> old-DB migration. Prints PASS/FAIL per
step; exits nonzero on any failure.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request

import chimera

assert "site-packages" in chimera.__file__, chimera.__file__
assert "project-chimera" not in chimera.__file__, \
    chimera.__file__
print("wheel:", chimera.__file__)

from chimera.sdk import Client  # noqa: E402

ROOT = tempfile.mkdtemp(prefix="m5g02-golden-")
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8231
BASE = f"http://127.0.0.1:{PORT}"
results = []


def check(name, cond, extra=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        raise SystemExit(f"FAILED: {name} {extra}")


def api(method, path, body=None):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + "/api/workbench" + path,
                                 data=data, headers=headers,
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


server = subprocess.Popen(
    [sys.executable, "-m", "chimera", "serve", "--port",
     str(PORT), "--root", ROOT],
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    cwd="/tmp")
try:
    for _ in range(100):
        try:
            status, _ = api("GET", "/health")
            if status == 200:
                break
        except OSError:
            time.sleep(0.3)
    else:
        raise SystemExit("server never came up")

    # 1. create-project golden run.
    status, created = api("POST", "/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": "M5G02", "scenario": "normal"}})
    check("submit", status == 201, str(status))
    run_id = created["id"]
    client = Client(BASE, timeout=120)
    record = client.wait(run_id, timeout=120)
    check("verdict", record.verdict == "verified-success",
          record.verdict)

    # 2. timeline + graph + replay agreement.
    events = client.events(run_id, page_size=500)
    check("timeline", len(events) > 5, f"{len(events)} events")
    graph = client.graph(run_id)
    check("graph-replay-agrees",
          (graph.get("replay") or {}).get("agree") is True,
          str((graph.get("replay") or {}).get("status")))

    # 3. export + offline replay via installed CLI.
    status, export = api(
        "GET", f"/executions/{run_id}/export?format=json")
    check("export", status == 200, str(status))
    exp_path = os.path.join(ROOT, "export.json")
    with open(exp_path, "w") as fh:
        json.dump(export, fh)
    status, full = api("GET", f"/executions/{run_id}")
    bundle = (full.get("execution") or {}).get("bundle_path")
    check("bundle-path", bool(bundle), str(bundle))
    replay = subprocess.run(
        [sys.executable, "-m", "chimera", "replay", bundle],
        capture_output=True, text=True, timeout=120, cwd="/tmp")
    check("offline-replay", replay.returncode == 0,
          replay.stderr[-200:] if replay.returncode else
          replay.stdout[-200:])

    # 3b. cancel a live run, then manual recovery on it.
    status, slow = api("POST", "/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": "SLOW", "scenario": "slow",
                   "slow_ms": 15000}})
    check("submit-slow", status == 201, str(status))
    slow_id = slow["id"]
    time.sleep(1.0)
    status, cancelled = api(
        "POST", f"/executions/{slow_id}/cancel", {})
    check("cancel", status == 200 and
          cancelled.get("cancelled") is True, str(cancelled))
    # Cancel is a best-effort race: the run may already have
    # settled (mirror the honest suite expectation).
    terminal = client.wait(slow_id, timeout=120)
    check("cancel-terminal",
          terminal.status in ("cancelled", "succeeded",
                              "failed"), terminal.status)
    # Real Guard flow: binding -> request -> approve -> token.
    status, bound = api(
        "POST", f"/executions/{slow_id}/recovery-binding",
        {"plan": {"strategy": "manual",
                  "reason": "m5g02 golden"}})
    check("recovery-binding", status == 200, str(status))
    status, created = api("POST", "/approvals", {
        "action": bound["action"], "scope": bound["scope"],
        "params": bound["params"]})
    check("approval-request", status == 201, str(status))
    status, approved = api(
        "POST", f"/approvals/{created['id']}/approve",
        {"max_uses": 1})
    check("approval-grant", status == 200, str(status))
    status, recovered = api(
        "POST", f"/executions/{slow_id}/recover",
        {"plan": {"strategy": "manual",
                  "reason": "m5g02 golden"},
         "approval": approved["token"]})
    check("recover-manual", status in (200, 201),
          f"{status} {recovered}")

    # 4. denied action: bad approval on a gated call.
    status, denied = api("POST", "/codeclaims", {
        "repo": "/tmp", "claim": {"sha": "x"},
        "approvals": {"x": "mallory"}})
    check("denied-self-approval", status == 400, str(status))

    # 5. receipt: sign -> valid; tamper -> invalid; unsigned.
    from benchmarks import receipts as receipts_module
    receipt = receipts_module.build_receipt(
        task_id="t", run_id=run_id, claim="ok",
        status="succeeded", verdict="verified-success")
    unsigned = receipts_module.verify_receipt(receipt)
    check("receipt-unsigned", unsigned["status"] == "unsigned"
          and unsigned["valid"] is False)
    key = os.urandom(32)
    signed = receipts_module.sign_receipt(receipt, key, "cell-a")
    valid = receipts_module.verify_receipt(signed, {"cell-a": key})
    check("receipt-signed-valid", valid["valid"] is True)
    tampered = dict(signed)
    tampered["verdict"] = "verified-failure"
    bad = receipts_module.verify_receipt(tampered, {"cell-a": key})
    check("receipt-tampered", bad["status"] == "signed-invalid"
          and bad["valid"] is False)
    wrongkey = receipts_module.verify_receipt(
        signed, {"cell-a": os.urandom(32)})
    check("receipt-wrong-key",
          wrongkey["status"] == "signed-invalid")

    # 6. backup + restore into a disposable dir.
    from workbench.store import Store
    snap = os.path.join(ROOT, "wb-backup.db")
    Store(os.path.join(ROOT, "data", "workbench.db")).backup_to(
        snap)
    restored = os.path.join(ROOT, "restored")
    os.makedirs(os.path.join(restored, "data"))
    shutil.copy(snap, os.path.join(restored, "data",
                                   "workbench.db"))
    rows = Store(os.path.join(restored, "data",
                              "workbench.db")).get_execution(
        run_id)
    check("backup-restore", rows is not None
          and rows["verdict"] == "verified-success")

    # 7. old-DB migration: pre-M5 schema (no owner column).
    legacy = os.path.join(ROOT, "legacy.db")
    conn = sqlite3.connect(legacy)
    conn.execute("CREATE TABLE recovery_keys (key TEXT PRIMARY "
                 "KEY, exec_id TEXT NOT NULL, effect TEXT NOT "
                 "NULL, status TEXT NOT NULL, result_json TEXT, "
                 "created_at TEXT NOT NULL, "
                 "updated_at TEXT NOT NULL)")
    conn.execute("INSERT INTO recovery_keys VALUES "
                 "('k', 'e', 'f', 'reserved', NULL, 't', 't')")
    conn.commit()
    conn.close()
    migrated = Store(legacy)
    cols = [r[1] for r in migrated._conn.execute(
        "PRAGMA table_info(recovery_keys)")]
    check("old-db-migration", "owner" in cols, str(cols))
    migrated.close()
finally:
    server.terminate()
    server.wait(timeout=30)

print(f"GOLDEN-OK ({len(results)} checks)")
shutil.rmtree(ROOT, ignore_errors=True)
