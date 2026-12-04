"""Tests for tamper-evident execution seals (no browser)."""

import json
import time
from pathlib import Path

import pytest

from tests.test_workbench_executor import (
    _fake_baseline_factory,
    _fake_chimera_factory,
)
from workbench import seal as seal_module
from workbench.executor import Executor
from workbench.store import Store


def _files(tmp_path):
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.write_text('{"v": 1}', encoding="utf-8")
    b.write_text('{"v": 2}', encoding="utf-8")
    return a, b


def test_seal_round_trip(tmp_path):
    a, b = _files(tmp_path)
    dest = seal_module.seal_path_for(tmp_path, "exec-1")
    assert dest.name == "exec-1.seal.json"
    sealed = seal_module.seal_artifacts(
        {"trace": str(a), "snapshot": str(b), "actions": None},
        dest)
    assert sealed == str(dest)
    result = seal_module.verify_seal(sealed, tmp_path)
    assert result["status"] == "sealed"
    assert result["files"]["trace"] == {"ok": True}
    assert result["files"]["actions"]["ok"] is True  # absent at seal


def test_seal_nothing_to_seal(tmp_path):
    assert seal_module.seal_artifacts(
        {"trace": None}, tmp_path / "x.seal.json") is None


def test_verify_binds_record_paths(tmp_path):
    a, b = _files(tmp_path)
    other = tmp_path / "other.json"
    other.write_text('{"v": 3}', encoding="utf-8")
    sealed = seal_module.seal_artifacts(
        {"trace": str(a), "snapshot": str(b)},
        tmp_path / "exec-1.seal.json")
    good = {"trace": str(a), "snapshot": str(b)}
    assert seal_module.verify_seal(sealed, tmp_path,
                                   expected=good)["status"] == "sealed"
    # Database pointer swap to a different real file: the seal's own
    # bytes still verify, but the binding catches the swap.
    swapped = {"trace": str(a), "snapshot": str(other)}
    result = seal_module.verify_seal(sealed, tmp_path, expected=swapped)
    assert result["status"] == "broken"
    assert "differs from the record" in result["reason"]
    # Kind-set mismatch is broken too.
    result = seal_module.verify_seal(sealed, tmp_path,
                                     expected={"trace": str(a)})
    assert result["status"] == "broken"


def test_verify_never_raises_on_bad_input(tmp_path):
    a, _ = _files(tmp_path)
    sealed = seal_module.seal_artifacts(
        {"trace": str(a)}, tmp_path / "exec-1.seal.json")
    assert seal_module.verify_seal(123, tmp_path)["status"] == "broken"
    assert seal_module.verify_seal(sealed, None)["status"] == "broken"
    assert seal_module.verify_seal(sealed, tmp_path,
                                   expected="nope")["status"] == "broken"


def test_symlink_loop_never_raises(tmp_path):
    """Loops report broken (resolve() raises RuntimeError)."""
    loop = tmp_path / "loop"
    try:
        loop.symlink_to(loop)
    except OSError:
        pytest.skip("symlinks unavailable")
    assert seal_module.verify_seal(str(loop), tmp_path)["status"] \
        == "broken"


def test_empty_seal_is_broken(tmp_path):
    empty = tmp_path / "empty.seal.json"
    empty.write_text('{"seal_version": 1, "sealed_at": "t", "files": {}}',
                     encoding="utf-8")
    result = seal_module.verify_seal(str(empty), tmp_path)
    assert result["status"] == "broken"
    assert "no files" in result["reason"]


def test_absent_artifact_rechecked(tmp_path):
    a, _ = _files(tmp_path)
    ghost = tmp_path / "ghost.png"
    sealed = seal_module.seal_artifacts(
        {"trace": str(a), "screenshot": str(ghost)},
        tmp_path / "exec-1.seal.json")
    result = seal_module.verify_seal(sealed, tmp_path)
    assert result["status"] == "sealed"
    assert result["files"]["screenshot"]["ok"] is True
    ghost.write_text("planted", encoding="utf-8")
    planted = seal_module.verify_seal(sealed, tmp_path)
    assert planted["status"] == "broken"
    assert "appeared" in planted["files"]["screenshot"]["reason"]


