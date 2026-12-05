"""G05: offline evidence bundles and fresh-process verification.

Bundles freeze the exact judged inputs (observation, stages, expected)
with digests; verify_bundle recomputes the verdict from the bundle
alone. Tampered, moved-mismatched, or incomplete bundles abstain.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from benchmarks import bundles as bundles_module
from benchmarks import contracts as contracts_module
from benchmarks.observer import ActionLog
from tests.test_g04_adversarial import POSITIVE
from workbench.executor import Executor
from workbench.store import Store

NOW = "2026-12-05T12:00:00.000Z"


@pytest.fixture(scope="module", autouse=True)
def _registry():
    contracts_module.default_registry()


def _snap(run_id="r"):
    return {"run_id": run_id, "captured_at": NOW}


def _build(tmp_path, name="pypi", run_id="r"):
    stages, expected = POSITIVE[name]
    bundle = bundles_module.build_bundle(
        tmp_path / f"{run_id}.bundle", run_id=run_id,
        contract=name, origin="local", snapshot=_snap(run_id),
        stages=[dict(s) for s in stages], expected=dict(expected))
    return bundle, stages, expected


# -- roundtrips: offline verdict equals live verdict ---------------------


@pytest.mark.parametrize("name", sorted(POSITIVE))
def test_bundle_roundtrip_matches_live(tmp_path, name):
    bundle, stages, expected = _build(tmp_path, name)
    live = contracts_module.judge_contract(
        name, _snap(), stages, expected, run_id="r")
    assert live.all_satisfied is True
    off = bundles_module.verify_bundle(bundle, run_id="r")
    assert off.status == live.status == "verified"
    assert off.all_satisfied is True
    assert [(c.check_id, c.satisfied) for c in off.checks] == [
        (c.check_id, c.satisfied) for c in live.checks]


def test_bundle_roundtrip_legacy_p1p3(tmp_path):
    from benchmarks import verifier as verifier_module

    snap = {"run_id": "r", "confirmation_visible": True,
            "items": ["Acme"], "captured_at": NOW}
    bundle = bundles_module.build_bundle(
        tmp_path / "r.bundle", run_id="r", contract=None,
        origin="local", snapshot=dict(snap), stages=[],
        expected="Acme")
    live = verifier_module.verify_postconditions(
        snapshot=snap, expected_stored_name="Acme",
        snapshot_ref="s", run_id="r")
    off = bundles_module.verify_bundle(bundle, run_id="r")
    assert off.status == "verified"
    assert off.all_satisfied == live.all_satisfied is True
    assert [c.check_id for c in off.checks] == ["P1", "P2", "P3"]


def test_bundle_moved_directory_still_verifies(tmp_path):
    bundle, _, _ = _build(tmp_path)
    moved = tmp_path / "elsewhere" / "deep" / "r.bundle"
    moved.parent.mkdir(parents=True)
    Path(bundle).rename(moved)
    off = bundles_module.verify_bundle(str(moved), run_id="r")
    assert (off.status, off.all_satisfied) == ("verified", True)


def test_verify_in_fresh_process(tmp_path):
    bundle, _, _ = _build(tmp_path)
    code = (
        "import json, sys; "
        "sys.path.insert(0, '.'); "
        "from benchmarks import bundles, contracts; "
        "contracts.default_registry(); "
        "r = bundles.verify_bundle(sys.argv[1], run_id='r'); "
        "print(json.dumps(r.to_dict(), sort_keys=True))")
    first = subprocess.run(
        [sys.executable, "-c", code, bundle], capture_output=True,
        text=True, timeout=120, cwd=".")
    assert first.returncode == 0, first.stderr
    doc = json.loads(first.stdout)
    assert doc["status"] == "verified"
    assert doc["all_satisfied"] is True
    assert [c["check_id"] for c in doc["checks"]] == ["PY1", "PY2"]
    # Deterministic: a second fresh process agrees byte-for-byte.
    second = subprocess.run(
        [sys.executable, "-c", code, bundle], capture_output=True,
        text=True, timeout=120, cwd=".")
    assert second.stdout == first.stdout


def test_verify_is_read_only(tmp_path):
    bundle, _, _ = _build(tmp_path)
    before = sorted((p.name, p.stat().st_size)
                    for p in Path(bundle).iterdir())
    bundles_module.verify_bundle(bundle, run_id="r")
    after = sorted((p.name, p.stat().st_size)
                   for p in Path(bundle).iterdir())
    assert before == after


def test_cli_verify(tmp_path):
    bundle, _, _ = _build(tmp_path)
    done = subprocess.run(
        [sys.executable, "-m", "benchmarks.bundles", "verify",
         bundle, "--run-id", "r"],
        capture_output=True, text=True, timeout=120, cwd=".")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["all_satisfied"] is True
    usage = subprocess.run(
        [sys.executable, "-m", "benchmarks.bundles", "bogus"],
        capture_output=True, text=True, timeout=60, cwd=".")
    assert usage.returncode == 2


# -- tampering: every integrity failure abstains --------------------------


def _manifest(bundle):
    return json.loads((Path(bundle) / "manifest.json").read_text())


def _write_manifest(bundle, manifest):
    (Path(bundle) / "manifest.json").write_text(json.dumps(manifest))


def test_corrupted_snapshot_abstains(tmp_path):
    bundle, _, _ = _build(tmp_path)
    path = Path(bundle) / "snapshot.json"
    path.write_text(path.read_text().replace("r", "x"))
    off = bundles_module.verify_bundle(bundle, run_id="r")
    assert off.status == "unavailable"
    assert "digest mismatch" in off.unavailable_reason


def test_missing_artifact_abstains(tmp_path):
    bundle, _, _ = _build(tmp_path)
    (Path(bundle) / "stages.json").unlink()
    off = bundles_module.verify_bundle(bundle, run_id="r")
    assert off.status == "unavailable"


def test_substituted_expected_abstains(tmp_path):
    bundle, _, _ = _build(tmp_path)
    (Path(bundle) / "expected.json").write_text(
        json.dumps({"package": "evil"}))
    off = bundles_module.verify_bundle(bundle, run_id="r")
    assert off.status == "unavailable"


def test_traversal_manifest_rejected(tmp_path):
    bundle, _, _ = _build(tmp_path)
    manifest = _manifest(bundle)
    manifest["artifacts"][0]["path"] = "../snapshot.json"
    _write_manifest(bundle, manifest)
    off = bundles_module.verify_bundle(bundle)
    assert off.status == "unavailable"
    assert "escapes bundle" in off.unavailable_reason


def test_absolute_path_manifest_rejected(tmp_path):
    bundle, _, _ = _build(tmp_path)
    manifest = _manifest(bundle)
    manifest["artifacts"][0]["path"] = "/etc/hostname"
    _write_manifest(bundle, manifest)
    off = bundles_module.verify_bundle(bundle)
    assert off.status == "unavailable"


def test_symlink_escape_rejected(tmp_path):
    bundle, _, _ = _build(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"run_id": "r"}))
    link = Path(bundle) / "stages.json"
    link.unlink()
    link.symlink_to(outside)
    off = bundles_module.verify_bundle(bundle)
    assert off.status == "unavailable"
    assert ("escapes bundle" in off.unavailable_reason
            or "mismatch" in off.unavailable_reason)


def test_duplicate_ids_rejected(tmp_path):
    bundle, _, _ = _build(tmp_path)
    manifest = _manifest(bundle)
    manifest["artifacts"].append(dict(manifest["artifacts"][0]))
    _write_manifest(bundle, manifest)
    off = bundles_module.verify_bundle(bundle)
    assert off.status == "unavailable"
    assert "duplicate" in off.unavailable_reason


def test_unknown_version_rejected(tmp_path):
    bundle, _, _ = _build(tmp_path)
    manifest = _manifest(bundle)
    manifest["bundle_version"] = 99
    _write_manifest(bundle, manifest)
    off = bundles_module.verify_bundle(bundle)
    assert off.status == "unavailable"
    assert "unsupported bundle version" in off.unavailable_reason


def test_oversized_manifest_rejected(tmp_path):
    bundle, _, _ = _build(tmp_path)
    (Path(bundle) / "manifest.json").write_text(
        json.dumps({"pad": "x" * (2 * 1024 * 1024)}))
    off = bundles_module.verify_bundle(bundle)
    assert off.status == "unavailable"
    assert "size cap" in off.unavailable_reason


def test_too_many_artifacts_rejected(tmp_path):
    bundle, _, _ = _build(tmp_path)
    manifest = _manifest(bundle)
    manifest["artifacts"] += [
        {"id": f"extra-{i}", "path": "snapshot.json",
         "kind": "snapshot", "bytes": 1, "sha256": "x"}
        for i in range(70)]
    _write_manifest(bundle, manifest)
    off = bundles_module.verify_bundle(bundle)
    assert off.status == "unavailable"
    assert "too many" in off.unavailable_reason


def test_unknown_contract_is_unavailable_not_verdict(tmp_path):
    bundle = bundles_module.build_bundle(
        tmp_path / "r.bundle", run_id="r", contract="nope",
        origin="local", snapshot=_snap(), stages=[],
        expected={})
    off = bundles_module.verify_bundle(bundle, run_id="r")
    assert off.status == "unavailable"


def test_wrong_run_binding_rejected(tmp_path):
    bundle, _, _ = _build(tmp_path)
    off = bundles_module.verify_bundle(bundle, run_id="other")
    assert off.status == "unavailable"
    assert "other" in off.unavailable_reason


def test_snapshot_run_mismatch_rejected(tmp_path):
    stages, expected = POSITIVE["pypi"]
    bundle = bundles_module.build_bundle(
        tmp_path / "r.bundle", run_id="r", contract="pypi",
        origin="local", snapshot=_snap(run_id="r"),
        stages=[dict(s) for s in stages], expected=dict(expected))
    snap_path = Path(bundle) / "snapshot.json"
    doc = json.loads(snap_path.read_text())
    doc["run_id"] = "forged"
    snap_path.write_text(json.dumps(doc, sort_keys=True))
    # Digest no longer matches either — both layers agree.
    off = bundles_module.verify_bundle(bundle, run_id="r")
    assert off.status == "unavailable"


# -- builder validation ----------------------------------------------------


def test_build_rejects_bad_inputs(tmp_path):
    with pytest.raises(ValueError, match="run id"):
        bundles_module.build_bundle(tmp_path / "b", run_id="",
                                    contract="pypi", origin="local",
                                    snapshot=None, stages=[],
                                    expected={})
    with pytest.raises(ValueError, match="stages must be a list"):
        bundles_module.build_bundle(tmp_path / "b", run_id="r",
                                    contract="pypi", origin="local",
                                    snapshot=None, stages={},
                                    expected={})
    with pytest.raises(ValueError, match="mapping expectation"):
        bundles_module.build_bundle(tmp_path / "b", run_id="r",
                                    contract="pypi", origin="local",
                                    snapshot=None, stages=[],
                                    expected="x")


# -- executor integration: finished runs carry verifiable bundles ---------


def _finish_row(store):
    return store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "s", "trial_kind": "adhoc",
        "status": "running", "verdict": "pending"})


def test_finished_run_bundle_matches_row_verdict(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        executor = Executor(store, tmp_path / "wb")
        exec_id = _finish_row(store)
        executor._finish(
            exec_id, {"status": "succeeded", "agent_run_id": exec_id,
                      "observation": {"snapshot": {
                          "run_id": exec_id,
                          "confirmation_visible": True,
                          "items": ["Acme"],
                          "captured_at": NOW}}},
            time.monotonic(), {"started_at": NOW},
            ActionLog(run_id=exec_id), "http://x/",
            {"verify": None, "expected": "Acme"})
        record = store.get_execution(exec_id)
        assert record["verdict"] == "verified-success"
        assert record["bundle_path"] is not None
        off = bundles_module.verify_bundle(
            record["bundle_path"], run_id=exec_id)
        assert off.status == "verified"
        assert off.all_satisfied is True
    finally:
        store.close()
