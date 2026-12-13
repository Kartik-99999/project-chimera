"""G15: scoped operator tools — positive and denied effects.

Every adapter proves its happy path against a controlled target
(real Chromium on the local demo app, localhost HTTP stub,
disposable fs root, fixture sqlite, allowlisted shell) plus its
denials (escapes, injections, scope violations). Guard mediation
is exercised end to end, and no host credential can leak.
"""

import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from chimera.agent import get_demo_url
from guard import authz as authz_module
from tools import browser as browser_tools
from tools import db as db_tools
from tools import fs as fs_tools
from tools import http as http_tools
from tools import shell as shell_tools
from tools.tools import (
    ToolContext,
    ToolDeniedError,
    ToolError,
    get_tool,
    invoke,
    registered_tools,
)

browser_tools.register_all()
http_tools.register_all()
fs_tools.register_all()
db_tools.register_all()
shell_tools.register_all()


@pytest.fixture()
def authz():
    return authz_module.AuthorizationGateway()


@pytest.fixture()
def ctx(authz, tmp_path):
    return ToolContext(authz=authz)


def test_registry_lists_all_tools():
    assert registered_tools() == (
        "browser_click", "browser_fill", "browser_navigate",
        "browser_read_text", "browser_snapshot", "db_query",
        "fs_read", "fs_write", "http_fetch", "shell_run")
    with pytest.raises(ToolDeniedError):
        get_tool("browser_rm_rf")
    with pytest.raises(ToolDeniedError):
        invoke("nope", {}, ToolContext(
            authz=authz_module.AuthorizationGateway()))


def test_invoke_validates_params_strictly(ctx):
    with pytest.raises(ToolError, match="params must be an object"):
        invoke("browser_snapshot", [], ctx)
    with pytest.raises(ToolDeniedError, match="unknown params"):
        invoke("browser_snapshot", {"bogus": 1}, ctx)
    with pytest.raises(ToolError, match="missing param"):
        invoke("browser_navigate", {}, ctx)
    with pytest.raises(ToolError, match="must be text"):
        invoke("browser_navigate", {"url": 123}, ctx)


# -- browser (real Chromium, local demo app) --------------------------------


@pytest.fixture()
def page():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context()
        pg = context.new_page()
        try:
            yield pg
        finally:
            context.close()
            browser.close()


def test_browser_tools_fill_and_verify_independently(ctx, page):
    from chimera.assets import demo_asset_path

    ctx.page = page
    ctx.file_roots = (str(demo_asset_path("index.html").parent),)
    nav = invoke("browser_navigate", {"url": get_demo_url()}, ctx)
    assert nav.result["navigated"] is True
    assert nav.observation["url"].endswith("index.html")
    filled = invoke("browser_fill",
                    {"selector": "#project-name",
                     "value": "ToolWidget"}, ctx)
    # The observation re-reads the element: independent of the fill.
    assert filled.observation["matches"] is True
    assert filled.observation["value"] == "ToolWidget"
    clicked = invoke("browser_click", {"selector": "#create-btn"},
                     ctx)
    assert clicked.result["clicked"] is True
    read = invoke("browser_read_text",
                  {"selector": "#project-list"}, ctx)
    assert "ToolWidget" in read.result["text"]
    snap = invoke("browser_snapshot", {}, ctx)
    assert snap.observation["url"] == page.url


def test_browser_tools_deny_unapproved_origins(ctx, page):
    ctx.page = page
    ctx.origins = ()
    with pytest.raises(ToolDeniedError, match="not approved"):
        invoke("browser_navigate",
               {"url": "https://example.com/"}, ctx)
    with pytest.raises(ToolDeniedError, match="not approved"):
        invoke("browser_navigate",
               {"url": "javascript:alert(1)"}, ctx)
    ctx.page = None
    with pytest.raises(ToolDeniedError, match="ctx.page"):
        invoke("browser_snapshot", {}, ctx)


# -- http (localhost stub) --------------------------------------------------


class _Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/redir":
            self.send_response(302)
            self.send_header("Location", "/target")
            self.end_headers()
            return
        if self.path == "/offsite":
            self.send_response(302)
            self.send_header("Location",
                             "https://example.com/")
            self.end_headers()
            return
        if self.path == "/loop":
            self.send_response(302)
            self.send_header("Location", "/loop")
            self.end_headers()
            return
        body = b'{"hello": "stub"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def stub(ctx):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    thread = threading.Thread(target=server.serve_forever,
                              daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        ctx.origins = (base,)
        yield base
    finally:
        server.shutdown()
        server.server_close()


