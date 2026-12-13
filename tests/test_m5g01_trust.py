"""M5-G01: trust boundaries — refusal-first execution scoping.

F-M5-1 (HIGH): codecheck executes untrusted-repo tests even
  when no OS sandbox probes alive (``require_sandbox`` defaults
  False and the HTTP path cannot opt in). Now ``trust`` scopes
  execution: untrusted (default) refuses sandbox-less; only an
  explicit ``trust="local"`` runs, carrying its honest label.
F-M5-2 (MED): a process crash mid-recovery wedges the plan's
  idempotency key on "reserved" forever. Keys now carry an
  owner + lease: stale reservations are taken over (single
  winner), the orphaned attempt is marked (outcome unknown),
  and re-drive needs a fresh operator decision + approval.
F-M5-3 (MED): netproxy resolves DNS at decide time and again
  at connect time (F10 race). Names now resolve exactly once;
  forwards and tunnels open to the vetted address.
F-M5-4 (LOW): unsigned receipts claimed "evidence digests
  check" without checking any digest. The reason now states
  that no signature was checked because none exists.
"""

import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from benchmarks import netguard as netguard_module
from benchmarks import netproxy as netproxy_module
from benchmarks import receipts as receipts_module
from guard import authz as authz_module
from recovery import plans as plans_module
from tools import sandbox as sandbox_module
from veritas import codecheck as codecheck_module
from workbench.store import RECOVERY_KEY_LEASE_S, Store

# ruff: noqa: F811 — `server` is the imported live-server fixture;
# ruff: noqa: F401 — imported for the fixture, used by name below.
from tests.test_workbench_server import server  # noqa: F401


def _harness_ok():
    try:
        codecheck_module._preflight_pretest()
    except Exception:
        return False
    return True


needs_harness = pytest.mark.skipif(
    not _harness_ok(),
    reason="this interpreter cannot run the isolated test harness "
           "(needs pytest outside user-site)")


def _sandbox_alive():
    mechanism, _ = sandbox_module._sandbox_labels()
    return mechanism is not None


needs_sandbox = pytest.mark.skipif(
    not _sandbox_alive(),
    reason="no OS sandbox probes alive on this host; the "
           "sandbox-less paths are covered by the refusal and "
           "trust-local tests in this file")


@pytest.fixture()
def demo(tmp_path):
    info = codecheck_module.build_demo_repo(tmp_path)
    yield info
    subprocess.run(["git", "-C", info["repo"], "worktree", "prune"],
                   capture_output=True, timeout=60, check=False)


@pytest.fixture()
def allow_authz():
    return authz_module.AuthorizationGateway(rules=(
        authz_module.PolicyRule(action="*", scope={},
                               effect="allow"),))


@pytest.fixture()
def store(tmp_path):
    handle = Store(tmp_path / "m5g01.db")
    try:
        yield handle
    finally:
        handle.close()


# -- F-M5-1: trust-scoped execution ----------------------------------


def _no_sandbox(monkeypatch):
    monkeypatch.setattr(sandbox_module, "_sandbox_cache",
                        (None, "none(test)"))


@needs_harness
def test_untrusted_refuses_without_sandbox_before_execution(
        demo, tmp_path, monkeypatch):
    _no_sandbox(monkeypatch)
    claim = codecheck_module.demo_claim(demo["fix"])
    with pytest.raises(codecheck_module.ClaimError,
                       match="refusing to execute untrusted"):
        codecheck_module.verify_claim(
            demo["repo"], claim, worktree_parent=tmp_path)
    # Refused before any checkout: no worktree was created.
    listed = subprocess.run(
        ["git", "-C", demo["repo"], "worktree", "list"],
        capture_output=True, text=True, timeout=60, check=False)
    assert len(listed.stdout.splitlines()) == 1


@needs_harness
def test_local_proceeds_without_sandbox_labeled(
        demo, tmp_path, monkeypatch):
    _no_sandbox(monkeypatch)
    claim = codecheck_module.demo_claim(demo["fix"])
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path,
        trust="local")
    assert result["status"] == "verified-success"
    assert result["test_record"]["sandbox"].startswith("none(")


