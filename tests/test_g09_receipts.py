"""G09: portable receipts — build, sign, verify, redact.

A fresh verifier validates a legitimate receipt and rejects mutated
content, wrong keys, wrong tasks, and unsupported schemas, while
explicitly reporting unsigned/unverifiable status.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from benchmarks import receipts as receipts_module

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


# -- build ---------------------------------------------------------------


def test_build_validates_inputs():
    assert _receipt()["signature"] is None
    assert _receipt()["signer"] is None
    with pytest.raises(receipts_module.ReceiptError):
        receipts_module.build_receipt(
            task_id="", run_id="r", claim="c", status="s",
            verdict="v")
    with pytest.raises(receipts_module.ReceiptError):
        _receipt(checks=[{"check_id": "x", "satisfied": "yes"}])


def test_redacted_export_withholds_and_strips_signature():
    signed = receipts_module.sign_receipt(
        _receipt(error="boom"), KEY_A, "op-2026")
    redacted = receipts_module.redact_receipt(signed)
    assert redacted["redacted"] is True
    assert redacted["withheld"] == ["check details", "error text"]
    assert "limits" in redacted and redacted["limits"]
    assert redacted["signature"] is None
    assert redacted["signer"] is None
    assert redacted["redacted_from"] == signed["signature"]
    assert all("detail" not in c
               for c in redacted["verification"]["checks"])
    assert "error" not in redacted["execution"]
    # The original is untouched.
    assert signed["signature"] is not None
    report = receipts_module.verify_receipt(redacted, {"op-2026": KEY_A})
    assert report["status"] == "unsigned"
    assert report["valid"] is False


# -- sign ----------------------------------------------------------------


def test_sign_deterministic_and_single():
    first = receipts_module.sign_receipt(_receipt(), KEY_A, "k")
    second = receipts_module.sign_receipt(_receipt(), KEY_A, "k")
    assert first["signature"] == second["signature"]
    assert first["signer"] == {"alg": "hmac-sha256", "kid": "k"}
    with pytest.raises(receipts_module.ReceiptError,
                       match="already signed"):
        receipts_module.sign_receipt(first, KEY_A, "k")
    with pytest.raises(receipts_module.ReceiptError, match="128 bits"):
        receipts_module.sign_receipt(_receipt(), b"short", "k")
    with pytest.raises(receipts_module.ReceiptError, match="key id"):
        receipts_module.sign_receipt(_receipt(), KEY_A, "")


def test_load_key_forms(tmp_path):
    kid, key = receipts_module.load_key("op:" + "aa" * 32)
    assert (kid, key) == ("op", KEY_A)
    path = tmp_path / "k"
    path.write_text("op2:" + "bb" * 32)
    assert receipts_module.load_key(f"@{path}") == ("op2", KEY_B)
    for bad in ("nokey", "k:zz", "k:aa", "@/nonexistent"):
        with pytest.raises(receipts_module.ReceiptError):
            receipts_module.load_key(bad)


# -- verify --------------------------------------------------------------


def test_verify_statuses():
    legit = receipts_module.sign_receipt(_receipt(), KEY_A, "op")
    report = receipts_module.verify_receipt(legit, {"op": KEY_A})
    assert (report["valid"], report["status"]) == (True, "signed-valid")
    assert "workbench's record" in report["reason"]
    # Mutated content.
    mutated = json.loads(json.dumps(legit))
    mutated["verification"]["all_satisfied"] = False
    report = receipts_module.verify_receipt(mutated, {"op": KEY_A})
    assert report["status"] == "signed-invalid"
    assert report["valid"] is False
    # Wrong key / unknown key / unknown algorithm.
    report = receipts_module.verify_receipt(legit, {"op": KEY_B})
    assert report["status"] == "signed-invalid"
    report = receipts_module.verify_receipt(legit, {"other": KEY_B})
    assert report["status"] == "unverifiable"
    forged = json.loads(json.dumps(legit))
    forged["signer"]["alg"] = "rot13"
    report = receipts_module.verify_receipt(forged, {"op": KEY_A})
    assert report["status"] == "unverifiable"
    # Unsigned is explicit, never valid.
    report = receipts_module.verify_receipt(_receipt(), {"op": KEY_A})
    assert report["status"] == "unsigned"
    assert report["valid"] is False
    assert "unauthenticated" in report["reason"]
    # Malformed shapes.
    assert receipts_module.verify_receipt(
        {"receipt_version": 99})["status"] == "malformed"
    assert receipts_module.verify_receipt([1])["status"] == "malformed"
    assert receipts_module.verify_receipt(None)["status"] == "malformed"


def test_rotation_and_revocation_by_removal():
    receipt = receipts_module.sign_receipt(_receipt(), KEY_A, "k1")
    # Both keys trusted: validates.
    assert receipts_module.verify_receipt(
        receipt, {"k1": KEY_A, "k2": KEY_B})["status"] == \
        "signed-valid"
    # Old key removed (rotated/revoked): explicitly unverifiable.
    report = receipts_module.verify_receipt(receipt, {"k2": KEY_B})
    assert report["status"] == "unverifiable"
    assert "k1" in report["reason"]


# -- CLI -----------------------------------------------------------------


def test_cli_flows(tmp_path):
    unsigned = tmp_path / "r.receipt.json"
    unsigned.write_text(json.dumps(_receipt()))
    keyfile = tmp_path / "k"
    keyfile.write_text("op:" + "aa" * 32)
    signed = tmp_path / "s.receipt.json"

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "benchmarks.receipts", *args],
            capture_output=True, text=True, timeout=120, cwd=".")

    assert run("show", str(unsigned)).returncode == 0
    done = run("sign", str(unsigned), "--key", f"@{keyfile}",
               "-o", str(signed))
    assert done.returncode == 0, done.stderr
    done = run("verify", str(signed), "--key", f"@{keyfile}")
    assert done.returncode == 0, done.stdout
    assert json.loads(done.stdout)["status"] == "signed-valid"
    # Verify-after-move: the receipt is self-contained.
    moved = tmp_path / "elsewhere" / "s.receipt.json"
    moved.parent.mkdir()
    moved.write_text(signed.read_text())
    done = run("verify", str(moved), "--key", f"@{keyfile}")
    assert done.returncode == 0
    done = run("verify", str(unsigned), "--key", f"@{keyfile}")
    assert done.returncode == 1
    assert json.loads(done.stdout)["status"] == "unsigned"
    done = run("verify", str(signed))
    assert done.returncode == 1
    assert json.loads(done.stdout)["status"] == "unverifiable"
    redacted = tmp_path / "red.receipt.json"
    done = run("redact", str(signed), "-o", str(redacted))
    assert done.returncode == 0
    doc = json.loads(redacted.read_text())
    assert doc["redacted"] is True and doc["signature"] is None
    done = run("bogus")
    assert done.returncode == 2


# -- executor integration --------------------------------------------------


def _finish_row(store):
    return store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "s", "trial_kind": "adhoc",
        "status": "running", "verdict": "pending"})


def test_finished_run_emits_verifiable_receipt(tmp_path):
    import time as time_module

    from benchmarks.observer import ActionLog
    from workbench.executor import Executor
    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    try:
        executor = Executor(store, tmp_path / "wb")
        exec_id = _finish_row(store)
        executor._finish(
            exec_id, {"status": "succeeded",
                      "agent_run_id": exec_id,
                      "observation": {"snapshot": {
                          "run_id": exec_id,
                          "confirmation_visible": True,
                          "items": ["Acme"],
                          "captured_at": "2026-12-05T12:00:00Z"}}},
            time_module.monotonic(),
            {"started_at": "2026-12-05T12:00:00Z"},
            ActionLog(run_id=exec_id), "http://x/",
            {"verify": None, "expected": "Acme",
             "_policy": [{"action": "run.local",
                          "decision": "allow"}]})
        record = store.get_execution(exec_id)
        assert record["verdict"] == "verified-success"
        assert record["receipt_path"] is not None
        doc = json.loads(Path(record["receipt_path"]).read_text())
        assert doc["run_id"] == exec_id
        assert doc["task_id"] == "create-project"
        assert doc["verification"]["all_satisfied"] is True
        assert doc["policy_decisions"] == [
            {"action": "run.local", "decision": "allow"}]
        assert doc["signer"] is None and doc["signature"] is None
        report = receipts_module.verify_receipt(doc)
        assert report["status"] == "unsigned"
    finally:
        store.close()
