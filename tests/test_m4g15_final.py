"""M4-G15: final-review finding fixes (1 MAJOR + 5 MINOR).

Each test pins one commissioned-review finding: the port-guard
contract, bounded sandbox teardown, denial-alert context, and
the bundle-vs-receipt binding that closes the manifest-rewrite
forgery. The forgery itself is reproduced (unsigned bundles
verify after a self-consistent rewrite) to pin the documented
trust boundary, not to bless it.
"""

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from benchmarks import bundles as bundles_module
from benchmarks import contracts as contracts_module
from benchmarks import netguard as netguard_module
from benchmarks import receipts as receipts_module
from tools import sandbox as sandbox_module

ROOT = Path(__file__).resolve().parent.parent


# -- finding 1: malformed port refuses, never raises -----------------


def test_origin_policy_malformed_port_returns_none():
    assert netguard_module.episode_origin_policy(
        "http://h:badport/", name="t") is None
    assert netguard_module.episode_origin_policy(
        "https://h:99999x/", name="t") is None
    # Well-formed ports still build policies.
    policy = netguard_module.episode_origin_policy(
        "https://h:8443/x", name="t")
    assert "https://h:8443" in set(policy.allow_origins)


# -- finding 2: bounded teardown with an escaped grandchild ----------


def test_run_isolated_teardown_bounded_despite_escape(tmp_path):
    if os.name != "posix":
        pytest.skip("posix process groups only")
    workdir = str(tmp_path)
    # The grandchild leaves the process group (setsid) holding a
    # pipe; the main payload sleeps past the wall timeout.
    payload = (
        "import os, subprocess, sys, time; "
        "subprocess.Popen([sys.executable, '-c', "
        "'import os, time; os.setsid(); time.sleep(15)'], "
        "stdout=subprocess.DEVNULL); "
        "time.sleep(30)")
    start = time.monotonic()
    record = sandbox_module.run_isolated(
        [sys.executable, "-c", payload], workdir, timeout=2.0)
    elapsed = time.monotonic() - start
    assert record["timed_out"] is True
    assert "exit_code" not in record
    # Wall 2s + 5s cleanup budget + scheduling slack: the old
    # fixed-join code took ~17s here; the bound must hold.
    assert elapsed < 12.0, f"teardown overrun: {elapsed:.1f}s"


# -- finding 3: denial alerts carry endpoint context -----------------


def test_deny_alert_names_the_endpoint(tmp_path):
    from guard import authz as authz_module
    from workbench.server import Handler, WorkbenchState
    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    state = WorkbenchState(tmp_path, store=store)
    stub = SimpleNamespace(
        state=state, path="/api/workbench/executions",
        _send=lambda *a: None)
    stub._alert = Handler._alert.__get__(stub)
    Handler._deny.__get__(stub)(
        authz_module.AuthzError("capability rejected"))
    alerts = store.list_alerts(page=1, page_size=10)
    rows = alerts["rows"]
    assert rows, "denial must record an alert row"
    summary = rows[0].get("summary", "")
    assert "capability rejected" in summary
    assert "[/api/workbench/executions]" in summary
    store.close()


# -- finding 4: bundle-vs-receipt binding ----------------------------


KEY = b"test-only-key-16bytes!!"
KID = "test-kid"


def _failing_bundle(tmp_path):
    contracts_module.default_registry()
    dest = tmp_path / "bundle"
    stages = [{"stage": "login", "state": {"logged_in": False}}]
    return bundles_module.build_bundle(
        str(dest), run_id="bind", contract="sauce",
        origin="m4g15",
        snapshot={"run_id": "bind",
                  "captured_at": "2026-12-12T12:00:00Z"},
        stages=stages,
        expected={"username": "standard_user", "items": [],
                  "sort": "none"})


def _signed_receipt_for(bundle_dir):
    raw = Path(bundle_dir, "manifest.json").read_bytes()
    root = hashlib.sha256(raw).hexdigest()
    doc = json.loads(raw.decode("utf-8"))
    digests = {ref["id"]: ref["sha256"]
               for ref in doc.get("artifacts", [])}
    receipt = receipts_module.build_receipt(
        task_id="bind", run_id="bind", claim="bind run",
        status="ok", verdict="v", error_type=None, error=None,
        contract=None, contract_version=None, checks=[],
        all_satisfied=False, evidence_root=root,
        evidence_digests=digests, policy_decisions=[],
        started_at=None, completed_at="2026-12-12T12:00:00Z",
        origin="m4g15")
    return receipts_module.sign_receipt(receipt, KEY, KID)


