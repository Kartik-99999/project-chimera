"""Tests for the workbench HTTP API (live server, fake browsers)."""

import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from tests.test_workbench_executor import (
    _fake_baseline_factory,
    _fake_chimera_factory,
)
from workbench.executor import Executor
from workbench.server import WorkbenchState, create_server
from workbench.store import Store


def _client(base):
    def call(method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            base + path, data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as res:
                raw = res.read()
                ctype = res.headers.get("Content-Type", "")
                if ctype.startswith("application/json"):
                    return res.status, json.loads(raw.decode())
                return res.status, raw
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw.decode())
            except ValueError:
                return exc.code, raw
    return call


@pytest.fixture()
def server(tmp_path, monkeypatch):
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
        trace_path = trace_dir / "agent.json"
        trace_path.write_text(json.dumps({"run_id": "r",
                                          "events": []}),
                              encoding="utf-8")
        context.close()
        browser.close()
        return {"success": True, "status": "succeeded",
                "project_name": name, "error": None,
                "trace_path": str(trace_path), "run_id": "r",
                "observation": observation}

    monkeypatch.setattr("workbench.executor.create_project",
                        fake_create_project)
    state = WorkbenchState(
        tmp_path, store=store,
        executor=Executor(store, tmp_path / "wb",
                          chimera_factory=_fake_chimera_factory,
                          baseline_factory=_fake_baseline_factory))
    httpd = create_server(tmp_path, 0, state, static_dir=tmp_path)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    client = _client(base)
    client.base = base  # for raw-socket security tests below
    client.root = tmp_path  # ditto (static files are served from root)
    try:
        yield client, store
    finally:
        httpd.shutdown()
        httpd.server_close()
        store.close()


def _wait(call, exec_id, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, body = call("GET", f"/api/workbench/executions/{exec_id}")
        assert status == 200
        if body["execution"]["status"] not in ("queued", "running"):
            return body["execution"]
        time.sleep(0.05)
    raise AssertionError("execution never finished")


def test_health_and_workflows(server):
    call, _ = server
    status, body = call("GET", "/api/workbench/health")
    assert (status, body["ok"]) == (200, True)
    status, body = call("GET", "/api/workbench/workflows")
    assert status == 200
    runnable = [w for w in body["workflows"] if not w["future"]]
    assert [w["workflow_id"] for w in runnable] == [
        "create-project", "fill-contact-form", "saucedemo-order",
        "saucedemo-stress", "flipkart-add-to-cart",
        "wikipedia-article-lookup", "wiktionary-word-lookup",
        "pypi-package-lookup", "bbc-headlines", "github-profile",
        "crates-lookup", "bbc-weather", "github-search",
        "steam-price-check", "arxiv-search", "stackoverflow-search",
        "amazon-price-check"]
    assert body["workflows"][0]["parameters"][0]["name"] == "project_name"


def test_start_poll_cancel_and_validation(server):
    call, _ = server
    status, body = call("POST", "/api/workbench/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": "Acme", "scenario": "normal"}})
    assert status == 201
    record = _wait(call, body["id"])
    assert record["verdict"] == "verified-success"
    assert len(record["actions"]) >= 3
    assert record["checks"][0]["check_id"] == "P1"
    assert record["seal"]["status"] == "sealed"
    assert record["seal"]["files"]["snapshot"] == {"ok": True}
    status, body = call(
        "POST", f"/api/workbench/executions/{body['id'] if False else record['id']}/cancel")
    assert body == {"cancelled": False,  # already finished
                    "status": "succeeded"}
    # User-profile runs need explicit per-request confirmation:
    # only boolean true counts (truthy 1/"true" fail closed).
    for flag in (None, False, 0, 1, "true", "True", []):
        payload = {"workflow_id": "stackoverflow-search",
                   "driver": "chimera", "params": {"query": "q"},
                   "profile": "me"}
        if flag is not None:
            payload["confirm_profile"] = flag
        status, body = call("POST", "/api/workbench/executions",
                            payload)
        assert status == 400, flag
        assert "confirm_profile=true" in body["error"], flag
    for bad in ({"workflow_id": "nope", "driver": "chimera", "params": {}},
                {"workflow_id": "create-project", "driver": "hal",
                 "params": {"project_name": "x"}},
                {"workflow_id": "create-project", "driver": "chimera",
                 "params": {"project_name": "x", "scenario": "normal",
                           "action_timeout_ms": 50}},
                # Wrong JSON types must 400, never drop the request.
                {"workflow_id": None, "driver": "chimera",
                 "params": {}},
                {"workflow_id": 123, "driver": "chimera",
                 "params": {}},
                {"workflow_id": "create-project", "driver": "chimera",
                 "params": ["not", "an", "object"]},
                {"workflow_id": "create-project", "driver": "chimera",
                 "params": {"project_name": "x"}, "profile": 123,
                 "confirm_profile": True}):
        status, body = call("POST", "/api/workbench/executions", bad)
        assert status == 400
        assert "error" in body
    # An oversized body gets its 400 (drained, not reset) —
    # both under and over the 8 MB drain cap.
    for size in (2_000_000, 9_000_000):
        big = {"workflow_id": "create-project", "driver": "chimera",
               "params": {"project_name": "x" * size}}
        status, body = call("POST", "/api/workbench/executions", big)
        assert status == 400, size
        assert "too large" in body["error"], size
    status, _ = call("GET", "/api/workbench/executions/missing")
    assert status == 404
    status, _ = call("POST", "/api/workbench/executions/missing/cancel")
    assert status == 404


def test_list_analytics_facets_export(server):
    call, store = server
    store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "project_name": "Acme",
        "status": "succeeded", "verdict": "verified-success",
        "duration_ms": 900})
    status, body = call(
        "GET", "/api/workbench/executions?driver=chimera&sort=-created_at")
    assert status == 200 and body["total"] == 1
    status, body = call("GET", "/api/workbench/executions?sort=-nope")
    assert status == 400
    status, body = call("GET", "/api/workbench/analytics/overview")
    assert status == 200
    assert body["total"] == 1
    assert body["verified_success_rate"] == 1.0
    assert body["durations"]["p50"] == 900
    status, body = call("GET", "/api/workbench/analytics/bogus")
    assert status == 404
    status, body = call("GET", "/api/workbench/facets")
    assert status == 200 and body["facets"]["driver"] == ["chimera"]
    status, raw = call("GET", "/api/workbench/export.csv")
    assert status == 200
    text = raw.decode()
    assert text.splitlines()[0].startswith("id,")
    assert "verified-success" in text