@needs_sandbox
@needs_harness
def test_default_proceeds_when_sandbox_alive(demo, tmp_path):
    claim = codecheck_module.demo_claim(demo["fix"])
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path)
    assert result["status"] == "verified-success"
    assert not result["test_record"]["sandbox"].startswith("none(")


def test_bad_trust_value_refused(demo, tmp_path):
    claim = codecheck_module.demo_claim(demo["fix"])
    with pytest.raises(codecheck_module.ClaimError,
                       match="must be one of"):
        codecheck_module.verify_claim(
            demo["repo"], claim, worktree_parent=tmp_path,
            trust="mallory")


def test_http_bad_trust_is_400(server, demo):
    call, _ = server
    claim = codecheck_module.demo_claim(demo["fix"])
    status, body = call(
        "POST", "/api/workbench/codeclaims",
        {"repo": demo["repo"], "claim": claim,
         "trust": "mallory"})
    assert status == 400
    assert "must be one of" in body["error"]


@needs_harness
def test_http_untrusted_refused_row_without_sandbox(
        server, tmp_path, monkeypatch):
    _no_sandbox(monkeypatch)
    call, _ = server
    info = codecheck_module.build_demo_repo(tmp_path)
    try:
        status, body = call(
            "POST", "/api/workbench/codeclaims",
            {"repo": info["repo"],
             "claim": codecheck_module.demo_claim(info["fix"])})
        assert status == 201, body
        status, record = call(
            "GET", f"/api/workbench/executions/{body['id']}")
        assert status == 200
        run = record["execution"]
        assert run["status"] == "error"
        assert "untrusted" in (run["error"] or "")
    finally:
        subprocess.run(["git", "-C", info["repo"], "worktree",
                        "prune"],
                       capture_output=True, timeout=60, check=False)


def test_sdk_sends_trust_declaration():
    from chimera.sdk import Client

    seen = {}

    def _fake_call(self, method, path, body=None, **kwargs):
        seen.update(body or {})
        return {"id": "x"}

    client = Client("http://127.0.0.1:9", timeout=1)
    import unittest.mock as mock

    with mock.patch.object(Client, "_call", _fake_call):
        try:
            client.submit_codeclaim("/tmp", {"sha": "a" * 40},
                                    trust="local")
        except Exception:
            pass
    assert seen.get("trust") == "local"
    seen.clear()
    with mock.patch.object(Client, "_call", _fake_call):
        try:
            client.submit_codeclaim("/tmp", {"sha": "a" * 40})
        except Exception:
            pass
    assert seen.get("trust") == "untrusted"


@needs_harness
def test_cli_default_refuses_and_trust_local_runs(demo, tmp_path):
    # A child with no sandbox on PATH probes none: git is the
    # only tool it gets (via symlink), so execution inputs stay
    # intact while the sandbox probe fails closed.
    git = None
    for candidate in ("/usr/bin/git", "/bin/git"):
        if os.path.exists(candidate):
            git = candidate
    if git is None:
        pytest.skip("no system git to isolate the child PATH")
    bindir = tmp_path / "neutered-bin"
    bindir.mkdir()
    os.symlink(git, bindir / "git")
    env = dict(os.environ, PATH=str(bindir))
    claim_path = tmp_path / "claim.json"
    claim_path.write_text(json.dumps(codecheck_module.demo_claim(
        demo["fix"])))
    root = str(Path(__file__).resolve().parent.parent)
    argv = [sys.executable, "-m", "veritas.codecheck",
           "--repo", demo["repo"], "--claim", str(claim_path),
           "--worktree-parent", str(tmp_path)]
    refused = subprocess.run(
        argv, capture_output=True, text=True, timeout=300,
        cwd=root, env=env)
    assert refused.returncode == 3, refused.stdout
    assert "refusing to execute untrusted" in refused.stderr
    allowed = subprocess.run(
        argv + ["--trust-local"], capture_output=True, text=True,
        timeout=300, cwd=root, env=env)
    assert allowed.returncode == 0, allowed.stderr
    assert json.loads(allowed.stdout)["status"] == \
        "verified-success"


# -- F-M5-2: recovery lease + fencing --------------------------------


