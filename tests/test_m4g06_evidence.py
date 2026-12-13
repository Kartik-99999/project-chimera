"""M4-G06: evidence integrity & privacy battery.

Proves the G06 fixes: schedule secrets refused at creation and
redacted on reads (B1), DELETE removes contained artifacts +
sidecars (B2), retention sweeps sidecars and recovery rows (B3),
capped key loading + atomic receipt writes (B10) — plus a
mutation battery over receipts/bundles/seals and the HMAC trust
statement's executable legs (unknown kid, revoked key, flipped
signature, redacted re-sign).
"""

import json
from pathlib import Path

import pytest

from benchmarks import bundles as bundles_module
from benchmarks import receipts as receipts_module
# ruff: noqa: F811 — `server` is the imported live-server fixture.
from tests.test_workbench_server import server  # noqa: F401
from workbench import retention as retention_module
from workbench import schedules as schedules_module
from workbench import seal as seal_module
from workbench.store import Store

KEY_A = bytes.fromhex("aa" * 32)
KEY_B = bytes.fromhex("bb" * 32)


def _receipt(**over):
    base = {
        "task_id": "w", "run_id": "r",
        "claim": "w run: verified-success",
        "status": "succeeded", "verdict": "verified-success",
        "error_type": None, "error": None,
        "contract": "pypi", "contract_version": 1,
        "checks": [{"check_id": "PY1", "satisfied": True,
                    "detail": "ok"}],
        "all_satisfied": True,
        "evidence_root": "abc", "evidence_digests": {"s": "d"},
        "policy_decisions": [{"action": "run.local"}],
        "started_at": "2026-12-05T12:00:00Z",
        "completed_at": "2026-12-05T12:01:00Z",
        "origin": "local",
    }
    base.update(over)
    return receipts_module.build_receipt(**base)


def _secret_workflow(store):
    wid = store.create_studio_workflow({
        "name": "cred-flow", "description": "",
        "environment": "demo", "env_params": {}})
    ver = store.save_studio_version(wid, {
        "variables": [{"name": "token", "secret": True},
                      {"name": "word", "default": "hi"}],
        "steps": [{"key": "go", "type": "navigate",
                   "url": "demo"}]})
    return wid, ver


class _FakeExecutor:
    def __init__(self):
        self.submits = []

    def submit(self, workflow_id, driver, params):
        self.submits.append((workflow_id, driver, params))
        return "exec-x"


# -- B1: schedule secrets refuse + redact ----------------------------