def test_export_csv_neutralizes_formulas(server):
    # M4-G01/B6: cells starting with = + - @ (even after spaces)
    # must be single-quote prefixed so spreadsheets render text.
    call, store = server
    store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "project_name": "=1+1",
        "status": "succeeded"})
    store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "project_name": "  +2+2",
        "status": "succeeded"})
    store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "project_name": "plain",
        "status": "succeeded"})
    status, raw = call("GET", "/api/workbench/export.csv")
    assert status == 200
    text = raw.decode()
    assert "'=1+1" in text
    assert "'  +2+2" in text
    assert ",plain" in text
    for line in text.splitlines()[1:]:
        for cell in line.split(","):
            assert cell.lstrip(" \t")[:1] not in ("=", "+", "-", "@")


def test_artifact_refuses_oversized_reads(server):
    # M4-G03/B5: a 40 MB logical file fails 413 instead of loading
    # whole into a handler slot (sparse: ~0 bytes on disk).
    call, store = server
    big = store.path.parent / "big.json"
    with open(big, "wb") as fh:
        fh.seek(40 * 1024 * 1024)
        fh.write(b"x")
    wid = store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "status": "succeeded"})
    store.update_execution(wid, {"trace_path": str(big)})
    status, body = call(
        "GET", f"/api/workbench/executions/{wid}/artifact?kind=trace")
    assert status == 413, body
    assert "too large" in body["error"]


def test_export_csv_row_cap_and_streaming(server, monkeypatch):
    # M4-G03/B5: exports stream (no full-table buffer) and refuse
    # past the row cap; sanitizing survives the rewrite.
    import workbench.server as server_module

    call, store = server
    for name in ("=1+1", "B"):
        store.create_execution({
            "workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "project_name": name,
            "status": "succeeded"})
    status, raw = call("GET", "/api/workbench/export.csv")
    assert status == 200
    text = raw.decode()
    assert "'=1+1" in text and ",B" in text
    monkeypatch.setattr(server_module, "_EXPORT_ROW_CAP", 1)
    status, body = call("GET", "/api/workbench/export.csv")
    assert status == 413, body
    assert "too large" in body["error"]


def test_export_csv_carries_row_count_header(server):
    # M4-G03/M3: the streamed body is close-delimited, so the
    # row-count header lets clients detect truncation.
    import urllib.request

    call, store = server
    for name in ("H1", "H2", "H3"):
        store.create_execution({
            "workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "project_name": name,
            "status": "succeeded"})
    with urllib.request.urlopen(
            call.base + "/api/workbench/export.csv",
            timeout=10) as res:
        assert res.status == 200
        assert res.headers.get("X-Chimera-Row-Count") == "3"
        body = res.read().decode()
    assert body.count("\r\n") == 4  # header + 3 rows


def test_artifacts_and_delete_rules(server):
    call, store = server
    shot = store.path.parent / "s.png"
    shot.write_bytes(b"png-bytes")
    wid = store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "status": "succeeded",
        "verdict": "verified-success", "screenshot_path": str(shot)})
    status, raw = call(
        "GET", f"/api/workbench/executions/{wid}/artifact?kind=screenshot")
    assert status == 200 and raw == b"png-bytes"
    status, _ = call(
        "GET", f"/api/workbench/executions/{wid}/artifact?kind=trace")
    assert status == 404
    status, _ = call(
        "GET", f"/api/workbench/executions/{wid}/artifact?kind=nope")
    assert status == 400
    bid = store.create_execution({
        "workflow_id": "create-project", "driver": "chimera",
        "scenario_id": "S-NORM", "source": "benchmark",
        "status": "succeeded", "verdict": "verified-success"})
    status, body = call("DELETE", f"/api/workbench/executions/{bid}")
    assert status == 403
    status, body = call("DELETE", f"/api/workbench/executions/{wid}")
    assert body["deleted"] == wid
    # The row's screenshot sits outside the artifact root:
    # containment refuses it (0 deleted, file survives).
    assert body["files_deleted"] == 0
    assert shot.exists()
    status, _ = call("GET", f"/api/workbench/executions/{wid}")
    assert status == 404


def _studio_definition():
    return {
        "steps": [
            {"key": "go", "type": "navigate", "label": "Open",
             "url": "demo"},
            {"key": "end", "type": "verify-state", "label": "End",
             "assertions": [{"kind": "visible",
                             "selector": "#confirm"}]},
        ],
        "variables": [],
    }


def test_studio_crud_validate_and_clone(server):
    call, _ = server
    status, body = call("GET", "/api/workbench/studio/meta")
    assert status == 200
    assert "navigate" in body["step_types"]
    status, body = call("POST", "/api/workbench/studio/workflows",
                        {"name": "  ", "environment": "demo"})
    assert status == 400
    status, body = call("POST", "/api/workbench/studio/workflows",
                        {"name": "Demo flow", "environment": "demo"})
    assert status == 201
    wid = body["id"]
    status, body = call("GET", "/api/workbench/studio/workflows")
    assert status == 200
    assert [w["id"] for w in body["workflows"]] == [wid]
    status, body = call("POST", "/api/workbench/studio/validate",
                        {"definition": {"steps": []},
                         "environment": "demo"})
    assert status == 200
    assert body["errors"] and body["errors"][0]["code"] == "no-steps"
    status, body = call(
        "POST", f"/api/workbench/studio/workflows/{wid}",
        {"definition": {"steps": []}})
    assert status == 400
    assert body["errors"]
    status, body = call(
        "POST", f"/api/workbench/studio/workflows/{wid}",
        {"definition": _studio_definition()})
    assert status == 200 and body["version"] == 1
    status, body = call(
        "GET", f"/api/workbench/studio/workflows/{wid}?version=1")
    assert status == 200
    assert body["workflow"]["version"] == 1
    assert len(body["workflow"]["definition"]["steps"]) == 2
    status, body = call(
        "POST", f"/api/workbench/studio/workflows/{wid}/clone")
    assert status == 201 and body["id"] != wid
    status, body = call(
        "GET", f"/api/workbench/studio/workflows/{body['id']}")
    assert status == 200
    assert body["workflow"]["version"] == 1
    status, _ = call("GET", "/api/workbench/studio/workflows/nope")
    assert status == 404