def _failed_run(store, **over):
    base = {"workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "status": "failed",
            "verdict": "unresolved", "error": "boom",
            "error_type": "TimeoutError",
            "submit_params_json": json.dumps(
                {"project_name": "Acme", "scenario": "normal"})}
    base.update(over)
    return store.create_execution(base)


class _StubExecutor:
    def __init__(self):
        self.submitted = []

    def submit(self, workflow_id, driver, params):
        self.submitted.append((workflow_id, driver, params))
        return "exec-new"


def _backdate(store, key):
    store._conn.execute(
        "UPDATE recovery_keys SET updated_at=? WHERE key=?",
        ("2000-01-01T00:00:00.000+00:00", key))
    store._conn.commit()


def test_fresh_reserved_stays_duplicate(store):
    exec_id = _failed_run(store)
    first = store.reserve_recovery_key("k1", exec_id, "retry:x",
                                       owner="a")
    assert first["duplicate"] is False
    again = store.reserve_recovery_key("k1", exec_id, "retry:x",
                                       owner="b")
    assert again["duplicate"] is True
    assert again.get("takeover") is None
    assert again["owner"] == "a"


def test_stale_takeover_single_winner_sequential(store):
    exec_id = _failed_run(store)
    store.reserve_recovery_key("k1", exec_id, "retry:x",
                               owner="dead")
    _backdate(store, "k1")
    won = store.reserve_recovery_key("k1", exec_id, "retry:x",
                                     owner="b")
    assert won["duplicate"] is False
    assert won["takeover"] is True
    assert won["owner"] == "b"
    assert won["prior"]["owner"] == "dead"
    lost = store.reserve_recovery_key("k1", exec_id, "retry:x",
                                      owner="c")
    assert lost["duplicate"] is True
    assert lost.get("takeover") is None


def test_stale_takeover_single_winner_concurrent(store):
    import concurrent.futures

    exec_id = _failed_run(store)
    store.reserve_recovery_key("kc", exec_id, "retry:x",
                               owner="dead")
    _backdate(store, "kc")
    path = str(store.path)

    def _grab(tag):
        handle = Store(path)
        try:
            for _ in range(100):
                try:
                    return handle.reserve_recovery_key(
                        "kc", exec_id, "retry:x", owner=tag)
                except sqlite3.OperationalError:
                    time.sleep(0.01)
            raise AssertionError("store stayed locked")
        finally:
            handle.close()

    with concurrent.futures.ThreadPoolExecutor(
            max_workers=4) as pool:
        held = list(pool.map(_grab, ("t1", "t2", "t3", "t4")))
    assert sum(1 for h in held if h.get("takeover")) == 1
    assert sum(1 for h in held if h["duplicate"]) == 3
    live = Store(path)
    try:
        row = live._conn.execute(
            "SELECT * FROM recovery_keys WHERE key=?",
            ("kc",)).fetchone()
        assert row["status"] == "reserved"
        assert row["owner"] in ("t1", "t2", "t3", "t4")
    finally:
        live.close()


def test_late_complete_after_takeover_is_noop(store):
    exec_id = _failed_run(store)
    store.reserve_recovery_key("k2", exec_id, "retry:x",
                               owner="dead")
    _backdate(store, "k2")
    won = store.reserve_recovery_key("k2", exec_id, "retry:x",
                                     owner="b")
    assert won.get("takeover") is True
    # The wedged owner's late completion must not overwrite.
    assert store.complete_recovery_key(
        "k2", "applied", {"new_exec_id": "ghost"},
        owner="dead", fenced=True) is False
    row = store._conn.execute(
        "SELECT * FROM recovery_keys WHERE key=?",
        ("k2",)).fetchone()
    assert row["status"] == "reserved"
    assert row["owner"] == "b"
    assert row["result_json"] is None
    assert store.complete_recovery_key(
        "k2", "applied", {"new_exec_id": "n"},
        owner="b", fenced=True) is True


