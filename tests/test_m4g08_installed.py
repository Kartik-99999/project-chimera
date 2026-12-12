"""M4-G08: installed product integration battery.

B8 OpenAPI parity (spec shapes match handler behavior),
a CLI sweep (every shipped subcommand wired + functional
studio/lab/replay/recover/inspect against a live server),
the documented SDK snippet executed live, the no-Chimera-code
external-agent example executed live, backup/restore
round-trip, and a Command Center smoke pass (all six routes
load with zero page errors and zero failed API calls).
"""

# ruff: noqa: F811 — imported fixtures (`server`, `served`) read
# as redefinitions at each test's argument list.

import json
import subprocess
import sys
from pathlib import Path

from benchmarks import bundles as bundles_module
from tests.test_workbench_server import server  # noqa: F401
from tests.test_ui_browser import needs_browser_ui, served  # noqa: F401

REPO_ROOT = str(Path(__file__).resolve().parent.parent)

SUBCOMMANDS = ["doctor", "serve", "run", "verify", "replay",
               "receipt", "codecheck", "studio", "policy",
               "inspect", "benchmark", "recover", "lab",
               "openapi"]


def _chimera(*args, timeout=120):
    return subprocess.run(
        [sys.executable, "-m", "chimera.cli", *args],
        capture_output=True, text=True, timeout=timeout,
        cwd=REPO_ROOT)


# -- B8: spec-vs-handler parity ---------------------------------------


def test_b8_spec_pins_the_fixed_shapes():
    from workbench import openapi as openapi_module

    spec = openapi_module.spec()
    schemas = spec["components"]["schemas"]
    items = schemas["StudioErrors"]["properties"]["errors"][
        "items"]
    assert set(items["properties"]) == {
        "step", "code", "message"}
    approve = spec["paths"]["/approvals/{id}/approve"]["post"]
    assert "403" not in approve["responses"]
    max_uses = approve["requestBody"]["content"][
        "application/json"]["schema"]["properties"]["max_uses"]
    assert max_uses.get("minimum") == 1
    create = schemas["ScheduleCreate"]
    assert set(create["required"]) == {
        "workflow_id", "confirm", "expires_in_s"}
    props = create["properties"]
    assert (props["max_runs"]["minimum"],
            props["max_runs"]["maximum"]) == (1, 100)
    assert props["driver"]["enum"] == ["chimera", "baseline-a"]
    assert props["interval_s"].get("minimum") == 5.0
    assert props["first_run_in_s"].get("minimum") == 0
    assert props["expires_in_s"]["maximum"] == 7 * 86400
    assert set(schemas["DeleteResult"]["properties"]) == {
        "deleted", "files_deleted"}


def test_b8_validate_errors_are_objects(server):
    call, _ = server
    status, body = call("POST", "/api/workbench/studio/validate",
                        {"environment": "demo", "variables": [],
                         "steps": [{"key": "x"}]})
    assert status == 200
    assert isinstance(body["errors"], list) and body["errors"]
    for item in body["errors"]:
        assert set(item) == {"step", "code", "message"}, item


def test_b8_approve_bounds_and_absence(server):
    call, _ = server
    status, body = call("POST", "/api/workbench/approvals",
                        {"action": "run.profile", "scope": {},
                         "params": {}})
    assert status == 201, body
    rid = body["id"]
    status, _ = call(
        "POST", f"/api/workbench/approvals/{rid}/approve",
        {"max_uses": 0})
    assert status == 400
    status, _ = call(
        "POST", "/api/workbench/approvals/missing/approve", {})
    assert status == 404
    status, body = call(
        "POST", f"/api/workbench/approvals/{rid}/approve",
        {"max_uses": 1})
    assert status == 200
    assert body["token"]


def test_b8_schedule_bounds_match_spec(server):
    call, store = server
    wid = store.create_studio_workflow({
        "name": "f", "description": "", "environment": "demo",
        "env_params": {}})
    store.save_studio_version(wid, {
        "variables": [],
        "steps": [{"key": "go", "type": "navigate",
                   "url": "demo"}]})
    base = {"workflow_id": wid, "confirm": True,
            "expires_in_s": 120}
    for bad in ({"max_runs": 101}, {"max_runs": 0},
                {"driver": "bogus"}):
        status, body = call(
            "POST", "/api/workbench/studio/schedules",
            {**base, **bad})
        assert status == 400, (bad, body)
    status, body = call(
        "POST", "/api/workbench/studio/schedules",
        {**base, "max_runs": 2})
    assert status == 201, body


def test_b8_delete_reports_files_deleted(server):
    call, store = server
    wid = store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "status": "succeeded",
        "verdict": "verified-success"})
    status, body = call(
        "DELETE", f"/api/workbench/executions/{wid}")
    assert status == 200
    assert body["deleted"] == wid
    assert isinstance(body["files_deleted"], int)


# -- CLI sweep: every subcommand wired ---------------------------------


def test_cli_every_subcommand_helps():
    import chimera.cli as cli_module

    parser = cli_module.build_parser()
    actions = parser._subparsers._group_actions[0]
    shipped = sorted(actions.choices)
    assert shipped == sorted(SUBCOMMANDS), shipped
    for name in shipped:
        done = _chimera(name, "--help", timeout=60)
        assert done.returncode == 0, (name, done.stderr)


def test_cli_studio_templates_and_schedules(server):
    call, _ = server
    for action in ("templates", "schedules"):
        done = _chimera("studio", action, "--server", call.base)
        assert done.returncode == 0, done.stderr
        json.loads(done.stdout)
    done = _chimera("studio", "template", "--server", call.base,
                    "--id", "missing")
    assert done.returncode != 0