def test_tamper_is_detected(tmp_path):
    a, b = _files(tmp_path)
    sealed = seal_module.seal_artifacts(
        {"trace": str(a), "snapshot": str(b)},
        tmp_path / "exec-1.seal.json")
    b.write_text('{"v": 999}', encoding="utf-8")  # post-hoc edit
    result = seal_module.verify_seal(sealed, tmp_path)
    assert result["status"] == "broken"
    assert result["files"]["trace"] == {"ok": True}
    assert result["files"]["snapshot"]["ok"] is False


def test_deleted_artifact_is_broken(tmp_path):
    a, _ = _files(tmp_path)
    sealed = seal_module.seal_artifacts(
        {"trace": str(a)}, tmp_path / "exec-1.seal.json")
    a.unlink()
    result = seal_module.verify_seal(sealed, tmp_path)
    assert result["status"] == "broken"


def test_missing_seal_is_unsealed(tmp_path):
    assert seal_module.verify_seal(None, tmp_path)["status"] \
        == "unsealed"
    assert seal_module.verify_seal(str(tmp_path / "nope.json"),
                                   tmp_path)["status"] == "broken"


def test_seal_cannot_read_outside_root(tmp_path):
    inside = tmp_path / "root"
    inside.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("x", encoding="utf-8")
    evil = inside / "evil.seal.json"
    evil.write_text(json.dumps(
        {"seal_version": 1, "sealed_at": "t",
         "files": {"trace": {"path": str(outside),
                             "sha256": "0" * 64}}}), encoding="utf-8")
    result = seal_module.verify_seal(str(evil), inside)
    assert result["status"] == "broken"
    assert result["files"]["trace"]["ok"] is False
    # The seal file itself outside the root is refused unread.
    assert seal_module.verify_seal(str(outside), inside)["status"] \
        == "broken"


def _wait_done(store, exec_id, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        record = store.get_execution(exec_id)
        if record["status"] not in ("queued", "running"):
            return record
        time.sleep(0.05)
    raise AssertionError("execution never finished")


def test_executor_seals_finished_runs(tmp_path, monkeypatch):
    import workbench.executor as executor_module

    def fake_create_project(name, url=None, trace_dir=None, cancel=None,
                            observe=None, browser_factory=None):
        del name, url, cancel, observe, browser_factory
        trace_dir = Path(trace_dir)
        trace_dir.mkdir(parents=True, exist_ok=True)
        trace_path = trace_dir / "agent.json"
        trace_path.write_text(json.dumps({"run_id": "r", "events": []}),
                              encoding="utf-8")
        return {"success": True, "status": "succeeded",
                "project_name": "P", "error": None,
                "trace_path": str(trace_path), "run_id": "r",
                "observation": {"snapshot": {
                    "confirmation_visible": True,
                    "items": ["P"]}}}

    monkeypatch.setattr(executor_module, "create_project",
                        fake_create_project)
    store = Store(tmp_path / "w.db")
    try:
        executor = Executor(store, tmp_path / "wb",
                            chimera_factory=_fake_chimera_factory,
                            baseline_factory=_fake_baseline_factory)
        exec_id = executor.submit("create-project", "chimera",
                                  {"project_name": "P"})
        record = _wait_done(store, exec_id)
        assert record["verdict"] == "verified-success"
        assert record["seal_path"] is not None
        assert Path(record["seal_path"]).is_file()
        live = seal_module.verify_seal(record["seal_path"], tmp_path)
        assert live["status"] == "sealed", live
        # Tampering with a sealed artifact breaks the live check.
        Path(record["snapshot_path"]).write_text("forged",
                                                 encoding="utf-8")
        forged = seal_module.verify_seal(record["seal_path"], tmp_path)
        assert forged["status"] == "broken"
        assert forged["files"]["snapshot"]["ok"] is False
    finally:
        store.close()