def test_fenced_release_protects_new_owner(store):
    exec_id = _failed_run(store)
    store.reserve_recovery_key("k3", exec_id, "retry:x",
                               owner="dead")
    _backdate(store, "k3")
    store.reserve_recovery_key("k3", exec_id, "retry:x",
                               owner="b")
    assert store.release_recovery_key(
        "k3", owner="dead", fenced=True) is False
    row = store._conn.execute(
        "SELECT * FROM recovery_keys WHERE key=?",
        ("k3",)).fetchone()
    assert row is not None and row["owner"] == "b"
    assert store.release_recovery_key(
        "k3", owner="b", fenced=True) is True
    row = store._conn.execute(
        "SELECT * FROM recovery_keys WHERE key=?",
        ("k3",)).fetchone()
    assert row is None


def test_legacy_unfenced_complete_still_works(store):
    exec_id = _failed_run(store)
    held = store.reserve_recovery_key("k4", exec_id, "retry:x")
    assert held["duplicate"] is False
    assert store.complete_recovery_key(
        "k4", "applied", {"new_exec_id": "n"}) is True
    again = store.reserve_recovery_key("k4", exec_id, "retry:x")
    assert again["duplicate"] is True
    assert again["status"] == "applied"


def test_crash_wedge_heals_on_explicit_resubmission(
        store, allow_authz):
    exec_id = _failed_run(store)
    plan = {"strategy": "retry", "reason": "blip"}
    fingerprint = plans_module.plan_fingerprint(
        {"strategy": "retry", "reason": "blip", "approvals": {}})
    key = f"recover:{exec_id}:retry:{fingerprint[:16]}"
    # Simulate the crash: reserved key + running attempt, owner
    # gone (no complete/release ever runs).
    store.reserve_recovery_key(
        key, exec_id, "retry:create-project", owner="dead")
    orphan = store.create_recovery_attempt({
        "exec_id": exec_id, "strategy": "retry",
        "status": "running",
        "detail": f"{fingerprint[:16]}: blip",
        "checkpoint_json": "{}"})
    # Fresh reservation wedges resubmission (the old bug shape).
    wedged = plans_module.recover(
        store, _StubExecutor(), allow_authz, exec_id, plan)
    assert wedged["duplicate"] is True
    # After the lease lapses, an explicit resubmission heals.
    _backdate(store, key)
    executor = _StubExecutor()
    healed = plans_module.recover(
        store, executor, allow_authz, exec_id, plan)
    assert healed["duplicate"] is False
    assert healed["status"] == "done", healed
    assert len(executor.submitted) == 1
    rows = {a["id"]: a
            for a in store.list_recovery_attempts(exec_id)}
    assert rows[orphan]["status"] == "error"
    assert "outcome unknown" in rows[orphan]["detail"]


def test_reap_releases_stale_and_marks_attempt(store):
    exec_id = _failed_run(store)
    fingerprint = plans_module.plan_fingerprint(
        {"strategy": "manual", "reason": "look", "approvals": {}})
    key = f"recover:{exec_id}:manual:{fingerprint[:16]}"
    store.reserve_recovery_key(
        key, exec_id, "manual:create-project", owner="dead")
    orphan = store.create_recovery_attempt({
        "exec_id": exec_id, "strategy": "manual",
        "status": "proposed",
        "detail": f"{fingerprint[:16]}: look",
        "checkpoint_json": "{}"})
    _backdate(store, key)
    assert plans_module.reap_stale_recovery_keys(store) == [key]
    rows = {a["id"]: a
            for a in store.list_recovery_attempts(exec_id)}
    assert rows[orphan]["status"] == "error"
    assert "outcome unknown" in rows[orphan]["detail"]
    # Nothing executes during a reap, and the plan resubmits.
    assert store.list_stale_recovery_keys() == []
    held = store.reserve_recovery_key(
        key, exec_id, "manual:create-project", owner="n")
    assert held["duplicate"] is False
    assert held.get("takeover") is None