def test_studio_steps_artifact_and_stepshot(server):
    call, store = server
    traces = store.path.parent / "wb" / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    trace = traces / "r1.json"
    trace.write_text(json.dumps({"run_id": "r1", "events": []}),
                     encoding="utf-8")
    (traces / "r1.steps.json").write_text(
        json.dumps({"run_id": "r1", "steps": []}), encoding="utf-8")
    shots = store.path.parent / "wb" / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    (shots / "r1_s01.png").write_bytes(b"shot-bytes")
    eid = store.create_execution({
        "workflow_id": "studio:abc", "driver": "chimera",
        "scenario_id": "studio:demo:v1", "status": "succeeded",
        "verdict": "verified-success", "trace_path": str(trace)})
    status, raw = call(
        "GET", f"/api/workbench/executions/{eid}/artifact?kind=steps")
    assert status == 200 and raw["run_id"] == "r1"
    status, raw = call(
        "GET", f"/api/workbench/executions/{eid}/artifact"
               "?kind=stepshot&ref=r1_s01.png")
    assert status == 200 and raw == b"shot-bytes"
    status, _ = call(
        "GET", f"/api/workbench/executions/{eid}/artifact"
               "?kind=stepshot&ref=../w.db")
    assert status == 400
    status, _ = call(
        "GET", f"/api/workbench/executions/{eid}/artifact"
               "?kind=stepshot&ref=missing.png")
    assert status == 404
    status, body = call("GET", f"/api/workbench/executions/{eid}")
    assert status == 200
    assert body["execution"]["steps_available"] is True


def test_profile_rejected_for_clean_only_workflow(server, tmp_path,
                                                 monkeypatch):
    call, _ = server
    monkeypatch.setenv("CHIMERA_PROFILES_DIR", str(tmp_path / "profiles"))

    def _submit(payload):
        return call("POST", "/api/workbench/executions", payload)

    def _approve(action, scope, params):
        status, req = call("POST", "/api/workbench/approvals",
                           {"action": action, "scope": scope,
                            "params": params})
        assert status == 201
        status, grant = call(
            "POST", f"/api/workbench/approvals/{req['id']}/approve",
            {})
        assert status == 200
        return grant["token"]

    params = {"project_name": "Acme", "scenario": "normal"}
    # G08: the approval gate answers first (403), so validation
    # errors cannot oracle workflow/profile existence.
    status, body = _submit({
        "workflow_id": "create-project", "driver": "chimera",
        "params": params, "profile": "me",
        "confirm_profile": True})
    assert status == 403
    assert "approval" in body["error"]
    # Past the gate, the original validations still fire.
    token = _approve("run.profile",
                     {"task": "create-project", "profile": "me"},
                     params)
    status, body = _submit({
        "workflow_id": "create-project", "driver": "chimera",
        "params": params, "profile": "me",
        "confirm_profile": True, "approval": token})
    assert status == 400
    assert "user sessions" in body["error"]
    token = _approve("run.profile",
                     {"task": "stackoverflow-search",
                      "profile": "ghost-profile-xyz"},
                     {"query": "q"})
    status, body = _submit({
        "workflow_id": "stackoverflow-search", "driver": "chimera",
        "params": {"query": "q"}, "profile": "ghost-profile-xyz",
        "confirm_profile": True, "approval": token})
    assert status == 400
    assert "sessions login" in body["error"]


# -- HTTP boundary: Host / Origin / Content-Type ---------------------------


def _raw_request(base, payload):
    """Send raw HTTP bytes; returns (status, body_text)."""
    parsed = urllib.parse.urlparse(base)
    sock = socket.create_connection((parsed.hostname, parsed.port),
                                    timeout=10)
    try:
        sock.sendall(payload)
        sock.shutdown(socket.SHUT_WR)
        data = b""
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
    finally:
        sock.close()
    head, _, body = data.partition(b"\r\n\r\n")
    return int(head.split(b" ", 2)[1]), body.decode("utf-8", "replace")


def test_post_rejects_non_json_content_type(server):
    """text/plain cross-site POSTs must not be parsed (CSRF)."""
    call, _ = server
    status, body = _raw_request(call.base,
        b"POST /api/workbench/executions HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: text/plain\r\n"
        b"Content-Length: 2\r\n"
        b"Connection: close\r\n\r\n{}")
    assert status == 400, body
    assert "application/json" in body


def test_rejects_foreign_host(server):
    """A rebound DNS name must not reach the API (DNS rebinding)."""
    call, _ = server
    status, _body = _raw_request(call.base,
        b"GET /api/workbench/health HTTP/1.1\r\n"
        b"Host: attacker-rebind.example\r\n"
        b"Connection: close\r\n\r\n")
    assert status == 403


def test_rejects_foreign_origin_on_post(server):
    """Cross-origin POSTs are refused; same-origin POSTs pass through."""
    call, _ = server
    evil = _raw_request(call.base,
        b"POST /api/workbench/executions HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Origin: https://evil.example\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: 2\r\n"
        b"Connection: close\r\n\r\n{}")
    assert evil[0] == 403, evil[1]
    port = urllib.parse.urlparse(call.base).port
    same = _raw_request(call.base,
        b"POST /api/workbench/executions HTTP/1.1\r\n"
        + f"Host: 127.0.0.1:{port}\r\n".encode()
        + f"Origin: http://127.0.0.1:{port}\r\n".encode()
        + b"Content-Type: application/json\r\n"
        b"Content-Length: 2\r\n"
        b"Connection: close\r\n\r\n{}")
    assert same[0] == 400, same[1]  # reached validation, not blocked
    assert "application/json" not in same[1]