def test_http_fetch_positive_and_same_origin_redirect(ctx, stub):
    first = invoke("http_fetch", {"url": stub + "/"}, ctx)
    assert first.result["status"] == 200
    assert "stub" in first.result["text"]
    assert first.observation["sha256"] is not None
    assert first.observation["redirects"] == 0
    redir = invoke("http_fetch", {"url": stub + "/redir"}, ctx)
    assert redir.result["status"] == 200
    assert redir.observation["redirects"] == 1
    assert redir.observation["url"].endswith("/target")


def test_http_fetch_denies_escape_and_abuse(ctx, stub):
    with pytest.raises(ToolDeniedError, match="not approved"):
        invoke("http_fetch", {"url": "https://example.com/"}, ctx)
    with pytest.raises(ToolDeniedError, match="approved origin"):
        invoke("http_fetch", {"url": stub + "/offsite"}, ctx)
    with pytest.raises(ToolDeniedError, match="redirects"):
        invoke("http_fetch", {"url": stub + "/loop"}, ctx)
    with pytest.raises(ToolDeniedError, match="scheme"):
        invoke("http_fetch", {"url": "file:///etc/passwd"}, ctx)


# -- fs (disposable root) -----------------------------------------------------


def test_fs_write_read_roundtrip_with_reread(ctx, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    ctx.fs_root = str(root)
    written = invoke("fs_write",
                     {"path": "sub/note.txt",
                      "content": "hello fs"}, ctx)
    assert written.result["written"] is True
    assert written.observation["matches"] is True
    read = invoke("fs_read", {"path": "sub/note.txt"}, ctx)
    assert read.result["text"] == "hello fs"
    assert read.observation["sha256"] == \
        written.observation["sha256"]


def test_fs_denies_escapes_and_caps(ctx, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    ctx.fs_root = str(root)
    (tmp_path / "outside.txt").write_text("s3cret", encoding="utf-8")
    for evil in ("../outside.txt", "/etc/passwd", ".."):
        with pytest.raises(ToolDeniedError):
            invoke("fs_read", {"path": evil}, ctx)
        with pytest.raises(ToolDeniedError):
            invoke("fs_write", {"path": evil, "content": "x"}, ctx)
    link = root / "slink"
    link.symlink_to(tmp_path / "outside.txt")
    with pytest.raises(ToolDeniedError):
        invoke("fs_read", {"path": "slink"}, ctx)
    with pytest.raises(ToolDeniedError):
        invoke("fs_write", {"path": "slink", "content": "x"}, ctx)
    with pytest.raises(ToolDeniedError, match="exceeds"):
        invoke("fs_write",
               {"path": "big.bin", "content": "x" * (2 * 1024 * 1024)},
               ctx)
    ctx.fs_root = None
    with pytest.raises(ToolDeniedError, match="fs_root"):
        invoke("fs_read", {"path": "x"}, ctx)


# -- db (read-only fixture) ----------------------------------------------------


@pytest.fixture()
def db(ctx, tmp_path):
    path = tmp_path / "t.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE scores (student TEXT, total INT)")
    conn.execute("INSERT INTO scores VALUES ('amy', 90)")
    conn.execute("INSERT INTO scores VALUES ('bob', 40)")
    conn.commit()
    conn.close()
    ctx.db_path = str(path)
    return path


def test_db_query_parameterized_read(ctx, db):
    got = invoke("db_query",
                 {"sql": "SELECT total FROM scores WHERE student = :s",
                  "params": {"s": "amy"}}, ctx)
    assert got.result["rows"] == [[90]]
    assert got.result["truncated"] is False
    assert got.observation["count"] == 1


def test_db_query_denies_writes_and_injection(ctx, db):
    for evil in ("DROP TABLE scores",
                 "SELECT 1; DROP TABLE scores",
                 "UPDATE scores SET total = 0",
                 "DELETE FROM scores"):
        with pytest.raises(ToolDeniedError):
            invoke("db_query", {"sql": evil, "params": {}}, ctx)
    # Quoted-away injection is data, not code (zero rows, no error).
    got = invoke("db_query",
                 {"sql": "SELECT total FROM scores WHERE student = :s",
                  "params": {"s": "' OR '1'='1"}}, ctx)
    assert got.result["rows"] == []
    with pytest.raises(ToolDeniedError, match="scalar"):
        invoke("db_query",
               {"sql": "SELECT :x", "params": {"x": [1]}}, ctx)
    # The fixture is byte-identical: nothing wrote.
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM scores").fetchone() == (2,)
    finally:
        conn.close()


# -- shell (allowlist + sandbox) -------------------------------------------------


@pytest.fixture()
def shellctx(ctx, tmp_path):
    ctx.workdir = str(tmp_path / "work")
    Path(ctx.workdir).mkdir()
    ctx.shell = {
        "echo-name": ("/bin/echo", "{name}"),
        "true": ("/bin/true",),
    }
    return ctx


def test_shell_run_allowlisted(shellctx):
    done = invoke("shell_run",
                  {"command": "echo-name",
                   "slots": {"name": "hi"}}, shellctx)
    assert done.result["exit_code"] == 0
    assert "hi" in done.result["log_tail"]
    assert done.observation["sandbox"] != ""


def test_shell_run_denies_unlisted_and_injection(shellctx):
    with pytest.raises(ToolDeniedError, match="unapproved"):
        invoke("shell_run",
               {"command": "rm -rf /", "slots": {}}, shellctx)
    with pytest.raises(ToolDeniedError, match="unapproved"):
        invoke("shell_run", {"command": "echo-name; id",
                             "slots": {}}, shellctx)
    # Slots are argv elements, never shell: metacharacters are data.
    done = invoke("shell_run",
                  {"command": "echo-name",
                   "slots": {"name": "$(id)"}}, shellctx)
    assert done.result["exit_code"] == 0
    assert "$(id)" in done.result["log_tail"]
    shellctx.workdir = None
    with pytest.raises(ToolDeniedError, match="workdir"):
        invoke("shell_run", {"command": "true", "slots": {}},
               shellctx)


def test_shell_child_inherits_no_credentials(shellctx, monkeypatch,
                                             tmp_path):
    monkeypatch.setenv("SUPER_SECRET_TOKEN", "s3cret-value")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/ssh-sock")
    shellctx.shell = dict(shellctx.shell)
    shellctx.shell["env"] = ("/usr/bin/env",)
    done = invoke("shell_run", {"command": "env", "slots": {}},
                  shellctx)
    assert "s3cret-value" not in done.result["log_tail"]
    assert "ssh-sock" not in done.result["log_tail"]
    assert "SUPER_SECRET_TOKEN" not in done.result["log_tail"]


# -- Guard mediation end to end --------------------------------------------------


def test_guard_deny_blocks_before_any_effect(tmp_path):
    gated = authz_module.AuthorizationGateway(rules=(
        authz_module.PolicyRule(action="*", scope={}, effect="deny",
                               reason="locked"),))
    root = tmp_path / "root"
    root.mkdir()
    ctx = ToolContext(authz=gated, fs_root=str(root))
    with pytest.raises(ToolDeniedError, match="denies"):
        invoke("fs_write", {"path": "x.txt", "content": "x"}, ctx)
    assert not (root / "x.txt").exists()


def test_guard_approval_loop_binds_exact_call(tmp_path):
    gated = authz_module.AuthorizationGateway(rules=(
        authz_module.PolicyRule(
            action="tool.fs_write", scope={}, effect="require-approval",
            reason="owner gates writes"),
        authz_module.PolicyRule(action="*", scope={}, effect="deny",
                               reason="default"),))
    root = tmp_path / "root"
    root.mkdir()
    ctx = ToolContext(authz=gated, fs_root=str(root))
    params = {"path": "x.txt", "content": "v1"}
    with pytest.raises(ToolDeniedError, match="approval"):
        invoke("fs_write", params, ctx)
    request_id = gated.request_approval(
        "tool.fs_write", {"tool": "fs_write"},
        {"tool": "fs_write", **params})
    ctx.approval = gated.approve(request_id)
    done = invoke("fs_write", params, ctx)
    assert done.result["written"] is True
    # Single-use token is spent: a replay (even identical) refuses.
    with pytest.raises(ToolDeniedError, match="rejected"):
        invoke("fs_write", params, ctx)
    # ...as does any substitution under a fresh token.
    request_id = gated.request_approval(
        "tool.fs_write", {"tool": "fs_write"},
        {"tool": "fs_write", **params})
    ctx.approval = gated.approve(request_id)
    with pytest.raises(ToolDeniedError, match="rejected"):
        invoke("fs_write",
               {"path": "x.txt", "content": "VANDAL"}, ctx)
    assert (root / "x.txt").read_text(encoding="utf-8") == "v1"


def test_tool_error_boundary_types_unexpected_failures(tmp_path):
    from tools.tools import Tool, ToolSpec

    def boom(params, ctx, budget):
        raise RuntimeError("untyped kaboom")

    tool = Tool(ToolSpec(name="t_boom", effects=(), params={},
                         description=""), boom)
    from tools import tools as tools_module

    allow = authz_module.AuthorizationGateway(rules=(
        authz_module.PolicyRule(action="tool.t_boom", scope={},
                               effect="allow"),
        authz_module.PolicyRule(action="*", scope={}, effect="deny",
                               reason="default"),))
    tools_module._REGISTRY["t_boom"] = tool
    try:
        with pytest.raises(ToolError, match="kaboom"):
            invoke("t_boom", {}, ToolContext(authz=allow))
    finally:
        del tools_module._REGISTRY["t_boom"]
