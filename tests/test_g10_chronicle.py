"""G10: chronicle — event chain, graph, failure walk, retention.

Every run leaves an ordered, parent-linked event trail; the evidence
graph mirrors the same rows; failures point at decisive evidence;
exports replay offline; retention only touches old terminal runs.
"""

import json
import time
from pathlib import Path

import pytest

from benchmarks import bundles as bundles_module
from benchmarks import contracts as contracts_module
from tests.test_g04_adversarial import POSITIVE
from tests.test_workbench_executor import (
    _fake_baseline_factory,
    _fake_chimera_factory,
    _wait_terminal,
)
from workbench import chronicle as chronicle_module
from workbench import retention as retention_module
from workbench.executor import Executor
from workbench.store import Store

NOW = "2026-12-05T12:00:00.000Z"


@pytest.fixture(scope="module", autouse=True)
def _registry():
    contracts_module.default_registry()


def _seed(store, exec_id="e1", **over):
    record = {"id": exec_id, "workflow_id": "pypi-package-lookup",
              "driver": "chimera", "scenario_id": "normal",
              "status": "done", "verdict": "verified-success"}
    record.update(over)
    return store.create_execution(record)


def _run_to_end(tmp_path, monkeypatch, **params):
    """A real submit through fake browsers, waited to terminal."""
    store = Store(tmp_path / "w.db")

    def fake_create_project(name, url=None, trace_dir=None, cancel=None,
                            observe=None, browser_factory=None):
        browser, context, wrapped = browser_factory(object())
        wrapped.goto(url)
        wrapped.get_by_label("Project Name").fill(name)
        wrapped.get_by_role("button", name="Create Project").click()
        observation = observe(wrapped) if observe else None
        trace_dir = Path(trace_dir)
        trace_dir.mkdir(parents=True, exist_ok=True)
        (trace_dir / "agent.json").write_text(
            json.dumps({"run_id": "r", "events": []}), encoding="utf-8")
        context.close()
        browser.close()
        return {"success": True, "status": "succeeded",
                "project_name": name, "error": None,
                "trace_path": str(trace_dir / "agent.json"),
                "run_id": "r", "observation": observation}

    monkeypatch.setattr("workbench.executor.create_project",
                        fake_create_project)
    ex = Executor(store, tmp_path / "wb",
                  chimera_factory=_fake_chimera_factory,
                  baseline_factory=_fake_baseline_factory)
    payload = {"project_name": "Acme-S3cret", "scenario": "normal"}
    payload.update(params)
    exec_id = ex.submit("create-project", "chimera", payload)
    record = _wait_terminal(store, exec_id)
    return store, ex, record


# -- emission chain: a real run leaves an ordered linked trail ---------


def test_emission_chain_is_ordered_and_linked(tmp_path, monkeypatch):
    store, _, record = _run_to_end(tmp_path, monkeypatch)
    try:
        assert record["status"] not in ("queued", "running")
        page = store.list_events(record["id"], page_size=500)
        rows = page["rows"]
        assert page["total"] == len(rows) >= 4
        assert [r["seq"] for r in rows] == list(range(1, len(rows) + 1))
        assert rows[0]["kind"] == "goal"
        assert rows[0]["source"] == "executor"
        assert rows[0]["parent_id"] is None
        for prev, cur in zip(rows, rows[1:]):
            assert cur["parent_id"] == prev["id"]
        kinds = [r["kind"] for r in rows]
        assert "verdict" in kinds
        assert "receipt" in kinds
        assert "condition" in kinds
    finally:
        store.close()


def test_emission_summaries_carry_no_param_values(tmp_path, monkeypatch):
    store, _, record = _run_to_end(tmp_path, monkeypatch)
    try:
        rows = store.list_events(record["id"], page_size=500)["rows"]
        assert rows
        for row in rows:
            assert "Acme-S3cret" not in row["summary"]
            assert len(row["summary"]) <= 280
    finally:
        store.close()