def test_negative_content_length_rejected(server):
    """A negative Content-Length must not bypass the body cap."""
    call, _ = server
    valid = json.dumps({"definition": {"steps": [
        {"type": "navigate", "url": "demo"}]},
        "environment": "demo"}).encode()
    status, body = _raw_request(call.base,
        b"POST /api/workbench/studio/validate HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: -1\r\n"
        b"Connection: close\r\n\r\n" + valid)
    assert status == 400, body
    assert "too large" in body


def test_delete_requires_api_prefix(server):
    """DELETE outside /api/workbench/ must not delete anything."""
    call, _ = server
    status, created = call("POST", "/api/workbench/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": "PrefixCheck"}})
    assert status == 201, created
    exec_id = created["id"]
    status, _ = call("DELETE", f"/totally/bogus/executions/{exec_id}")
    assert status == 404
    status, record = call(
        "GET", f"/api/workbench/executions/{exec_id}")
    assert status == 200  # still there
    assert record["execution"]["id"] == exec_id


# -- static files: serve only the public allowlist -------------------------


def test_static_serves_root_not_cwd_and_denies_private_paths(server):
    """Static files come from --root, and only from public prefixes."""
    call, _ = server
    root = Path(call.root)
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "probe-xyz.md").write_text("ok", encoding="utf-8")
    status, body = call("GET", "/docs/probe-xyz.md")
    assert status == 200 and body == b"ok"  # from root, not CWD
    assert call("GET", "/.gitignore")[0] == 404  # dotfiles denied
    assert call("GET", "/data/workbench.db")[0] == 404
    assert call("GET", "/w.db")[0] == 404  # the live DB is not public
    assert call("GET", "/workbench/server.py")[0] == 404
    assert call("GET", "/chimera-website/index.html")[0] == 404


def _raw_get(base, path):
    """GET with a byte-exact path (no client-side normalization)."""
    import http.client

    parsed = urllib.parse.urlparse(base)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port,
                                      timeout=10)
    try:
        conn.request("GET", path, headers={"Host": "127.0.0.1"})
        res = conn.getresponse()
        return res.status, res.read()
    finally:
        conn.close()


def test_static_denies_encoded_traversal(server):
    """Percent-encoded `..` must not escape the static allowlist.

    The first five cases pin the deny layer (JSON 404); the last two
    pin defense in depth (double-encoding and overlong-UTF-8 404 on
    the unresolvable literal filename either way). Every case asserts
    no secret bytes leak.
    """
    call, _ = server
    root = Path(call.root)
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "ok.md").write_text("public", encoding="utf-8")
    (root / "TOP-SECRET.txt").write_text("SECRET-BYTES", encoding="utf-8")
    assert _raw_get(call.base, "/docs/ok.md")[0] == 200
    for evil in (
        "/docs/%2e%2e/TOP-SECRET.txt",
        "/docs/%2E%2E/TOP-SECRET.txt",
        "/docs/%2e%2e%2fTOP-SECRET.txt",
        "/docs/..%2fTOP-SECRET.txt",
        "/site/%2e%2e/%2e%2e/TOP-SECRET.txt",
    ):
        status, body = _raw_get(call.base, evil)
        assert status == 404, (evil, status, body[:60])
        assert body.startswith(b'{"error"'), (evil, body[:60])
        assert b"SECRET-BYTES" not in body
    for evil in (
        "/docs/%252e%252e/TOP-SECRET.txt",
        "/docs/..%c0%afTOP-SECRET.txt",
    ):
        status, body = _raw_get(call.base, evil)
        assert status == 404, (evil, status, body[:60])
        assert b"SECRET-BYTES" not in body


def test_static_edge_vectors(server):
    """Adversarial URL shapes: normalization, separators, case, NUL.

    Deny-layer cases pin the JSON 404 (the guard refused); the
    double-encoding case pins the outcome (404 either way, no leak).
    """
    call, _ = server
    root = Path(call.root)
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "ok.md").write_text("public", encoding="utf-8")
    (root / "docs" / "sub").mkdir(exist_ok=True)
    (root / "SECRET.txt").write_text("SECRET-BYTES", encoding="utf-8")
    # Benign normalizations still serve.
    assert _raw_get(call.base, "/docs//ok.md") == (200, b"public")
    assert _raw_get(call.base, "/docs/ok.md?x=../..")[0] == 200
    assert _raw_get(call.base, "/docs/%6fk.md") == (200, b"public")
    assert _raw_get(call.base, "/docs")[0] == 301  # dir slash redirect
    # Guard denials: JSON body proves the allowlist refused.
    for evil in (
        "/docs/./ok.md",
        "/docs/sub/../ok.md",
        "/docs/%2e/ok.md",
        "/docs/ok.md%00.txt",
        "/docs/ok.md%00",
        "/%2e%2e/SECRET.txt",
        "//docs//..//SECRET.txt",
        "/docs\\..\\SECRET.txt",
        "/DOCS/ok.md",
        "/%44OCS/ok.md",
    ):
        status, body = _raw_get(call.base, evil)
        assert status == 404, (evil, status, body[:60])
        assert body.startswith(b'{"error"'), (evil, body[:60])
        assert b"SECRET-BYTES" not in body
    # Outcome pin: double-encoding 404s on the unresolvable literal
    # filename either way; what matters is no leak.
    status, body = _raw_get(
        call.base, "/docs/%252e%252e/%252e%252e/SECRET.txt")
    assert status == 404
    assert b"SECRET-BYTES" not in body


def test_static_denies_symlink_escape(server):
    """A symlink inside a public dir must not serve files outside root."""
    call, _ = server
    root = Path(call.root)
    (root / "docs").mkdir(exist_ok=True)
    outside = root.parent / "chimera-outside-secret.txt"
    outside.write_text("OUTSIDE-BYTES", encoding="utf-8")
    try:
        (root / "docs" / "evil-link").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    status, body = _raw_get(call.base, "/docs/evil-link")
    assert status == 404, (status, body[:60])
    assert b"OUTSIDE-BYTES" not in body