def test_slow_owner_fencing_loss_flags_and_alerts(
        store, allow_authz):
    # Review finding 1: an owner that holds past the lease while
    # its effect runs loses the key to a taker. Its completion
    # must fail loudly (flag + alert), never silently double.
    exec_id = _failed_run(store)
    plan = {"strategy": "retry", "reason": "slow"}
    fingerprint = plans_module.plan_fingerprint(
        {"strategy": "retry", "reason": "slow", "approvals": {}})
    key = f"recover:{exec_id}:retry:{fingerprint[:16]}"

    class _RacingExecutor(_StubExecutor):
        def submit(self, workflow_id, driver, params):
            new_id = super().submit(workflow_id, driver, params)
            # A taker laps us while our effect runs.
            store._conn.execute(
                "UPDATE recovery_keys SET updated_at=? "
                "WHERE key=?",
                ("2000-01-01T00:00:00.000+00:00", key))
            store._conn.commit()
            taken = store.reserve_recovery_key(
                key, exec_id, "retry:create-project",
                owner="taker")
            assert taken.get("takeover") is True
            return new_id

    result = plans_module.recover(
        store, _RacingExecutor(), allow_authz, exec_id, plan)
    assert result["status"] == "done", result
    rows = {a["id"]: a
            for a in store.list_recovery_attempts(exec_id)}
    flagged = rows[result["attempt_id"]]
    assert "taken over mid-flight" in flagged["detail"]
    alerts = store._conn.execute(
        "SELECT * FROM alerts WHERE kind='error'").fetchall()
    assert any("taken over mid-flight" in dict(a)["summary"]
               for a in alerts)
    # The taker's key stands (our late write did not clobber).
    row = store._conn.execute(
        "SELECT * FROM recovery_keys WHERE key=?",
        (key,)).fetchone()
    assert row["status"] == "reserved"
    assert row["owner"] == "taker"


def test_takeover_annotates_done_attempt(store, allow_authz):
    # Review finding 2: crash between the attempt update and
    # the key completion. The done status stands (the effect
    # ran) but the row is annotated with the duplicate risk.
    exec_id = _failed_run(store)
    plan = {"strategy": "retry", "reason": "half"}
    fingerprint = plans_module.plan_fingerprint(
        {"strategy": "retry", "reason": "half", "approvals": {}})
    key = f"recover:{exec_id}:retry:{fingerprint[:16]}"
    store.reserve_recovery_key(
        key, exec_id, "retry:create-project", owner="dead")
    done_id = store.create_recovery_attempt({
        "exec_id": exec_id, "strategy": "retry",
        "status": "done", "new_exec_id": "exec-ran",
        "detail": f"{fingerprint[:16]}: retrying as exec-ran",
        "checkpoint_json": "{}"})
    _backdate(store, key)
    executor = _StubExecutor()
    healed = plans_module.recover(
        store, executor, allow_authz, exec_id, plan)
    assert healed["status"] == "done", healed
    rows = {a["id"]: a
            for a in store.list_recovery_attempts(exec_id)}
    assert rows[done_id]["status"] == "done"
    assert "never completed" in rows[done_id]["detail"]
    assert "duplicate effect" in rows[done_id]["detail"]


def test_reap_skips_fresh_keys(store):
    exec_id = _failed_run(store)
    store.reserve_recovery_key("kf", exec_id, "retry:x",
                               owner="live")
    assert plans_module.reap_stale_recovery_keys(store) == []
    held = store.reserve_recovery_key("kf", exec_id, "retry:x",
                                      owner="n")
    assert held["duplicate"] is True


def test_reap_lease_matches_store_lease():
    assert plans_module.REAP_LEASE_S == RECOVERY_KEY_LEASE_S


# -- F-M5-3: resolve-once DNS ------------------------------------------------


def test_resolve_vetted_literal_passthrough():
    assert netproxy_module.resolve_vetted("127.0.0.1") == \
        ("127.0.0.1", None)
    assert netproxy_module.resolve_vetted("::1") == ("::1", None)


def _flapping_dns(monkeypatch, first, rest):
    import ipaddress

    calls = []

    def _fake(host, port, *args, **kwargs):
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            # Literal (loopback plumbing): answer itself, unrecorded.
            family = socket.AF_INET6 if ":" in host \
                else socket.AF_INET
            return [(family, socket.SOCK_STREAM, 6, "",
                     (host, port))]
        calls.append(host)
        answer = first if len(calls) == 1 else rest
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                 (answer, port or 0))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake)
    return calls


