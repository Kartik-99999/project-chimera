"""G16: MCP integration — narrow server, mediated client/gateway.

A local fixture MCP server proves the gate: allowed read-only
tools, denied escalation, malformed output, timeouts, and
receipt-backed verification through our own server. Every byte
is validated; manifests pin at connect; Guard mediates calls.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from guard import authz as authz_module
from mcp import client as client_module
from mcp import gateway as gateway_module
from mcp import protocol as proto_module
from mcp import server as server_module
from tools.tools import ToolContext, ToolDeniedError

FIXTURE = str(Path(__file__).resolve().parent / "fixtures" /
              "mcp_testserver.py")


def _argv(*extra):
    return [sys.executable, FIXTURE, *extra]


@pytest.fixture()
def gateway():
    gw = gateway_module.Gateway()
    yield gw
    gw.close_all()


@pytest.fixture()
def authz():
    return authz_module.AuthorizationGateway(rules=(
        authz_module.PolicyRule(action="tool.mcp.demo.echo", scope={},
                               effect="allow"),
        authz_module.PolicyRule(action="tool.mcp.demo.add", scope={},
                               effect="allow"),
        authz_module.PolicyRule(action="*", scope={}, effect="deny",
                               reason="default"),))


# -- protocol layer --------------------------------------------------------


def test_protocol_rejects_malformed_lines():
    with pytest.raises(proto_module.ProtocolError):
        proto_module.parse_message(b"not json")
    with pytest.raises(proto_module.ProtocolError):
        proto_module.parse_message(b"x" * (2 * 1024 * 1024))
    with pytest.raises(proto_module.ProtocolError):
        proto_module.parse_message(
            b'{"jsonrpc":"2.0","id":1,"method":"x",'
            b'"params":{"nested":}}')
    with pytest.raises(proto_module.ProtocolError):
        proto_module.check_text_block({"type": "image"})
    good = proto_module.parse_message(
        b'{"jsonrpc":"2.0","id":1,"method":"ping"}')
    assert good["method"] == "ping"


# -- our server --------------------------------------------------------------


def test_server_handshake_and_tools_list():
    server = server_module.MCPServer()
    hello = server.handle({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18",
                   "capabilities": {},
                   "clientInfo": {"name": "t", "version": "1"}}})
    assert hello["result"]["protocolVersion"] == "2025-06-18"
    assert server.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/list"})["error"]
    assert server.handle({"jsonrpc": "2.0",
                          "method": "notifications/initialized"}) \
        is None
    listed = server.handle({"jsonrpc": "2.0", "id": 3,
                            "method": "tools/list"})
    names = [t["name"] for t in listed["result"]["tools"]]
    assert names == ["verify_receipt", "policy_check", "get_verdict"]
    assert server.handle({"jsonrpc": "2.0", "id": 4,
                          "method": "nope"})["error"]["code"] == -32601


def test_server_policy_check_and_bad_calls():
    server = server_module.MCPServer()
    server.handle({"jsonrpc": "2.0",
                   "method": "notifications/initialized"})
    answer = server.handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "policy_check",
                   "arguments": {"action": "run.local",
                                 "scope": {}}}})
    body = json.loads(answer["result"]["content"][0]["text"])
    assert body["effect"] == "allow"
    answer = server.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "policy_check",
                   "arguments": {"action": "run.local"}}})
    assert answer["result"]["isError"] is True
    answer = server.handle({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "nope", "arguments": {}}})
    assert answer["error"]["code"] == -32602


def test_server_verify_receipt_triage(tmp_path):
    from benchmarks import receipts as receipts_module

    server = server_module.MCPServer()
    server.handle({"jsonrpc": "2.0",
                   "method": "notifications/initialized"})
    receipt = receipts_module.build_receipt(
        task_id="w", run_id="r", claim="w run: ok", status="succeeded",
        verdict="verified-success", error_type=None, error=None,
        contract="pypi", contract_version=1, checks=[],
        all_satisfied=True, evidence_root="abc",
        evidence_digests={}, policy_decisions=[],
        started_at="2026-12-05T12:00:00Z",
        completed_at="2026-12-05T12:01:00Z", origin="local")
    answer = server.handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "verify_receipt",
                   "arguments": {"receipt": receipt}}})
    body = json.loads(answer["result"]["content"][0]["text"])
    assert body["status"] == "unsigned"
    assert body["valid"] is False
    answer = server.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "verify_receipt",
                   "arguments": {"receipt": {"nope": 1}}}})
    body = json.loads(answer["result"]["content"][0]["text"])
    assert body["status"] == "malformed"


def test_server_get_verdict_read_only(tmp_path):
    from workbench.store import Store

    db = tmp_path / "w.db"
    store = Store(db)
    try:
        exec_id = store.create_execution({
            "workflow_id": "w", "driver": "chimera",
            "scenario_id": "normal", "status": "succeeded",
            "verdict": "verified-success"})
        store.replace_verification(exec_id, [
            {"check_id": "S1", "satisfied": True, "detail": "ok"}])
    finally:
        store.close()
    server = server_module.MCPServer(db_path=str(db))
    server.handle({"jsonrpc": "2.0",
                   "method": "notifications/initialized"})
    answer = server.handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "get_verdict",
                   "arguments": {"run_id": exec_id}}})
    body = json.loads(answer["result"]["content"][0]["text"])
    assert body["verdict"] == "verified-success"
    assert body["checks"][0]["check_id"] == "S1"
    answer = server.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "get_verdict",
                   "arguments": {"run_id": "missing"}}})
    assert answer["result"]["isError"] is True


def test_server_stdio_roundtrip():
    script = ("\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18",
                               "capabilities": {},
                               "clientInfo": {"name": "t",
                                              "version": "1"}}}),
        json.dumps({"jsonrpc": "2.0",
                    "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "policy_check",
                               "arguments": {"action": "run.local",
                                             "scope": {}}}}),
        "definitely not json",
    ]) + "\n")
    done = subprocess.run(
        [sys.executable, "-m", "mcp.server"], input=script,
        capture_output=True, text=True, timeout=60,
        cwd=str(Path(__file__).resolve().parent.parent))
    assert done.returncode == 0, done.stderr
    lines = [json.loads(line) for line in done.stdout.splitlines()
             if line.strip()]
    assert lines[0]["result"]["protocolVersion"] == "2025-06-18"
    body = json.loads(lines[1]["result"]["content"][0]["text"])
    assert body["effect"] == "allow"
    assert lines[2]["error"]["code"] == -32700


# -- mediated client -----------------------------------------------------------


def test_client_pins_manifest_and_calls_tools():
    client = client_module.MCPClient(_argv())
    try:
        manifest = client.connect()
        assert sorted(manifest) == ["add", "echo"]
        assert client.call("echo", {"text": "hi"}) == "hi"
        assert client.call("add", {"a": 2, "b": 3}) == "5"
        with pytest.raises(client_module.MCPClientError):
            client.call("echo", {"text": 123})
        with pytest.raises(client_module.MCPClientError):
            client.call("missing", {})
        assert client.refresh() == manifest
    finally:
        client.close()


def test_client_rejects_bad_argv():
    with pytest.raises(client_module.MCPClientError):
        client_module.MCPClient(["evil-server"])
    with pytest.raises(client_module.MCPClientError):
        client_module.MCPClient(
            [sys.executable, "-m", "os"])
    with pytest.raises(client_module.MCPClientError):
        client_module.MCPClient(
            [sys.executable, "relative/path.py"])


def test_client_refuses_manifest_escalation():
    client = client_module.MCPClient(_argv("--escalate"))
    try:
        assert sorted(client.connect()) == ["add", "echo"]
        with pytest.raises(client_module.MCPManifestError,
                           match="admin_wipe"):
            client.refresh()
        # Poisoned: further calls fail closed until re-registration.
        with pytest.raises(client_module.MCPClientError):
            client.call("echo", {"text": "x"})
    finally:
        client.close()


def test_client_handles_malformed_output():
    client = client_module.MCPClient(_argv("--bad-shape"))
    try:
        client.connect()
        with pytest.raises(client_module.MCPClientError,
                           match="text"):
            client.call("echo", {"text": "x"})
    finally:
        client.close()


def test_client_timeout_kills_slow_server():
    client = client_module.MCPClient(_argv("--sleep", "30"),
                                     timeout=30.0)
    try:
        client.connect()
        with pytest.raises(client_module.MCPTimeoutError):
            client.call("echo", {"text": "x"}, timeout=2.0)
    finally:
        client.close()
    import time as _time

    _time.sleep(0.5)
    # No orphaned fixture process survives the timeout.
    left = subprocess.run(
        ["pgrep", "-f", "mcp_testserver.*--sleep"],
        capture_output=True, text=True, timeout=10)
    assert left.returncode != 0, left.stdout


# -- gateway ---------------------------------------------------------------------


def test_gateway_registers_pins_and_routes_guard(gateway, authz):
    pin = gateway.register("demo", _argv())
    assert len(pin) == 64
    assert gateway.registered() == ("demo",)
    manifest = gateway.connect("demo")
    assert sorted(manifest) == ["add", "echo"]
    ctx = ToolContext(authz=authz)
    echoed = gateway.call("demo", "echo", {"text": "hi"}, ctx)
    assert echoed.result["text"] == "hi"
    assert echoed.observation["server"] == "demo"
    assert "sha256" in echoed.observation
    total = gateway.call("demo", "add", {"a": 20, "b": 22}, ctx)
    assert total.result["text"] == "42"
    # Unknown tools and bad args fail before Guard spends anything.
    with pytest.raises(ToolDeniedError):
        gateway.call("demo", "admin_wipe", {}, ctx)
    with pytest.raises(Exception):
        gateway.call("demo", "add", {"a": "x", "b": 1}, ctx)


def test_gateway_identity_pin_catches_file_changes(gateway, tmp_path):
    script = tmp_path / "srv.py"
    script.write_text(Path(FIXTURE).read_text(encoding="utf-8"),
                      encoding="utf-8")
    argv = [sys.executable, str(script)]
    gateway.register("mut", argv)
    gateway.connect("mut")
    gateway.close("mut")
    script.write_text("# reviewed change\n" + script.read_text(
        encoding="utf-8"), encoding="utf-8")
    with pytest.raises(gateway_module.MCPGatewayError,
                       match="changed since registration"):
        gateway.connect("mut")


def test_gateway_allowlist_and_exotic_refusal(gateway, authz):
    gateway.register("narrow", _argv(), allow_tools=["echo"])
    manifest = gateway.connect("narrow")
    assert sorted(manifest) == ["echo"]
    ctx = ToolContext(authz=authz)
    with pytest.raises(ToolDeniedError):
        gateway.call("narrow", "add", {"a": 1, "b": 2}, ctx)
    gateway.register("weird", _argv("--exotic"))
    with pytest.raises(gateway_module.MCPGatewayError,
                       match="unsupported arg type"):
        gateway.connect("weird")


def test_gateway_refresh_gate_and_guard_deny(gateway, authz):
    gateway.register("shifty", _argv("--escalate"))
    gateway.connect("shifty")
    with pytest.raises(gateway_module.MCPGatewayError,
                       match="re-register after review"):
        gateway.refresh("shifty")
    locked = authz_module.AuthorizationGateway(rules=(
        authz_module.PolicyRule(action="*", scope={}, effect="deny",
                               reason="locked"),))
    gateway.register("demo2", _argv())
    gateway.connect("demo2")
    allow = authz_module.AuthorizationGateway(rules=(
        authz_module.PolicyRule(action="tool.mcp.demo2.echo", scope={},
                               effect="allow"),
        authz_module.PolicyRule(action="*", scope={}, effect="deny",
                               reason="default"),))
    assert gateway.call(
        "demo2", "echo", {"text": "x"},
        ToolContext(authz=allow)).result["text"] == "x"
    with pytest.raises(ToolDeniedError, match="denies"):
        gateway.call("demo2", "echo", {"text": "x"},
                     ToolContext(authz=locked))


def test_gateway_receipt_backed_verification(gateway, authz, tmp_path):
    """Our own server, driven through the mediated client: a real
    receipt triages end to end over stdio."""
    from benchmarks import receipts as receipts_module
    from workbench.store import Store

    db = tmp_path / "w.db"
    Store(db).close()
    gateway.register(
        "chimera",
        [sys.executable, "-m", "mcp.server", "--db", str(db)])
    manifest = gateway.connect("chimera")
    assert "verify_receipt" in manifest
    allow = authz_module.AuthorizationGateway(rules=(
        authz_module.PolicyRule(
            action="tool.mcp.chimera.verify_receipt", scope={},
            effect="allow"),
        authz_module.PolicyRule(action="*", scope={}, effect="deny",
                               reason="default"),))
    receipt = receipts_module.build_receipt(
        task_id="w", run_id="r", claim="w run: ok", status="succeeded",
        verdict="verified-success", error_type=None, error=None,
        contract="pypi", contract_version=1, checks=[],
        all_satisfied=True, evidence_root="abc",
        evidence_digests={}, policy_decisions=[],
        started_at="2026-12-05T12:00:00Z",
        completed_at="2026-12-05T12:01:00Z", origin="local")
    answer = gateway.call("chimera", "verify_receipt",
                          {"receipt": receipt},
                          ToolContext(authz=allow))
    assert json.loads(answer.result["text"])["status"] == "unsigned"