def test_record_event_rejects_bad_shapes(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        exec_id = _seed(store)
        with pytest.raises(ValueError):
            store.record_event(exec_id, "nope", "executor", "x")
        with pytest.raises(ValueError):
            store.record_event(exec_id, "goal", "nope", "x")
        with pytest.raises(ValueError):
            store.record_event(exec_id, "goal", "executor", "")
        long_id = store.record_event(
            exec_id, "goal", "executor", "s" * 500)
        rows = store.list_events(exec_id)["rows"]
        assert len(rows[0]["summary"]) <= 280
        assert long_id == rows[0]["id"]
    finally:
        store.close()


# -- graph mirrors the timeline -----------------------------------------


def test_graph_timeline_agreement(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        exec_id = _seed(store)
        store.record_event(exec_id, "goal", "executor", "submitted",
                           correlation_id=exec_id)
        store.record_event(exec_id, "verdict", "judge", "verdict ok",
                           correlation_id=exec_id)
        store.replace_actions(exec_id, [
            {"seq": 1, "action_type": "click", "outcome": "ok"}])
        store.replace_verification(exec_id, [
            {"check_id": "S1", "satisfied": True, "detail": "ok"}])
        timeline = chronicle_module.build_timeline(store, exec_id)
        graph = chronicle_module.build_graph(store, exec_id)
        assert timeline["total"] == 2
        assert graph["counts"] == {"events": 2, "actions": 1,
                                   "checks": 1}
        event_nodes = [n for n in graph["nodes"]
                       if n["kind"] == "event"]
        assert len(event_nodes) == 2
        assert {n["id"] for n in event_nodes} == {
            f"event:{r['id']}" for r in timeline["rows"]}
        parents = [e for e in graph["edges"] if e["rel"] == "parent"]
        assert len(parents) == 1
        assert graph["failure"] is None
    finally:
        store.close()


def test_graph_unknown_run_raises(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        with pytest.raises(KeyError):
            chronicle_module.build_graph(store, "missing")
    finally:
        store.close()


# -- failure walk: decisive evidence first, never fabricated -----------


def test_locate_failure_prefers_first_failed_check():
    record = {"verdict": "verified-failure", "status": "done"}
    checks = [{"check_id": "S1", "satisfied": True},
              {"check_id": "S2", "satisfied": False,
               "detail": "cart wrong"}]
    found = chronicle_module.locate_failure(record, checks, [])
    assert found["stage"] == "verification"
    assert found["check_id"] == "S2"


def test_locate_failure_falls_back_to_action_then_run_error():
    record = {"verdict": "pending", "status": "failed",
              "error_type": "TimeoutError"}
    actions = [{"seq": 1, "action_type": "click", "outcome": "ok"},
               {"seq": 2, "action_type": "fill", "outcome": "error",
                "error_type": "TimeoutError"}]
    found = chronicle_module.locate_failure(record, [], actions)
    assert found["stage"] == "execution"
    assert found["action_seq"] == 2
    bare = chronicle_module.locate_failure(record, [], [])
    assert bare["stage"] == "execution"
    assert bare["error_type"] == "TimeoutError"


def test_locate_failure_undecided_points_at_evidence():
    record = {"verdict": "insufficient-evidence", "status": "done"}
    checks = [{"check_id": "S1", "satisfied": None},
              {"check_id": "S2", "satisfied": True}]
    found = chronicle_module.locate_failure(record, checks, [])
    assert found["stage"] == "evidence"
    assert found["undecided"] == ["S1"]


def test_locate_failure_success_is_none():
    record = {"verdict": "verified-success", "status": "done"}
    assert chronicle_module.locate_failure(
        record, [{"check_id": "S1", "satisfied": True}], []) is None


# -- compare: before/after per check ------------------------------------


def test_compare_runs_marks_changed_checks(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        base = _seed(store, "base", verdict="verified-success")
        cur = _seed(store, "cur", verdict="verified-failure")
        store.replace_verification(base, [
            {"check_id": "S1", "satisfied": True},
            {"check_id": "S2", "satisfied": True}])
        store.replace_verification(cur, [
            {"check_id": "S1", "satisfied": True},
            {"check_id": "S2", "satisfied": False}])
        cmp = chronicle_module.compare_runs(store, "cur", "base")
        assert cmp["base"]["id"] == "base"
        assert cmp["current"]["id"] == "cur"
        assert cmp["verdict_changed"] is True
        assert cmp["checks"]["S1"]["changed"] is False
        assert cmp["checks"]["S2"] == {"base": True, "current": False,
                                       "changed": True}
    finally:
        store.close()


def test_compare_runs_unknown_side_raises(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        _seed(store, "only")
        with pytest.raises(KeyError):
            chronicle_module.compare_runs(store, "only", "missing")
        with pytest.raises(KeyError):
            chronicle_module.compare_runs(store, "missing", "only")
    finally:
        store.close()


# -- export: materialize and replay offline ------------------------------


def test_export_roundtrip_replays_offline(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        stages, expected = POSITIVE["pypi"]
        bundle = bundles_module.build_bundle(
            tmp_path / "r.bundle", run_id="r", contract="pypi",
            origin="local",
            snapshot={"run_id": "r", "captured_at": NOW},
            stages=[dict(s) for s in stages],
            expected=dict(expected))
        receipt_path = tmp_path / "r.receipt.json"
        receipt_path.write_text(json.dumps({"run_id": "r"}),
                                encoding="utf-8")
        exec_id = _seed(store, "r", verdict="verified-success")
        live = contracts_module.judge_contract(
            "pypi", {"run_id": "r", "captured_at": NOW},
            [dict(s) for s in stages], dict(expected), run_id="r")
        store.replace_verification(exec_id, [
            {"check_id": c.check_id, "satisfied": c.satisfied,
             "detail": c.detail} for c in live.checks])
        store.update_execution(exec_id, {"bundle_path": bundle,
                                         "receipt_path": str(receipt_path)})
        export = chronicle_module.export_run(store, "r")
        assert export["format"] == "chimera-export/1"
        assert export["receipt"] == {"run_id": "r"}
        assert export["bundle"]["manifest"]["contract"] == "pypi"
        # Materialize the inline bundle and replay with zero live deps.
        revived = tmp_path / "revived.bundle"
        revived.mkdir()
        (revived / "manifest.json").write_text(
            json.dumps(export["bundle"]["manifest"]), encoding="utf-8")
        for rel, content in export["bundle"]["files"].items():
            # Bundle digests cover canonical bytes: materialize
            # exactly what the builder wrote.
            (revived / rel).write_bytes(
                bundles_module._canonical(content))
        off = bundles_module.verify_bundle(revived, run_id="r")
        assert off.status == "verified"
        row = {c["check_id"]: c["satisfied"]
               for c in store.get_execution("r")["checks"]}
        assert {c.check_id: c.satisfied for c in off.checks} == {
            k: bool(v) for k, v in row.items()}
    finally:
        store.close()


def test_export_without_bundle_stays_explicit(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        _seed(store, "bare")
        export = chronicle_module.export_run(store, "bare")
        assert export["bundle"] is None
        assert export["receipt"] is None
    finally:
        store.close()


# -- retention: old terminal runs only ----------------------------------


def _old_done(store, root, exec_id, days_old):
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S+00:00",
                          time.gmtime(time.time()
                                      - days_old * 86400))
    trace = root / f"{exec_id}.json"
    trace.write_text("{}", encoding="utf-8")
    store.create_execution({
        "id": exec_id, "workflow_id": "w", "driver": "chimera",
        "scenario_id": "normal", "status": "done",
        "verdict": "verified-success", "created_at": stamp,
        "completed_at": stamp, "trace_path": str(trace)})


def test_retention_dry_run_lists_only_old_terminal(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        _old_done(store, tmp_path, "old", 100)
        _old_done(store, tmp_path, "recent", 5)
        store.create_execution({
            "id": "live", "workflow_id": "w", "driver": "chimera",
            "scenario_id": "normal", "status": "running"})
        report = retention_module.sweep(store, tmp_path, 90)
        assert report["applied"] is False
        assert report["runs"] == ["old"]
        assert store.get_execution("old") is not None
    finally:
        store.close()


def test_retention_apply_removes_rows_and_files(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        _old_done(store, tmp_path, "old", 100)
        report = retention_module.sweep(store, tmp_path, 90,
                                        apply=True)
        assert report["applied"] is True
        assert report["rows_deleted"] == 1
        assert report["files_deleted"] == 1
        assert store.get_execution("old") is None
        assert not (tmp_path / "old.json").exists()
        assert retention_module.sweep(
            store, tmp_path, 90)["runs"] == []
    finally:
        store.close()


def test_retention_never_leaves_root(tmp_path):
    store = Store(tmp_path / "w.db")
    try:
        outside = tmp_path.parent / "outside.json"
        outside.write_text("{}", encoding="utf-8")
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S+00:00",
                              time.gmtime(time.time() - 200 * 86400))
        store.create_execution({
            "id": "odd", "workflow_id": "w", "driver": "chimera",
            "scenario_id": "normal", "status": "done",
            "completed_at": stamp, "trace_path": str(outside)})
        try:
            report = retention_module.sweep(store, tmp_path, 90,
                                            apply=True)
            assert report["runs"] == ["odd"]
            assert outside.exists()
            assert outside.read_text(encoding="utf-8") == "{}"
        finally:
            outside.unlink(missing_ok=True)
    finally:
        store.close()


def test_retention_cli_dry_run(tmp_path, capsys):
    store = Store(tmp_path / "w.db")
    try:
        _old_done(store, tmp_path, "old", 100)
        store.close()
        code = retention_module.main([
            "--db", str(tmp_path / "w.db"),
            "--root", str(tmp_path), "--days", "90"])
        assert code == 0
        report = json.loads(capsys.readouterr().out)
        assert report["runs"] == ["old"]
        assert report["applied"] is False
    finally:
        try:
            store.close()
        except Exception:
            pass