def _rewrite_manifest(bundle_dir, payloads):
    from benchmarks.bundles import _canonical
    manifest = json.loads(
        Path(bundle_dir, "manifest.json").read_text(
            encoding="utf-8"))
    for kind, obj in payloads.items():
        data = _canonical(obj)
        Path(bundle_dir, f"{kind}.json").write_bytes(data)
        for ref in manifest["artifacts"]:
            if ref["id"] == kind:
                ref["bytes"] = len(data)
                ref["sha256"] = hashlib.sha256(data).hexdigest()
    Path(bundle_dir, "manifest.json").write_bytes(
        _canonical(manifest))


def test_bind_accepts_pristine_rejects_rewrite(tmp_path):
    bundle = _failing_bundle(tmp_path)
    receipt = _signed_receipt_for(bundle)
    keys = {KID: KEY}
    ok = bundles_module.verify_bundle_against_receipt(
        bundle, receipt, keys)
    assert ok == {"bound": True, "reason":
                  "manifest bytes + 3 artifact digest(s) match "
                  "the signed receipt"}
    # Attacker: rewrite stages to a passing shape and recompute
    # the manifest digests (self-consistent forgery).
    backpack = "Sauce Labs Backpack"
    forged = [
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
    pristine = bundles_module.verify_bundle(bundle, run_id="bind")
    assert pristine.status == "verified"
    assert pristine.all_satisfied is False
    _rewrite_manifest(bundle, {
        "stages": forged,
        "expected": {"username": "standard_user",
                     "items": [backpack], "sort": "none"}})
    # The documented hole: the unsigned bundle verifies the
    # forged evidence (verdict flips False -> True).
    verdict = bundles_module.verify_bundle(bundle, run_id="bind")
    assert verdict.status == "verified"
    assert verdict.all_satisfied is True
    # The fix: the signed receipt no longer binds it.
    bound = bundles_module.verify_bundle_against_receipt(
        bundle, receipt, keys)
    assert bound["bound"] is False
    assert "manifest_root" in bound["reason"]


def test_bind_rejects_unsigned_wrongkey_tampered(tmp_path):
    bundle = _failing_bundle(tmp_path)
    receipt = _signed_receipt_for(bundle)
    keys = {KID: KEY}
    unsigned = {k: v for k, v in receipt.items()
                if k not in ("signature", "signer")}
    assert bundles_module.verify_bundle_against_receipt(
        bundle, unsigned, keys)["bound"] is False
    assert bundles_module.verify_bundle_against_receipt(
        bundle, receipt, {"other": KEY})["bound"] is False
    tampered = json.loads(json.dumps(receipt))
    tampered["evidence"]["digests"]["stages"] = "0" * 64
    assert bundles_module.verify_bundle_against_receipt(
        bundle, tampered, keys)["bound"] is False
    assert bundles_module.verify_bundle_against_receipt(
        bundle, {"nope": 1}, keys)["bound"] is False


def test_bind_cli_exit_codes(tmp_path):
    bundle = _failing_bundle(tmp_path)
    receipt = _signed_receipt_for(bundle)
    receipt_path = tmp_path / "r.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    key_path = tmp_path / "k.txt"
    key_path.write_text(f"{KID}:{KEY.hex()}",
                        encoding="utf-8")
    good = subprocess.run(
        [sys.executable, "-m", "benchmarks.bundles", "bind",
         str(bundle), "--receipt", str(receipt_path),
         "--key", f"@{key_path}"],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT))
    assert good.returncode == 0, good.stderr + good.stdout
    assert '"bound": true' in good.stdout
    _rewrite_manifest(bundle, {"stages": [
        {"stage": "login",
         "state": {"logged_in": True}}]})
    bad = subprocess.run(
        [sys.executable, "-m", "benchmarks.bundles", "bind",
         str(bundle), "--receipt", str(receipt_path),
         "--key", f"@{key_path}"],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT))
    assert bad.returncode == 1
    assert '"bound": false' in bad.stdout