class _CannedConnection:
    """Fake HTTPConnection: records host/headers, serves canned."""

    instances = []

    def __init__(self, host, port=None, timeout=None):
        self.host = host
        self.port = port
        self.requested = None
        type(self).instances.append(self)

    def request(self, method, path, body=None, headers=None):
        self.requested = (method, path, dict(headers or {}))

    def getresponse(self):
        return _CannedResponse()

    def close(self):
        pass


class _CannedResponse:
    status = 200

    def getheaders(self):
        return [("Content-Type", "text/plain")]

    def read(self, size=-1):
        data = getattr(self, "_left", b"canned-ok")
        out, self._left = data[:size], data[size:]
        return out


def _proxy_policy(name):
    return netguard_module.NetworkPolicy(
        name="m5g01",
        allow_origins=frozenset({f"http://{name}:80",
                                 f"https://{name}:443"}))


def test_proxy_forward_resolves_once_to_first_answer(monkeypatch):
    calls = _flapping_dns(monkeypatch, "93.184.216.34",
                          "169.254.169.254")
    _CannedConnection.instances.clear()
    monkeypatch.setattr("http.client.HTTPConnection",
                        _CannedConnection)
    proxy = netproxy_module.FilteringProxy(
        _proxy_policy("probe.test"))
    try:
        sock = socket.create_connection(("127.0.0.1",
                                         proxy.port), timeout=10)
        try:
            sock.sendall(b"GET http://probe.test/ HTTP/1.1\r\n"
                         b"Host: probe.test\r\n"
                         b"Connection: close\r\n\r\n")
            raw = b""
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                raw += chunk
        finally:
            sock.close()
    finally:
        proxy.close()
    assert b"200" in raw.split(b"\r\n", 1)[0], raw[:200]
    assert b"canned-ok" in raw
    # Exactly one resolution; the forward used its answer, and
    # the Host header kept the original name (virtual hosting).
    assert calls == ["probe.test"]
    assert len(_CannedConnection.instances) == 1
    conn = _CannedConnection.instances[0]
    assert conn.host == "93.184.216.34"
    assert conn.requested[2].get("Host") == "probe.test"


def test_proxy_connect_opens_vetted_address_once(monkeypatch):
    calls = _flapping_dns(monkeypatch, "93.184.216.34",
                          "169.254.169.254")
    opened = []
    real_create = socket.create_connection

    def _spy(address, *args, **kwargs):
        if address[0] not in ("127.0.0.1", "localhost", "::1"):
            opened.append(address)
            ours, peer = socket.socketpair()
            peer.close()
            return ours
        return real_create(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", _spy)
    proxy = netproxy_module.FilteringProxy(
        _proxy_policy("probe.test"))
    try:
        sock = real_create(("127.0.0.1", proxy.port), timeout=10)
        try:
            sock.sendall(b"CONNECT probe.test:443 HTTP/1.1\r\n"
                         b"Host: probe.test\r\n\r\n")
            raw = sock.recv(65536)
        finally:
            sock.close()
    finally:
        proxy.close()
    assert b"200" in raw.split(b"\r\n", 1)[0], raw[:200]
    assert opened == [("93.184.216.34", 443)]
    assert calls == ["probe.test"]


# -- F-M5-4: unsigned receipt wording ----------------------------------------


def test_unsigned_reason_states_no_signature_checked():
    receipt = receipts_module.build_receipt(
        task_id="t", run_id="r", claim="ok",
        status="succeeded", verdict="verified-success")
    report = receipts_module.verify_receipt(receipt)
    assert report["valid"] is False
    assert report["status"] == "unsigned"
    assert "no signature was checked" in report["reason"]


# -- doctor sandbox visibility -----------------------------------------------


def test_doctor_reports_sandbox_label():
    done = subprocess.run(
        [sys.executable, "-m", "chimera", "doctor"],
        capture_output=True, text=True, timeout=120,
        cwd=str(Path(__file__).resolve().parent.parent))
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert "sandbox" in report
    assert report["sandbox"]["label"]
    assert report["sandbox"]["untrusted_codecheck"] in (
        "refused", "sandboxed")