def test_static_denies_symlink_laundered_db_names(server):
    """A symlink cannot launder a denied .db/dotfile name (M2/M3)."""
    call, _ = server
    root = Path(call.root)
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "real.db").write_text("DB-BYTES", encoding="utf-8")
    (root / "root.db").write_text("ROOTDB-BYTES", encoding="utf-8")
    try:
        (root / "docs" / "clean-link").symlink_to(root / "docs" / "real.db")
        (root / "favicon.ico").symlink_to(root / "root.db")
    except OSError:
        pytest.skip("symlinks unavailable")
    for path, secret in (("/docs/clean-link", b"DB-BYTES"),
                         ("/favicon.ico", b"ROOTDB-BYTES")):
        status, body = _raw_get(call.base, path)
        assert status == 404, (path, status, body[:60])
        assert secret not in body


def test_static_exact_entry_rejects_symlink_retarget(server):
    """An exact allowlist entry serves only its own file (round-2 M1)."""
    call, _ = server
    root = Path(call.root)
    (root / "workbench").mkdir(exist_ok=True)
    (root / "workbench" / "server.py").write_text(
        "SOURCE-BYTES", encoding="utf-8")
    try:
        (root / "favicon.ico").symlink_to(
            root / "workbench" / "server.py")
    except OSError:
        pytest.skip("symlinks unavailable")
    status, body = _raw_get(call.base, "/favicon.ico")
    assert status == 404, (status, body[:60])
    assert b"SOURCE-BYTES" not in body


def test_static_denies_dotdir_behind_symlink(server):
    """Intermediate dot-directories are denied at any depth (M2)."""
    call, _ = server
    root = Path(call.root)
    (root / "docs" / ".secret").mkdir(parents=True, exist_ok=True)
    (root / "docs" / ".secret" / "keys.txt").write_text(
        "DOTDIR-BYTES", encoding="utf-8")
    try:
        (root / "docs" / "link").symlink_to(root / "docs" / ".secret")
    except OSError:
        pytest.skip("symlinks unavailable")
    for path in ("/docs/link/keys.txt", "/docs/.secret/keys.txt"):
        status, body = _raw_get(call.base, path)
        assert status == 404, (path, status, body[:60])
        assert b"DOTDIR-BYTES" not in body


def test_static_denies_hardlinked_db(server):
    """A hardlink cannot launder database bytes under a clean name."""
    call, _ = server
    root = Path(call.root)
    (root / "docs").mkdir(exist_ok=True)
    target = root / "root.db"
    target.write_text("HARDBYTES", encoding="utf-8")
    try:
        import os

        os.link(target, root / "docs" / "clean-hardlink")
    except OSError:
        pytest.skip("hardlinks unavailable")
    status, body = _raw_get(call.base, "/docs/clean-hardlink")
    assert status == 404, (status, body[:60])
    assert b"HARDBYTES" not in body


def test_workbench_redirect_get_and_head(server):
    call, _ = server
    parsed = urllib.parse.urlparse(call.base)
    import http.client

    for method in ("GET", "HEAD"):
        conn = http.client.HTTPConnection(parsed.hostname, parsed.port,
                                          timeout=10)
        try:
            conn.request(method, "/workbench",
                         headers={"Host": "127.0.0.1"})
            res = conn.getresponse()
            res.read()
            assert res.status == 302, (method, res.status)
            assert res.getheader("Location") == "/workbench/web/"
        finally:
            conn.close()


def test_static_disables_directory_listings(server):
    """Directories resolve index.html but never list their contents."""
    call, _ = server
    root = Path(call.root)
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "a.md").write_text("a", encoding="utf-8")
    assert call("GET", "/docs/")[0] == 404
    (root / "docs" / "index.html").write_text("<h1>hi</h1>",
                                              encoding="utf-8")
    status, body = call("GET", "/docs/")
    assert status == 200 and b"hi" in body


def test_lying_content_length_is_time_bounded(server, monkeypatch):
    """A stalled upload cannot park a handler thread (round-2 m11)."""
    import time as time_module

    from workbench.server import Handler

    call, _ = server
    monkeypatch.setattr(Handler, "REQUEST_TIMEOUT", 0.3)
    parsed = urllib.parse.urlparse(call.base)
    sock = socket.create_connection((parsed.hostname, parsed.port),
                                    timeout=10)
    try:
        sock.sendall(b"POST /api/workbench/executions HTTP/1.1\r\n"
                     b"Host: 127.0.0.1\r\n"
                     b"Content-Type: application/json\r\n"
                     b"Content-Length: 100000000\r\n\r\n"
                     b'{"a":')
        sock.settimeout(10)
        start = time_module.monotonic()
        try:
            data = sock.recv(4096)
        except (socket.timeout, ConnectionError, OSError):
            data = b""
        elapsed = time_module.monotonic() - start
    finally:
        sock.close()
    # Server gave up quickly (closed/reset) instead of waiting for
    # the 100 MB that never arrive; without the bound this blocks
    # until the client gives up.
    assert elapsed < 8, elapsed
    assert data == b""


def test_security_headers_present(server):
    """Framing/clickjacking and MIME-sniffing headers are always sent."""
    call, _ = server
    parsed = urllib.parse.urlparse(call.base)

    import http.client
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port,
                                      timeout=10)
    try:
        conn.request("GET", "/api/workbench/health")
        res = conn.getresponse()
        res.read()
        assert res.getheader("X-Frame-Options") == "DENY"
        assert res.getheader("X-Content-Type-Options") == "nosniff"
        csp = res.getheader("Content-Security-Policy") or ""
        assert "frame-ancestors 'none'" in csp
    finally:
        conn.close()


# -- G10 chronicle endpoints -------------------------------------------------


def _finished_run(call):
    status, body = call("POST", "/api/workbench/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": "Acme", "scenario": "normal"}})
    assert status == 201
    return _wait(call, body["id"])


def test_chronicle_endpoints_for_finished_run(server):
    call, _ = server
    record = _finished_run(call)
    rid = record["id"]
    # Failure location rides on the record itself (success: none).
    assert record["failure"] is None
    status, body = call("GET", f"/api/workbench/executions/{rid}/events")
    assert status == 200
    assert body["total"] >= 4
    seqs = [r["seq"] for r in body["rows"]]
    assert seqs == sorted(seqs)
    assert body["rows"][0]["parent_id"] is None
    status, body = call(
        "GET", f"/api/workbench/executions/{rid}/events?kinds=verdict")
    assert status == 200
    assert body["total"] == 1
    assert body["rows"][0]["kind"] == "verdict"
    status, graph = call("GET", f"/api/workbench/executions/{rid}/graph")
    assert status == 200
    assert graph["run"] == rid
    assert graph["failure"] is None
    assert graph["counts"]["events"] >= 4
    assert any(n["id"] == "run" for n in graph["nodes"])
    status, export = call(
        "GET", f"/api/workbench/executions/{rid}/export")
    assert status == 200
    assert export["format"] == "chimera-export/1"
    assert export["run_id"] == rid


