"""G17: studio UI integration — real buttons, real backend.

Playwright drives the served workbench UI: creating a workflow,
adding + editing steps, saving versions, dry-running, and
executing end to end. Every assertion observes effects through
the page or the API the page used — no DOM-only theater.
"""

import threading

import pytest

from workbench.server import WorkbenchState, create_server


def _ui_available():
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            browser.close()
        return True
    except Exception:
        return False


needs_browser_ui = pytest.mark.skipif(
    not _ui_available(),
    reason="needs a launchable Chromium")


@pytest.fixture()
def served(tmp_path):
    root = tmp_path / "state"
    root.mkdir()
    state = WorkbenchState(root)
    httpd = create_server(root, 0, state)
    thread = threading.Thread(target=httpd.serve_forever,
                              daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        yield base, state
    finally:
        try:
            state.schedules.shutdown()
        except Exception:
            pass
        httpd.shutdown()
        httpd.server_close()
        state.store.close()


@needs_browser_ui
def test_ui_creates_saves_and_dry_runs(served):
    from playwright.sync_api import sync_playwright

    base, state = served
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(f"{base}/workbench/#/studio",
                      wait_until="networkidle")
            page.fill("#st-name", "UI Flow")
            page.select_option("#st-env", "demo")
            page.click("#st-new button[type=submit]")
            page.wait_for_selector("#st-detail", timeout=15000)
            assert "/#/studio/" in page.url
            # Add a navigate step and set its URL through the editor.
            page.click('[data-add="navigate"]')
            page.fill('[data-form="0"] [data-f="url"]', "demo")
            page.click('[data-edit="0"]')  # Done: reads the form
            page.click("#st-save")
            page.wait_for_selector(
                "text=creates v2", timeout=15000)
            assert state.store.list_studio_workflows()[0][
                "current_version"] == 1
            # Dry-run executes no browser: preview only.
            page.click("#st-dryrun-btn")
            page.wait_for_selector(
                "#st-dryrun .st-ok", timeout=15000)
            text = page.inner_text("#st-dryrun")
            assert "Valid" in text
        finally:
            browser.close()


@needs_browser_ui
def test_ui_executes_and_shows_step_status(served):
    from playwright.sync_api import sync_playwright

    base, state = served
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(f"{base}/workbench/#/studio",
                      wait_until="networkidle")
            page.fill("#st-name", "UI Run")
            page.click("#st-new button[type=submit]")
            page.wait_for_selector("#st-detail", timeout=15000)
            page.click('[data-add="navigate"]')
            page.fill('[data-form="0"] [data-f="url"]', "demo")
            page.click('[data-edit="0"]')
            page.click('[data-add="verify-text"]')
            page.fill('[data-form="1"] [data-f="text"]',
                      "Create Project")
            page.click('[data-edit="1"]')
            page.click("#st-save")
            page.wait_for_selector(
                "text=creates v2", timeout=15000)
            page.click("#st-execute")
            page.wait_for_selector(
                "#st-run-result a[href*='#/run/']",
                timeout=120000)
            href = page.get_attribute(
                "#st-run-result a[href*='#/run/']", "href")
            assert href and "#/run/" in href
            # The run page shows per-step check rows.
            page.goto(f"{base}/workbench/{href}",
                      wait_until="networkidle")
            page.wait_for_selector("#run-checks li",
                                   timeout=15000)
            checks = page.inner_text("#run-checks")
            assert "01-navigate" in checks
            assert "02-verify-text" in checks
        finally:
            browser.close()


@needs_browser_ui
def test_ops_view_shows_health_alerts_and_inbox(served):
    import json as _json
    import urllib.request

    from playwright.sync_api import sync_playwright

    base, state = served
    # Seed one denial so the alerts panel has something true to show.
    req = urllib.request.Request(
        f"{base}/api/workbench/approvals",
        data=_json.dumps({"action": "deploy.prod", "scope": {},
                          "params": {}}).encode("utf-8"),
        method="POST", headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception:
        pass
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(f"{base}/workbench/#/ops",
                      wait_until="networkidle")
            page.wait_for_selector("text=Worker health",
                                   timeout=15000)
            body = page.inner_text("#main")
            assert "Browser slots" in body
            assert "Approval inbox" in body
            assert "Emergency stop" in body
            assert "deploy.prod" in body
        finally:
            browser.close()


@needs_browser_ui
def test_cancel_flow_shows_real_state_until_settled(served):
    import json as _json
    import urllib.request

    from playwright.sync_api import sync_playwright

    base, state = served

    def api(method, path, payload=None):
        data = _json.dumps(payload or {}).encode("utf-8") \
            if method == "POST" else None
        req = urllib.request.Request(
            base + path, data=data, method=method,
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as res:
            return _json.loads(res.read().decode("utf-8"))

    wid = state.store.create_studio_workflow({
        "name": "Slow", "description": "", "environment": "demo",
        "env_params": {}})
    state.store.save_studio_version(wid, {"steps": [
        {"key": "go", "type": "navigate", "url": "demo"},
        {"key": "linger", "type": "wait", "condition": "visible",
         "selector": "#never-appears", "timeout_ms": 60000}]})
    created = api("POST", "/api/workbench/executions", {
        "workflow_id": f"studio:{wid}", "driver": "chimera",
        "params": {"variables": {}}})
    exec_id = created["id"]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(f"{base}/workbench/#/run/{exec_id}",
                      wait_until="networkidle")
            page.wait_for_selector("#run-cancel", timeout=30000)
            assert "Running" in page.inner_text("#main")
            page.click("#run-cancel")
            # The page must never claim Cancelled while the row is
            # still live: poll until the real terminal state shows.
            page.wait_for_selector("text=Cancelled", timeout=90000)
            record = state.store.get_execution(exec_id)
            assert record["status"] == "cancelled"
        finally:
            browser.close()


def test_ui_labels_never_misrepresent_real_data():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "workbench" / "web" / "js"
    offenders = []
    for path in list(root.glob("*.js")) + list(
            (root / "views").glob("*.js")):
        text = path.read_text(encoding="utf-8")
        # Strip comments: only user-visible strings count.
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = re.sub(r"(^|\s)//.*", r"\1", text)
        for lineno, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            if "nothing is simulated" in low:
                continue  # honest disclaimer, not a mislabel
            for word in ("simulated", "fake data", "mock data",
                         "placeholder data", "sample data"):
                if word in low:
                    offenders.append(
                        f"{path.name}:{lineno}: {word}")
    assert offenders == []


@needs_browser_ui
def test_journey_start_inspect_verdict_export_receipt(served):
    import json as _json

    from playwright.sync_api import sync_playwright

    base, state = served
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(f"{base}/workbench/#/studio",
                      wait_until="networkidle")
            page.fill("#st-name", "Journey Export")
            page.click("#st-new button[type=submit]")
            page.wait_for_selector("#st-detail", timeout=15000)
            page.click('[data-add="navigate"]')
            page.fill('[data-form="0"] [data-f="url"]', "demo")
            page.click('[data-edit="0"]')
            page.click('[data-add="verify-text"]')
            page.fill('[data-form="1"] [data-f="text"]',
                      "Create Project")
            page.click('[data-edit="1"]')
            page.click("#st-save")
            page.wait_for_selector(
                "text=creates v2", timeout=15000)
            page.click("#st-execute")
            page.wait_for_selector(
                "#st-run-result a[href*='#/run/']",
                timeout=120000)
            href = page.get_attribute(
                "#st-run-result a[href*='#/run/']", "href")
            exec_id = href.split("#/run/")[1]
            # Inspect: the run page judges and shows the verdict.
            page.goto(f"{base}/workbench/{href}",
                      wait_until="networkidle")
            page.wait_for_selector("#run-checks li",
                                   timeout=15000)
            assert "Verified success" in page.inner_text("#main")
            # Export: the receipt downloads as real bytes carrying
            # this run's identity and verdict.
            page.wait_for_selector("#run-receipt-dl", timeout=15000)
            with page.expect_download(timeout=15000) as dl:
                page.click("#run-receipt-dl")
            raw = dl.value.path().read_bytes()
            receipt = _json.loads(raw.decode("utf-8"))
            blob = _json.dumps(receipt)
            assert exec_id[:8] in blob
            assert "verified-success" in blob
            record = state.store.get_execution(exec_id)
            assert record["verdict"] == "verified-success"
        finally:
            browser.close()


@needs_browser_ui
def test_denied_delete_of_live_run_shows_error(served):
    import json as _json
    import time as _time
    import urllib.request

    from playwright.sync_api import sync_playwright

    base, state = served

    def api(method, path, payload=None):
        data = _json.dumps(payload or {}).encode("utf-8") \
            if method == "POST" else None
        req = urllib.request.Request(
            base + path, data=data, method=method,
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as res:
            return _json.loads(res.read().decode("utf-8"))

    wid = state.store.create_studio_workflow({
        "name": "Slow Delete", "description": "",
        "environment": "demo", "env_params": {}})
    state.store.save_studio_version(wid, {"steps": [
        {"key": "go", "type": "navigate", "url": "demo"},
        {"key": "linger", "type": "wait", "condition": "visible",
         "selector": "#never-appears", "timeout_ms": 60000}]})
    created = api("POST", "/api/workbench/executions", {
        "workflow_id": f"studio:{wid}", "driver": "chimera",
        "params": {"variables": {}}})
    exec_id = created["id"]
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.on("dialog", lambda d: d.accept())
                page.goto(f"{base}/workbench/#/history",
                          wait_until="networkidle")
                page.wait_for_selector(
                    f'[data-del="{exec_id}"]', timeout=30000)
                page.click(f'[data-del="{exec_id}"]')
                page.wait_for_selector(
                    "#h-del-msg:has-text('Delete refused')",
                    timeout=15000)
                # The denial sticks: the row survives.
                assert state.store.get_execution(exec_id) is not None
            finally:
                browser.close()
    finally:
        state.executor.cancel(exec_id)
        deadline = _time.time() + 60.0
        while _time.time() < deadline:
            record = state.store.get_execution(exec_id)
            if record["status"] not in ("queued", "running",
                                        "paused"):
                break
            _time.sleep(0.5)


@needs_browser_ui
def test_unavailable_outcome_shown_honestly(served):
    from playwright.sync_api import sync_playwright

    base, state = served
    exec_id = state.store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "status": "error",
        "verdict": "insufficient-evidence", "error": "boom",
        "error_type": "MysteryError"})
    state.store.replace_verification(exec_id, [
        {"check_id": "P1", "satisfied": None,
         "detail": "no evidence recorded"}])
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(f"{base}/workbench/#/run/{exec_id}",
                      wait_until="networkidle")
            page.wait_for_selector("#run-checks li",
                                   timeout=15000)
            body = page.inner_text("#main")
            assert "Insufficient evidence" in body
            assert "Verified success" not in body
            assert "Verified failure" not in body
            assert "?" in page.inner_text("#run-checks")
        finally:
            browser.close()


@needs_browser_ui
def test_lab_view_lists_and_traces_claims(served):
    from playwright.sync_api import sync_playwright

    base, state = served
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(f"{base}/workbench/#/lab",
                      wait_until="networkidle")
            page.wait_for_selector("#lab-claims table",
                                   timeout=30000)
            body = page.inner_text("#lab-claims")
            assert "precision 12/12" in body
            # Trace one claim to its raw evidence through the page.
            page.click('[data-claim="arena-h1-precision"]')
            page.wait_for_selector(
                "#lab-claim-detail h3", timeout=30000)
            detail = page.inner_text("#lab-claim-detail")
            assert "run.json" in detail
            assert "No findings" in detail
            # Re-running checks keeps a clean claim's status.
            page.click("#lab-verify")
            page.wait_for_selector(
                "#lab-verify-msg:has-text('Clean')",
                timeout=120000)
            assert state.ledger.get(
                "arena-h1-precision").status == "SUPPORTED"
        finally:
            browser.close()


@needs_browser_ui
def test_recovery_panel_binds_and_runs_manual_plan(served):
    import json as _json

    from playwright.sync_api import sync_playwright

    base, state = served
    exec_id = state.store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "status": "failed",
        "verdict": "unresolved", "error": "boom",
        "error_type": "TimeoutError",
        "submit_params_json": _json.dumps(
            {"project_name": "Acme", "scenario": "normal"})})
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(f"{base}/workbench/#/run/{exec_id}",
                      wait_until="networkidle")
            page.wait_for_selector("#run-recovery", timeout=30000)
            panel = page.inner_text("#run-recovery")
            assert "transient" in panel
            assert "Retries:" in panel
            # No token yet: running is impossible, not merely
            # refused after the fact.
            assert page.is_disabled("#rec-run")
            page.select_option("#rec-strategy", "manual")
            page.fill("#rec-reason", "ui operator will inspect")
            page.click("#rec-bind")
            page.wait_for_selector(
                "[data-rec-state] .pill.ok", timeout=15000)
            page.click("#rec-run")
            page.wait_for_selector("#rec-out:has-text('done')",
                                   timeout=30000)
            assert "ui operator will inspect" in \
                page.inner_text("#run-recovery")
            attempts = state.store.list_recovery_attempts(exec_id)
            assert len(attempts) == 1
            assert attempts[0]["strategy"] == "manual"
            assert attempts[0]["status"] == "done"
            assert attempts[0]["new_exec_id"] is None
            # Manual recovery records intent and runs nothing: the
            # failed run keeps its verdict, and no new run exists.
            assert state.store.get_execution(exec_id)[
                "verdict"] == "unresolved"
        finally:
            browser.close()