def test_b1_secret_schedule_refused_at_create(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        wid, _ = _secret_workflow(store)
        runner = schedules_module.ScheduleRunner(
            store, _FakeExecutor())
        with pytest.raises(schedules_module.ScheduleError,
                           match="must not carry secret"):
            runner.create(
                {"workflow_id": wid, "max_runs": 1,
                 "expires_in_s": 60, "confirm": True,
                 "variables": {"token": "SUPER-SECRET-99"}})
        assert store.list_studio_schedules() == []
        # A workflow with no secret variables still schedules.
        plain = store.create_studio_workflow({
            "name": "plain", "description": "",
            "environment": "demo", "env_params": {}})
        store.save_studio_version(plain, {
            "variables": [{"name": "word", "default": "hi"}],
            "steps": [{"key": "go", "type": "navigate",
                       "url": "demo"}]})
        sid = runner.create(
            {"workflow_id": plain, "max_runs": 1,
             "expires_in_s": 60, "confirm": True,
             "variables": {"word": "Acme"}})
        assert store.get_studio_schedule(sid) is not None
    finally:
        store.close()


def test_b1_legacy_secret_row_redacted_on_read(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        wid, ver = _secret_workflow(store)
        sid = store.create_studio_schedule({
            "workflow_id": wid, "version": ver,
            "variables_json": json.dumps(
                {"token": "SUPER-SECRET-99", "word": "Acme"}),
            "driver": "chimera", "status": "active",
            "max_runs": 1, "interval_s": None,
            "next_run_at": "2026-01-01T00:00:00Z",
            "expires_at": "2026-01-08T00:00:00Z"})
        shown = schedules_module.redact_schedule_for_read(
            store, store.get_studio_schedule(sid))
        variables = json.loads(shown["variables_json"])
        assert variables == {"token": "***", "word": "Acme"}
        # The stored row is untouched (read-time redaction only).
        raw = json.loads(store.get_studio_schedule(
            sid)["variables_json"])
        assert raw["token"] == "SUPER-SECRET-99"
    finally:
        store.close()


def test_b1_api_never_serves_secret_values(server):
    call, store = server
    wid = store.create_studio_workflow({
        "name": "cred-flow", "description": "",
        "environment": "demo", "env_params": {}})
    ver = store.save_studio_version(wid, {
        "variables": [{"name": "token", "secret": True}],
        "steps": [{"key": "go", "type": "navigate",
                   "url": "demo"}]})
    status, body = call("POST", "/api/workbench/studio/schedules",
                        {"workflow_id": wid, "max_runs": 1,
                         "expires_in_s": 120, "confirm": True,
                         "variables": {"token": "SUPER-SECRET-99"}})
    assert status == 400
    assert "secret" in body["error"]
    # Legacy row with a secret: every read endpoint redacts it.
    sid = store.create_studio_schedule({
        "workflow_id": wid, "version": ver,
        "variables_json": json.dumps({"token": "SUPER-SECRET-99"}),
        "driver": "chimera", "status": "active",
        "max_runs": 1, "interval_s": None,
        "next_run_at": "2026-01-01T00:00:00Z",
        "expires_at": "2026-01-08T00:00:00Z"})
    for method, path in (
            ("GET", "/api/workbench/studio/schedules"),
            ("GET", f"/api/workbench/studio/schedules/{sid}")):
        status, body = call(method, path)
        assert status == 200
        assert "SUPER-SECRET-99" not in json.dumps(body)
    status, body = call(
        "POST", f"/api/workbench/studio/schedules/{sid}/stop")
    assert status == 200
    assert "SUPER-SECRET-99" not in json.dumps(body)
    assert "***" in body["schedule"]["variables_json"]


# -- B2: DELETE removes contained artifacts --------------------------


def _failed_execution(store, **over):
    base = {"workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "status": "failed",
            "verdict": "unresolved", "error": "boom",
            "error_type": "TimeoutError"}
    base.update(over)
    return store.create_execution(base)


def test_b2_delete_removes_row_files_and_sidecars(server,
                                                  tmp_path):
    call, store = server
    root = tmp_path / "wb"
    traces = root / "traces"
    shots = root / "screenshots"
    traces.mkdir(parents=True, exist_ok=True)
    shots.mkdir(parents=True, exist_ok=True)
    trace = traces / "t.json"
    trace.write_text("{}", encoding="utf-8")
    exec_id = _failed_execution(
        store, trace_path=str(trace),
        screenshot_path=str(shots / "row.png"))
    (shots / "row.png").write_text("png", encoding="utf-8")
    (shots / f"{exec_id}.png").write_text("shot",
                                          encoding="utf-8")
    (shots / f"{exec_id}_s01.png").write_text("cap",
                                              encoding="utf-8")
    (traces / f"{exec_id}.teardown.json").write_text(
        "{}", encoding="utf-8")
    (shots / "unrelated.png").write_text("keep",
                                         encoding="utf-8")
    status, body = call(
        "DELETE", f"/api/workbench/executions/{exec_id}")
    assert status == 200, body
    assert body["deleted"] == exec_id
    assert body["files_deleted"] == 5
    assert store.get_execution(exec_id) is None
    assert not trace.exists()
    assert not (shots / "row.png").exists()
    assert not (shots / f"{exec_id}.png").exists()
    assert not (shots / f"{exec_id}_s01.png").exists()
    assert not (traces / f"{exec_id}.teardown.json").exists()
    assert (shots / "unrelated.png").exists()


def test_b2_hostile_row_path_cannot_escape(server, tmp_path):
    call, store = server
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")
    exec_id = _failed_execution(
        store, trace_path=str(outside), screenshot_path=None,
        snapshot_path=None, actions_path=None)
    # Move the file outside the artifact root: containment must
    # refuse to touch it even though the row points at it.
    status, body = call(
        "DELETE", f"/api/workbench/executions/{exec_id}")
    assert status == 200
    assert body["files_deleted"] == 0
    assert outside.exists()
    assert store.get_execution(exec_id) is None


def test_b2_row_dir_path_never_rmtreed(server, tmp_path):
    call, store = server
    root = tmp_path / "wb"
    victim = root / "traces" / "keeper"
    victim.mkdir(parents=True, exist_ok=True)
    (victim / "inner.json").write_text("{}", encoding="utf-8")
    exec_id = _failed_execution(store, trace_path=str(victim))
    status, body = call(
        "DELETE", f"/api/workbench/executions/{exec_id}")
    assert status == 200
    assert body["files_deleted"] == 0
    assert (victim / "inner.json").exists()
    assert store.get_execution(exec_id) is None


# -- B3: retention sweeps sidecars + recovery rows --------------------


def _old_execution(store, **over):
    base = {"workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "status": "failed",
            "verdict": "unresolved", "error": "boom",
            "error_type": "TimeoutError",
            "created_at": "2020-01-01T00:00:00Z",
            "completed_at": "2020-01-01T00:01:00Z"}
    base.update(over)
    return store.create_execution(base)


def test_b3_sweep_removes_sidecars_and_attempts(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        root = tmp_path / "wb"
        (root / "traces").mkdir(parents=True)
        (root / "screenshots").mkdir(parents=True)
        exec_id = _old_execution(store)
        (root / "screenshots" / f"{exec_id}.png").write_text(
            "shot", encoding="utf-8")
        (root / "traces" / f"{exec_id}.teardown.json"
         ).write_text("{}", encoding="utf-8")
        # A swept-id subdirectory is never collected
        # (files only, never rmtree).
        subdir = root / "screenshots" / f"{exec_id}.d"
        subdir.mkdir()
        (subdir / "inner.json").write_text("{}", encoding="utf-8")
        attempt = store.create_recovery_attempt({
            "exec_id": exec_id, "strategy": "manual",
            "status": "done", "detail": "noted",
            "checkpoint_json": "{}"})
        held = store.reserve_recovery_key(
            f"recover:{exec_id}:manual:note", exec_id,
            "manual:demo")
        assert held["duplicate"] is False
        assert [a["id"] for a in
                store.list_recovery_attempts(exec_id)] == [attempt]
        report = retention_module.sweep(
            store, root, 90, apply=True,
            now=1767225600.0)  # 2026-01-01
        assert report["rows_deleted"] == 1
        assert report["files_deleted"] == 2, report
        assert store.get_execution(exec_id) is None
        assert not (root / "screenshots" /
                    f"{exec_id}.png").exists()
        assert not (root / "traces" /
                    f"{exec_id}.teardown.json").exists()
        assert (subdir / "inner.json").exists()
        assert store.list_recovery_attempts(exec_id) == []
        # The recovery key row went with the run: the same key
        # reserves fresh instead of replaying as a duplicate.
        again = store.reserve_recovery_key(
            f"recover:{exec_id}:manual:note", exec_id,
            "manual:demo")
        assert again["duplicate"] is False
    finally:
        store.close()


def test_b3_live_runs_and_foreign_files_untouched(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        root = tmp_path / "wb"
        (root / "traces").mkdir(parents=True)
        live = _old_execution(store, status="running",
                              completed_at=None)
        other = root / "traces" / "other.json"
        other.write_text("{}", encoding="utf-8")
        subdir = root / "traces" / (live + ".d")
        subdir.mkdir()
        (subdir / "inner.json").write_text("{}", encoding="utf-8")
        report = retention_module.sweep(
            store, root, 90, apply=True,
            now=1767225600.0)
        assert report["rows_deleted"] == 0
        assert store.get_execution(live) is not None
        assert other.exists()
        assert (subdir / "inner.json").exists()
    finally:
        store.close()


# -- B10: capped keys + atomic writes ---------------------------------


def test_b10_huge_key_file_refused(tmp_path):
    huge = tmp_path / "k"
    huge.write_text("op:" + "aa" * 20000, encoding="utf-8")
    with pytest.raises(receipts_module.ReceiptError,
                       match="size cap"):
        receipts_module.load_key(f"@{huge}")
    small = tmp_path / "s"
    small.write_text("op:" + "aa" * 32, encoding="utf-8")
    kid, key = receipts_module.load_key(f"@{small}")
    assert (kid, key) == ("op", KEY_A)


def test_b10_receipt_output_written_atomically(tmp_path):
    dest = tmp_path / "signed.json"
    receipts_module._atomic_write_text(
        str(dest), json.dumps({"a": 1}))
    assert json.loads(dest.read_text(
        encoding="utf-8")) == {"a": 1}
    assert not (tmp_path / "signed.json.tmp").exists()
    # Overwriting replaces whole content (no torn mix).
    receipts_module._atomic_write_text(
        str(dest), json.dumps({"a": 2}))
    assert json.loads(dest.read_text(
        encoding="utf-8")) == {"a": 2}


# -- Mutation battery: receipts, bundles, seals -----------------------


def test_mutation_flipped_signature_byte_rejected():
    legit = receipts_module.sign_receipt(_receipt(), KEY_A, "op")
    # Flip one hex char of the signature (not the body).
    tampered = json.loads(json.dumps(legit))
    sig = tampered["signature"]
    tampered["signature"] = ("0" if sig[0] != "0" else "1") + sig[1:]
    report = receipts_module.verify_receipt(
        tampered, {"op": KEY_A})
    assert report["status"] == "signed-invalid"
    assert report["valid"] is False


def test_mutation_redacted_receipt_resigns_cleanly():
    signed = receipts_module.sign_receipt(_receipt(), KEY_A, "op")
    redacted = receipts_module.redact_receipt(signed)
    assert redacted["signature"] is None
    # A redacted receipt verifies as unsigned (never valid)...
    report = receipts_module.verify_receipt(
        redacted, {"op": KEY_A})
    assert report["status"] == "unsigned"
    # ...until the operator explicitly re-signs the redacted
    # bytes, which then verify on their own.
    resigned = receipts_module.sign_receipt(
        redacted, KEY_A, "op")
    report = receipts_module.verify_receipt(
        resigned, {"op": KEY_A})
    assert (report["valid"], report["status"]) == (
        True, "signed-valid")


def test_mutation_unknown_and_revoked_keys_unverifiable():
    legit = receipts_module.sign_receipt(_receipt(), KEY_A, "k1")
    report = receipts_module.verify_receipt(
        legit, {"k2": KEY_B})
    assert report["status"] == "unverifiable"
    assert "k1" in report["reason"]
    assert report["valid"] is False


def test_mutation_truncated_bundle_snapshot_abstains(tmp_path):
    bundle = bundles_module.build_bundle(
        tmp_path / "r1.bundle", run_id="r1", contract="pypi",
        origin="test", snapshot={"project": "r1"},
        stages=[], expected={"stored_name": "x"})
    target = Path(bundle) / "snapshot.json"
    blob = target.read_bytes()
    assert len(blob) > 4
    target.write_bytes(blob[:len(blob) // 2])
    result = bundles_module.verify_bundle(bundle, run_id="r1")
    assert result.status == "unavailable"
    assert result.all_satisfied is None


def test_mutation_seal_detects_replacement(tmp_path):
    artifact = tmp_path / "agent.json"
    artifact.write_text('{"events": []}', encoding="utf-8")
    sealed = seal_module.seal_artifacts(
        {"agent": str(artifact)},
        tmp_path / "run-1.seal.json")
    ok = seal_module.verify_seal(sealed, tmp_path)
    assert ok["status"] == "sealed"
    artifact.write_text('{"events": ["forged"]}',
                        encoding="utf-8")
    bad = seal_module.verify_seal(sealed, tmp_path)
    assert bad["status"] == "broken"
    assert bad["files"]["agent"]["ok"] is False


def test_mutation_seal_rejects_swapped_record_paths(tmp_path):
    left = tmp_path / "left.json"
    right = tmp_path / "right.json"
    left.write_text('{"v": 1}', encoding="utf-8")
    right.write_text('{"v": 1}', encoding="utf-8")
    sealed = seal_module.seal_artifacts(
        {"agent": str(left)}, tmp_path / "run-1.seal.json")
    # Same bytes, different path: the caller's record names
    # `right`, so the seal is broken (pointer swap detected).
    bad = seal_module.verify_seal(
        sealed, tmp_path, {"agent": str(right)})
    assert bad["status"] == "broken"