def test_compare_endpoint_needs_two_runs(server):
    call, _ = server
    first = _finished_run(call)
    second = _finished_run(call)
    status, body = call(
        "GET", f"/api/workbench/executions/{second['id']}"
        f"/compare?base={first['id']}")
    assert status == 200
    assert body["base"]["id"] == first["id"]
    assert body["current"]["id"] == second["id"]
    assert body["verdict_changed"] is False
    assert set(body["checks"]) == {"P1", "P2", "P3"}
    status, body = call(
        "GET", f"/api/workbench/executions/{second['id']}/compare")
    assert status == 400
    status, _ = call(
        "GET", f"/api/workbench/executions/{second['id']}"
        f"/compare?base=missing")
    assert status == 404


def test_chronicle_endpoints_404_unknown_run(server):
    call, _ = server
    for leaf in ("events", "timeline", "graph",
                 "compare?base=x", "export"):
        status, _ = call(
            "GET", f"/api/workbench/executions/missing/{leaf}")
        assert status == 404, leaf


# -- G11 external-agent example --------------------------------------------


def test_external_agent_claim_end_to_end(server):
    import subprocess
    import sys

    call, _ = server
    root = Path(__file__).resolve().parent.parent
    script = root / "examples" / "external_agent_claim.py"
    text = script.read_text(encoding="utf-8")
    for private in ("chimera", "workbench", "benchmarks", "veritas",
                    "guard", "adapters"):
        assert f"import {private}" not in text, private
        assert f"from {private}" not in text, private
    done = subprocess.run(
        [sys.executable, str(script), "--server", call.base,
         "--project-name", "ExampleWidget"],
        capture_output=True, text=True, timeout=120, cwd=str(root))
    assert done.returncode == 0, done.stderr
    assert "independent verdict: verified-success" in done.stdout
    assert "receipt claim:" in done.stdout


# -- G11 public contract: served spec + SDK roundtrip ------------------------


def test_openapi_served_matches_committed_file(server):
    call, _ = server
    status, body = call("GET", "/api/workbench/openapi.json")
    assert status == 200
    root = Path(__file__).resolve().parent.parent
    committed = json.loads(
        (root / "docs" / "openapi.json").read_text(encoding="utf-8"))
    assert body == committed
    assert "/executions/{id}/graph" in body["paths"]


def test_sdk_client_roundtrip(server):
    from chimera.sdk import Client, SubmitRequest

    call, _ = server
    client = Client(call.base)
    assert client.health()["ok"] is True
    exec_id = client.submit(SubmitRequest(
        workflow_id="create-project", driver="chimera",
        params={"project_name": "SdkWidget", "scenario": "normal"}))
    record = client.wait(exec_id, timeout=60)
    assert record.verdict == "verified-success"
    assert [c.check_id for c in record.checks] == ["P1", "P2", "P3"]
    events = client.events(exec_id)
    assert [e.seq for e in events] == sorted(e.seq for e in events)
    assert events[0].kind == "goal"
    graph = client.graph(exec_id)
    assert graph["counts"]["events"] == len(events)
    export = client.export(exec_id)
    assert export["format"] == "chimera-export/1"
    other = client.submit(SubmitRequest(
        workflow_id="create-project", driver="chimera",
        params={"project_name": "SdkOther", "scenario": "normal"}))
    client.wait(other, timeout=60)
    cmp = client.compare(other, exec_id)
    assert cmp["verdict_changed"] is False


# -- G13 vertical slice: /codeclaims -----------------------------------------


def _codecheck_harness_ok():
    from veritas import codecheck as codecheck_module

    try:
        codecheck_module._preflight_pretest()
    except Exception:
        return False
    return True


needs_codecheck_harness = pytest.mark.skipif(
    not _codecheck_harness_ok(),
    reason="this interpreter cannot run the isolated test harness "
           "(needs pytest outside user-site)")


@needs_codecheck_harness
def test_codeclaims_success_false_and_missing(server, tmp_path):
    import subprocess

    from veritas import codecheck as codecheck_module

    call, _ = server
    info = codecheck_module.build_demo_repo(tmp_path)
    try:
        def post(claim, **extra):
            body = {"repo": info["repo"], "claim": claim,
                    "trust": "local"}
            body.update(extra)
            return call("POST", "/api/workbench/codeclaims", body)

        status, body = post(codecheck_module.demo_claim(info["fix"]))
        assert status == 201, body
        status, record = call(
            "GET", f"/api/workbench/executions/{body['id']}")
        assert status == 200
        run = record["execution"]
        assert run["verdict"] == "verified-success"
        assert run["workflow_id"] == "code-claim"
        assert run["receipt"]["verification"]["verdict"] == \
            "verified-success"
        assert (tmp_path / "codeclaims" /
                f"{body['id']}.receipt.json").is_file()
        status, events = call(
            "GET", f"/api/workbench/executions/{body['id']}/events")
        assert status == 200
        assert "verdict" in [r["kind"] for r in events["rows"]]

        status, body = post(
            codecheck_module.demo_claim(info["regression"]))
        assert status == 201, body
        status, record = call(
            "GET", f"/api/workbench/executions/{body['id']}")
        assert record["execution"]["verdict"] == "verified-failure"

        status, body = post(
            codecheck_module.demo_claim(
                info["fix"], test_file="tests/test_slow.py"),
            timeout=5)
        assert status == 201, body
        status, record = call(
            "GET", f"/api/workbench/executions/{body['id']}")
        assert record["execution"]["verdict"] == "insufficient-evidence"
    finally:
        subprocess.run(["git", "-C", info["repo"], "worktree", "prune"],
                       capture_output=True, timeout=60, check=False)