@needs_browser_ui
def test_recovery_compensate_runs_reviewed_reversal(served):
    import json as _json

    from playwright.sync_api import sync_playwright

    base, state = served
    exec_id = state.store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "status": "failed",
        "verdict": "unresolved", "error": "boom",
        "error_type": "TimeoutError",
        "submit_params_json": _json.dumps(
            {"project_name": "Acme", "scenario": "normal"})})
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(f"{base}/workbench/#/run/{exec_id}",
                      wait_until="networkidle")
            page.wait_for_selector("#run-recovery", timeout=30000)
            page.select_option("#rec-strategy", "compensate")
            page.fill("#rec-reason", "ui undo the created project")
            page.click("#rec-bind")
            page.wait_for_selector(
                "[data-rec-state] .pill.ok", timeout=15000)
            page.click("#rec-run")
            # Compensation drives a real browser: reset the demo and
            # verify the list is empty as its own judged run.
            page.wait_for_selector("#rec-out:has-text('done')",
                                   timeout=180000)
            assert "compensated via run" in \
                page.inner_text("#run-recovery")
            attempts = state.store.list_recovery_attempts(exec_id)
            assert len(attempts) == 1
            assert attempts[0]["strategy"] == "compensate"
            new_id = attempts[0]["new_exec_id"]
            assert new_id is not None
            record = state.store.get_execution(new_id)
            assert record["verdict"] == "verified-success"
            assert state.store.get_execution(exec_id)[
                "verdict"] == "unresolved"
        finally:
            browser.close()
