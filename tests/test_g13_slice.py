"""G13: the vertical slice — Guard -> lifecycle -> Veritas ->
Chronicle -> Proof through one code-claim flow.

All three outcome types run through the real bridge: success,
false claim, and missing evidence (timeout abstains). Policy
denial and the approval loop are enforced, not logged.
"""

import json
import subprocess
from pathlib import Path

import pytest

from guard import authz as authz_module
from veritas import codecheck as codecheck_module
from workbench import codeclaim as codeclaim_module
from workbench.store import Store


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


@pytest.fixture()
def demo(tmp_path):
    info = codecheck_module.build_demo_repo(tmp_path)
    yield info
    subprocess.run(["git", "-C", info["repo"], "worktree", "prune"],
                   capture_output=True, timeout=60, check=False)


@pytest.fixture()
def env(tmp_path):
    store = Store(tmp_path / "w.db")
    authz = authz_module.AuthorizationGateway()
    yield store, authz, tmp_path
    store.close()


def _checks(store, exec_id):
    # SQLite stores tri-state as 0/1/NULL: normalize to bool/None.
    out = {}
    for c in store.get_execution(exec_id)["checks"]:
        value = c["satisfied"]
        out[c["check_id"]] = None if value is None else bool(value)
    return out


# -- the three outcome types --------------------------------------------


@needs_harness
def test_slice_success_variant(demo, env):
    store, authz, tmp_path = env
    claim = codecheck_module.demo_claim(demo["fix"])
    exec_id = codeclaim_module.submit(
        store, authz, demo["repo"], claim,
        trust="local",
        artifacts_root=tmp_path / "art",
        worktree_parent=tmp_path)
    record = store.get_execution(exec_id)
    assert record["workflow_id"] == "code-claim"
    assert record["driver"] == "codecheck"
    assert record["status"] == "succeeded"
    assert record["verdict"] == "verified-success"
    checks = _checks(store, exec_id)
    assert checks["tests-pass"] is True
    assert all(v is True for v in checks.values())
    assert len(record["actions"]) == 1
    assert record["actions"][0]["outcome"] == "ok"
    receipt = json.loads(
        Path(record["receipt_path"]).read_text(encoding="utf-8"))
    assert receipt["verification"]["verdict"] == "verified-success"
    assert receipt["policy_decisions"] == [
        {"action": "codecheck.run", "decision": "allow"}]
    rows = store.list_events(exec_id, page_size=500)["rows"]
    kinds = [r["kind"] for r in rows]
    for expected in ("goal", "policy", "lifecycle", "observation",
                     "condition", "verdict", "receipt"):
        assert expected in kinds, kinds
    assert [r["seq"] for r in rows] == list(range(1, len(rows) + 1))


@needs_harness
def test_slice_false_claim_variant(demo, env):
    store, authz, tmp_path = env
    claim = codecheck_module.demo_claim(demo["regression"])
    exec_id = codeclaim_module.submit(
        store, authz, demo["repo"], claim,
        trust="local",
        artifacts_root=tmp_path / "art",
        worktree_parent=tmp_path)
    record = store.get_execution(exec_id)
    assert record["status"] == "failed"
    assert record["verdict"] == "verified-failure"
    checks = _checks(store, exec_id)
    assert checks["path-changed-0"] is True
    assert checks["tests-pass"] is False
    receipt = json.loads(
        Path(record["receipt_path"]).read_text(encoding="utf-8"))
    assert receipt["verification"]["verdict"] == "verified-failure"


@needs_harness
def test_slice_missing_evidence_variant_abstains(demo, env):
    store, authz, tmp_path = env
    claim = codecheck_module.demo_claim(
        demo["fix"], test_file="tests/test_slow.py")
    exec_id = codeclaim_module.submit(
        store, authz, demo["repo"], claim, timeout=5,
        trust="local",
        artifacts_root=tmp_path / "art",
        worktree_parent=tmp_path)
    record = store.get_execution(exec_id)
    assert record["status"] == "succeeded"
    assert record["verdict"] == "insufficient-evidence"
    checks = _checks(store, exec_id)
    assert checks["tests-pass"] is None
    assert checks["path-changed-0"] is True
    assert record["actions"][0]["outcome"] == "error"
    assert record["actions"][0]["error_type"] == "TimeoutExpired"


# -- Guard enforcement ---------------------------------------------------


def test_slice_denied_policy_creates_no_run(demo, env):
    store, _, tmp_path = env
    denied = authz_module.AuthorizationGateway(rules=(
        authz_module.PolicyRule(action="*", scope={},
                               effect="deny", reason="locked"),))
    claim = codecheck_module.demo_claim(demo["fix"])
    with pytest.raises(authz_module.ApprovalDeniedError):
        codeclaim_module.submit(
            store, denied, demo["repo"], claim,
            trust="local",
            artifacts_root=tmp_path / "art",
            worktree_parent=tmp_path)
    assert store.count() == 0