def test_codeclaims_rejects_bad_requests(server):
    call, _ = server
    status, body = call("POST", "/api/workbench/codeclaims",
                        {"repo": "", "claim": {"sha": "nope"}})
    assert status == 400
    assert "error" in body
    status, body = call("POST", "/api/workbench/codeclaims",
                        {"repo": "/tmp", "claim": {"sha": "a" * 40},
                         "timeout": 99999})
    assert status == 400
    status, _ = call("POST", "/api/workbench/codeclaims", [1, 2])
    assert status == 400
    # Claimant-supplied approvals are refused outright (M2).
    status, body = call(
        "POST", "/api/workbench/codeclaims",
        {"repo": "/tmp", "claim": {"sha": "a" * 40},
         "approvals": {"a" * 40: "mallory"}})
    assert status == 400
    assert "never the request" in body["error"]


def test_codeclaims_busy_lanes_503(server, tmp_path):
    import subprocess

    from veritas import codecheck as codecheck_module
    from workbench import codeclaim as codeclaim_module

    call, _ = server
    info = codecheck_module.build_demo_repo(tmp_path)
    lanes = codeclaim_module._lanes()
    for _ in range(4):
        assert lanes.acquire(blocking=False)
    try:
        status, body = call(
            "POST", "/api/workbench/codeclaims",
            {"repo": info["repo"],
             "claim": codecheck_module.demo_claim(info["fix"])})
        assert status == 503, body
        assert "busy" in body["error"]
    finally:
        for _ in range(4):
            lanes.release()
    subprocess.run(["git", "-C", info["repo"], "worktree", "prune"],
                   capture_output=True, timeout=60, check=False)


@needs_codecheck_harness
def test_codeclaims_owner_file_attests_reviews(server, tmp_path):
    import subprocess

    from veritas import codecheck as codecheck_module

    call, _ = server
    info = codecheck_module.build_demo_repo(tmp_path)
    try:
        (tmp_path / "codecheck-approvals.json").write_text(
            json.dumps({info["fix"]: "owner"}), encoding="utf-8")
        claim = codecheck_module.demo_claim(
            info["fix"], require_review=True, reviewer="owner")
        status, body = call("POST", "/api/workbench/codeclaims",
                            {"repo": info["repo"], "claim": claim,
                             "trust": "local"})
        assert status == 201, body
        status, record = call(
            "GET", f"/api/workbench/executions/{body['id']}")
        assert record["execution"]["verdict"] == "verified-success"
    finally:
        subprocess.run(["git", "-C", info["repo"], "worktree", "prune"],
                       capture_output=True, timeout=60, check=False)


@needs_codecheck_harness
def test_codecheck_cli_server_mode_and_sdk(server, tmp_path):
    import subprocess
    import sys

    from chimera.sdk import Client
    from veritas import codecheck as codecheck_module

    call, _ = server
    info = codecheck_module.build_demo_repo(tmp_path)
    try:
        claim_path = tmp_path / "claim.json"
        claim_path.write_text(
            json.dumps(codecheck_module.demo_claim(info["fix"])),
            encoding="utf-8")
        done = subprocess.run(
            [sys.executable, "-m", "veritas.codecheck",
             "--repo", info["repo"], "--claim", str(claim_path),
             "--server", call.base, "--trust-local"],
            capture_output=True, text=True, timeout=300,
            cwd=str(Path(__file__).resolve().parent.parent))
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout)["status"] == "verified-success"
        client = Client(call.base)
        record = client.submit_codeclaim(
            info["repo"],
            codecheck_module.demo_claim(info["regression"]),
            trust="local")
        assert record.verdict == "verified-failure"
        assert record.terminal is True
    finally:
        subprocess.run(["git", "-C", info["repo"], "worktree", "prune"],
                       capture_output=True, timeout=60, check=False)


# -- G17 forge endpoints -------------------------------------------------------


def _studio_flow_definition():
    return {
        "variables": [{"name": "word"}],
        "steps": [
            {"key": "go", "type": "navigate", "url": "demo"},
            {"key": "pick", "type": "branch",
             "condition": {"left": "{{word}}", "op": "eq",
                           "right": "Acme"},
             "then": "yes", "else": "no"},
            {"key": "yes", "type": "fill", "selector": "#project-name",
             "value": "{{word}}"},
            {"key": "no", "type": "fill", "selector": "#project-name",
             "value": "Other"},
            {"key": "check", "type": "verify-text",
             "text": "Create project"},
        ],
    }


def _make_flow_workflow(call):
    status, body = call("POST", "/api/workbench/studio/workflows", {
        "name": "Flow", "environment": "demo", "description": ""})
    assert status == 201, body
    wid = body["id"]
    status, body = call(
        "POST", f"/api/workbench/studio/workflows/{wid}",
        {"definition": _studio_flow_definition()})
    assert status == 200, body
    return wid


def test_studio_dryrun_import_export_templates(server):
    call, _ = server
    wid = _make_flow_workflow(call)
    status, body = call(
        "POST", f"/api/workbench/studio/workflows/{wid}/dryrun",
        {"variables": {"word": "Acme"}})
    assert status == 200, body
    assert body["errors"] == []
    assert body["preview"][0] == "go"
    assert "yes" in body["preview"]
    assert body["approvals_needed"] == []
    status, body = call(
        "GET", f"/api/workbench/studio/workflows/{wid}/export")
    assert status == 200, body
    assert body["format"] == "chimera-studio/1"
    status, body = call("POST", "/api/workbench/studio/import", body)
    assert status == 201, body
    assert body["id"] != wid
    status, body = call("POST", "/api/workbench/studio/import",
                        {"format": "nope"})
    assert status == 400
    status, body = call("GET", "/api/workbench/studio/templates")
    assert status == 200
    assert {t["id"] for t in body["templates"]} == {
        "contact-branch", "list-fill-loop"}
    status, body = call(
        "GET", "/api/workbench/studio/templates/contact-branch")
    assert status == 200
    assert body["template"]["definition"]["steps"]
    status, _ = call(
        "GET", "/api/workbench/studio/templates/nope")
    assert status == 404