def test_cli_lab_claims(server):
    call, _ = server
    done = _chimera("lab", "claims", "--server", call.base)
    assert done.returncode == 0, done.stderr
    json.loads(done.stdout)


def test_cli_replay_offline_bundle(tmp_path):
    bundle = bundles_module.build_bundle(
        tmp_path / "r1.bundle", run_id="r1", contract="pypi",
        origin="test", snapshot={"project": "r1"},
        stages=[], expected={"package": "requests"})
    done = _chimera("replay", bundle, "--run-id", "r1")
    assert done.returncode in (0, 1), done.stderr
    summary = json.loads(done.stdout)
    assert summary["status"] in ("verified", "unavailable")


def test_cli_recover_manual_needs_approval_then_runs(server):
    call, store = server
    wid = store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "status": "failed",
        "verdict": "unresolved", "error": "boom",
        "error_type": "TimeoutError"})
    done = _chimera("recover", wid, "--strategy", "manual",
                    "--reason", "noted", "--server", call.base)
    assert done.returncode != 0  # require-approval, no token
    status, bound = call(
        "POST", f"/api/workbench/executions/{wid}/recovery-binding",
        {"plan": {"strategy": "manual", "reason": "noted"}})
    assert status == 200, bound
    status, body = call("POST", "/api/workbench/approvals",
                        {"action": bound["action"],
                         "scope": bound["scope"],
                         "params": bound["params"]})
    assert status == 201, body
    status, body = call(
        "POST", f"/api/workbench/approvals/{body['id']}/approve",
        {"max_uses": 1})
    assert status == 200, body
    done = _chimera("recover", wid, "--strategy", "manual",
                    "--reason", "noted", "--server", call.base,
                    "--approval", body["token"])
    assert done.returncode == 0, done.stderr + done.stdout
    assert json.loads(done.stdout)["status"] == "done"


def test_cli_inspect_finished_run(server):
    call, store = server
    wid = store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "status": "succeeded",
        "verdict": "verified-success"})
    done = _chimera("inspect", wid, "--server", call.base,
                    "--format", "json")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["execution"]["verdict"] == \
        "verified-success"


# -- Documented SDK snippet + external example, executed live ---------


def test_sdk_snippet_from_docs_runs_live(server):
    from chimera.sdk import Client, SubmitRequest

    call, _ = server
    client = Client(call.base)
    exec_id = client.submit(SubmitRequest(
        workflow_id="create-project", driver="chimera",
        params={"project_name": "Acme", "scenario": "normal"}))
    record = client.wait(exec_id, timeout=300)
    assert record.verdict == "verified-success"
    assert [(c.check_id, c.satisfied) for c in record.checks]
    assert [e.summary for e in client.events(exec_id)]


def test_external_example_no_chimera_imports(server):
    call, _ = server
    script = Path(REPO_ROOT) / "examples" / \
        "external_agent_claim.py"
    assert script.exists()
    text = script.read_text(encoding="utf-8")
    assert "import chimera" not in text
    assert "from chimera" not in text
    done = subprocess.run(
        [sys.executable, str(script), "--server", call.base],
        capture_output=True, text=True, timeout=300,
        cwd=REPO_ROOT)
    assert done.returncode == 0, done.stderr + done.stdout
    assert "verified-success" in done.stdout


# -- Backup / restore --------------------------------------------------


def test_backup_snapshot_reopens_with_rows(tmp_path):
    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    try:
        wid = store.create_execution({
            "workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "status": "succeeded",
            "verdict": "verified-success"})
        snap = store.backup_to(tmp_path / "snap" / "w.db")
        assert snap.exists()
    finally:
        store.close()
    reopened = Store(snap)
    try:
        assert reopened.get_execution(wid)["verdict"] == \
            "verified-success"
    finally:
        reopened.close()


def test_legacy_database_migrates_on_open(tmp_path):
    import sqlite3

    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    try:
        wid = store.create_execution({
            "workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "status": "succeeded",
            "verdict": "verified-success"})
    finally:
        store.close()
    # Rewind the schema: drop migrated columns to simulate a
    # database written by an older release.
    raw = sqlite3.connect(tmp_path / "w.db")
    try:
        for column in ("origin", "seal_path", "bundle_path",
                       "receipt_path", "submit_params_json"):
            raw.execute(
                f"ALTER TABLE executions DROP COLUMN {column}")
        raw.commit()
    finally:
        raw.close()
    migrated = Store(tmp_path / "w.db")
    try:
        row = migrated.get_execution(wid)
        assert row["verdict"] == "verified-success"
        assert row["origin"] == "local"
        assert row["seal_path"] is None
        assert row["submit_params_json"] is None
    finally:
        migrated.close()


# -- Command Center smoke: every route loads clean ---------------------


@needs_browser_ui
def test_ui_all_routes_load_without_errors(served):
    from playwright.sync_api import sync_playwright

    markers = {"workspace": "Workspace", "history": "History",
               "analytics": "Analytics", "lab": "Campaign Lab",
               "studio": "Workflow Studio",
               "ops": "Worker health"}
    base, _ = served
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            failures = []

            def _watch(response):
                if "/api/" in response.url \
                        and response.status >= 400:
                    failures.append(
                        f"api {response.status}: "
                        f"{response.url}")

            page.on("pageerror",
                    lambda exc: failures.append(f"js: {exc}"))
            page.on("response", _watch)
            for route, marker in markers.items():
                page.goto(f"{base}/workbench/#/{route}",
                          wait_until="networkidle")
                # Route-specific marker: proves THIS route
                # rendered, not a stale shell from the last one.
                page.wait_for_selector(
                    f"#main :text('{marker}')", timeout=15000)
            assert failures == []
        finally:
            browser.close()