@needs_harness
def test_slice_approval_loop(demo, env):
    store, _, tmp_path = env
    gated = authz_module.AuthorizationGateway(rules=(
        authz_module.PolicyRule(
            action="codecheck.run", scope={}, effect="require-approval",
            reason="owner must approve test execution"),
        authz_module.PolicyRule(action="*", scope={}, effect="deny",
                               reason="default"),))
    claim = codecheck_module.demo_claim(demo["fix"])
    with pytest.raises(authz_module.ApprovalRequiredError):
        codeclaim_module.submit(
            store, gated, demo["repo"], claim,
            trust="local",
            artifacts_root=tmp_path / "art",
            worktree_parent=tmp_path)
    assert store.count() == 0
    request_id = gated.request_approval(
        "codecheck.run",
        {"repo": demo["repo"], "sha": demo["fix"]},
        {"repo": demo["repo"], **dict(claim)})
    token = gated.approve(request_id)
    exec_id = codeclaim_module.submit(
        store, gated, demo["repo"], claim, approval=token,
        trust="local",
        artifacts_root=tmp_path / "art",
        worktree_parent=tmp_path)
    assert store.get_execution(exec_id)["verdict"] == "verified-success"
    receipt = json.loads(Path(store.get_execution(exec_id)[
        "receipt_path"]).read_text(encoding="utf-8"))
    assert receipt["policy_decisions"] == [
        {"action": "codecheck.run", "decision": "approved"}]


def test_slice_bad_claims_rejected_before_any_row(demo, env):
    store, authz, tmp_path = env
    for bad in ({"sha": "nope"}, {"repo": 1}, None):
        with pytest.raises(codeclaim_module.CodeclaimError):
            codeclaim_module.submit(
                store, authz, demo["repo"] if bad != {"repo": 1}
                else 123, bad if isinstance(bad, dict) else {},
                trust="local",
                artifacts_root=tmp_path / "art",
                worktree_parent=tmp_path)
    assert store.count() == 0


@needs_harness
def test_slice_broken_repo_marks_error_not_raise(demo, env):
    store, authz, tmp_path = env
    claim = codecheck_module.demo_claim(demo["fix"])
    # Missing directories are rejected before any row exists...
    with pytest.raises(codeclaim_module.CodeclaimError):
        codeclaim_module.submit(
            store, authz, str(tmp_path / "no-such-repo"), claim,
            trust="local",
            artifacts_root=tmp_path / "art",
            worktree_parent=tmp_path)
    assert store.count() == 0
    # ...while a directory that is not a git repo judges the
    # claim false: the commit verifiably does not exist there.
    plain = tmp_path / "plain"
    plain.mkdir()
    exec_id = codeclaim_module.submit(
        store, authz, str(plain), claim,
        trust="local",
        artifacts_root=tmp_path / "art",
        worktree_parent=tmp_path)
    record = store.get_execution(exec_id)
    assert record["status"] == "failed"
    assert record["verdict"] == "verified-failure"


@needs_harness
def test_slice_concurrent_same_claims_do_not_corrupt(demo, env):
    import threading

    store, authz, tmp_path = env
    claim = codecheck_module.demo_claim(demo["fix"])
    results = []
    errors = []

    def one():
        try:
            results.append(codeclaim_module.submit(
                store, authz, demo["repo"], dict(claim),
                trust="local",
                artifacts_root=tmp_path / "art",
                worktree_parent=tmp_path))
        except Exception as exc:  # noqa: BLE001 — collected
            errors.append(exc)

    threads = [threading.Thread(target=one) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=300)
    assert not errors
    assert len(results) == 3
    assert len(set(results)) == 3
    for exec_id in results:
        assert store.get_execution(exec_id)["verdict"] == \
            "verified-success"


def test_slice_busy_lanes_raise_retryable(demo, env):
    store, authz, tmp_path = env
    claim = codecheck_module.demo_claim(demo["fix"])
    lanes = codeclaim_module._lanes()
    held = []
    try:
        for _ in range(4):
            assert lanes.acquire(blocking=False)
            held.append(True)
        with pytest.raises(codeclaim_module.CodecheckBusyError):
            codeclaim_module.submit(
                store, authz, demo["repo"], dict(claim),
                trust="local",
                artifacts_root=tmp_path / "art",
                worktree_parent=tmp_path)
        assert store.count() == 0
    finally:
        for _ in held:
            lanes.release()


@needs_harness
def test_slice_unexpected_failure_marks_typed_error(demo, env):
    store, authz, tmp_path = env
    claim = codecheck_module.demo_claim(demo["fix"])
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    exec_id = codeclaim_module.submit(
        store, authz, demo["repo"], dict(claim),
        trust="local",
        artifacts_root=tmp_path / "art",
        worktree_parent=blocker)
    record = store.get_execution(exec_id)
    assert record["status"] == "error"
    assert record["error_type"] not in ("", None)
    assert record["verdict"] == "insufficient-evidence"