def test_studio_schedules_create_fire_stop(server, tmp_path):
    import time as _time

    call, store = server
    wid = _make_flow_workflow(call)
    status, body = call("POST", "/api/workbench/studio/schedules",
                        {"workflow_id": wid, "max_runs": 1,
                         "expires_in_s": 120})
    assert status == 400
    assert "confirm" in body["error"]
    status, body = call("POST", "/api/workbench/studio/schedules", {
        "workflow_id": wid, "max_runs": 1, "expires_in_s": 120,
        "variables": {"word": "Acme"}, "confirm": True})
    assert status == 201, body
    sid = body["id"]
    status, body = call("GET", "/api/workbench/studio/schedules")
    assert status == 200
    assert sid in [s["id"] for s in body["schedules"]]
    deadline = _time.monotonic() + 30
    while _time.monotonic() < deadline:
        status, body = call(
            "GET", f"/api/workbench/studio/schedules/{sid}")
        if body["schedule"]["status"] == "done":
            break
        _time.sleep(0.5)
    assert body["schedule"]["status"] == "done"
    assert body["schedule"]["runs_fired"] == 1
    status, body = call(
        "POST", f"/api/workbench/studio/schedules/{sid}/stop")
    assert status == 200
    status, _ = call(
        "POST", "/api/workbench/studio/schedules/missing/stop")
    assert status == 404


def test_studio_cli_and_sdk_use_same_contracts(server):
    import subprocess
    import sys

    from chimera.sdk import Client

    call, _ = server
    wid = _make_flow_workflow(call)
    client = Client(call.base)
    dry = client.studio_dryrun(wid, {"word": "Acme"})
    assert dry["errors"] == []
    assert dry["preview"][0] == "go"
    assert [t["id"] for t in client.studio_templates()] == [
        "contact-branch", "list-fill-loop"]
    done = subprocess.run(
        [sys.executable, "-m", "chimera", "studio", "dryrun",
         "--server", call.base, "--id", wid,
         "--params-json", '{"variables": {"word": "x"}}'],
        capture_output=True, text=True, timeout=60,
        cwd=str(Path(__file__).resolve().parent.parent))
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["errors"] == []
    done = subprocess.run(
        [sys.executable, "-m", "chimera", "studio", "templates",
         "--server", call.base],
        capture_output=True, text=True, timeout=60,
        cwd=str(Path(__file__).resolve().parent.parent))
    assert done.returncode == 0, done.stderr
    assert "contact-branch" in done.stdout


# -- G18 sentinel endpoints ------------------------------------------------------


def test_denial_blocked_and_recorded(server):
    call, _ = server
    status, body = call("POST", "/api/workbench/approvals", {
        "action": "deploy.prod", "scope": {}, "params": {}})
    assert status == 403, body
    status, body = call("GET", "/api/workbench/alerts?page_size=5")
    assert status == 200
    assert body["total"] >= 1
    assert body["rows"][0]["kind"] == "denial"
    assert "deploy.prod" in body["rows"][0]["summary"]
    # Throttled: a repeat denial adds no second row.
    before = body["total"]
    call("POST", "/api/workbench/approvals", {
        "action": "deploy.prod", "scope": {}, "params": {}})
    status, body = call("GET", "/api/workbench/alerts?page_size=5")
    assert body["total"] == before


def test_workers_reports_live_capacity(server):
    call, _ = server
    status, body = call("GET", "/api/workbench/workers")
    assert status == 200, body
    assert body["slots_total"] >= 1
    assert body["slots_free"] == body["slots_total"]
    assert body["open_executions"] == 0
    assert body["frozen"] is False
    assert body["workers"] == []


def test_emergency_stop_and_clear(server):
    call, _ = server
    status, body = call("POST", "/api/workbench/emergency/stop", {})
    assert status == 400
    status, body = call("POST", "/api/workbench/emergency/stop",
                        {"confirm": True, "reason": "drill"})
    assert status == 200, body
    assert body["frozen"] is True
    status, body = call("POST", "/api/workbench/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": "X", "scenario": "normal"}})
    assert status == 503, body
    assert "frozen" in body["error"]
    status, body = call("POST", "/api/workbench/emergency/clear", {})
    assert status == 200
    assert body["cleared"] is True
    status, body = call("POST", "/api/workbench/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": "X", "scenario": "normal"}})
    assert status == 201, body


def test_cancel_response_carries_real_state(server):
    call, _ = server
    status, body = call("POST", "/api/workbench/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": "Acme", "scenario": "normal"}})
    exec_id = body["id"]
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/cancel", {})
    assert status == 200
    assert "cancelled" in body and "status" in body
    record = _wait(call, exec_id)
    assert record["status"] in ("cancelled", "succeeded", "failed")


def test_pause_endpoints_validate(server):
    call, _ = server
    status, _ = call(
        "POST", "/api/workbench/executions/missing/pause",
        {"seconds": 10})
    assert status == 404
    status, body = call("POST", "/api/workbench/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": "Acme", "scenario": "normal"}})
    exec_id = body["id"]
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/pause",
        {"seconds": "x"})
    assert status == 400
    _wait(call, exec_id)
    status, body = call(
        "POST", f"/api/workbench/executions/{exec_id}/pause",
        {"seconds": 10})
    assert status == 200
    assert body["paused"] is False


def test_event_stream_bounded_delivery(server):
    import urllib.request

    call, _ = server
    status, body = call("POST", "/api/workbench/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": "Acme", "scenario": "normal"}})
    exec_id = body["id"]
    _wait(call, exec_id)
    url = (f"{call.base}/api/workbench/events/stream"
           f"?exec_id={exec_id}&limit=3&timeout_s=5")
    with urllib.request.urlopen(url, timeout=30) as res:
        assert res.status == 200
        assert res.headers.get_content_type() == "text/event-stream"
        raw = res.read().decode("utf-8")
    frames = [line for line in raw.splitlines()
              if line.startswith("data: ")]
    assert len(frames) == 3
    first = json.loads(frames[0][len("data: "):])
    assert first["exec_id"] == exec_id
    assert first["kind"] == "goal"
    url = (f"{call.base}/api/workbench/events/stream"
           f"?limit=2&timeout_s=5")
    with urllib.request.urlopen(url, timeout=30) as res:
        raw = res.read().decode("utf-8")
    assert len([line for line in raw.splitlines()
                if line.startswith("data: ")]) == 2
