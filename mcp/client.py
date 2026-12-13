"""Mediated MCP client: strict, pinned, Guard-routed stdio.

Spawns only explicitly registered servers (this interpreter plus
an allowlisted ``-m`` module or an absolute script path — never a
bare command name, never a URL, never a dynamic install), shakes
hands with version negotiation, PINs the tool manifest at connect
time, and validates every argument and every response byte.
``tools/list_changed`` re-fetches and DIFFS: new or altered tools
are refused until the owner re-registers (review gate). All
server text is untrusted data; calls route through Guard via the
gateway, never straight to a model.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from mcp import MCP_VERSION, protocol as proto

ALLOWED_MODULES = ("mcp.server",)


class MCPClientError(ValueError):
    pass


class MCPTimeoutError(MCPClientError):
    pass


class MCPManifestError(MCPClientError):
    """The server changed its tools without re-registration."""


def _resolve_script(argv: List[str]) -> Path:
    """Resolve what argv actually executes (strict shapes only)."""
    if len(argv) < 2 or argv[0] != sys.executable:
        raise MCPClientError(
            "server argv must start with this interpreter")
    if argv[1] == "-m":
        if len(argv) < 3 or argv[2] not in ALLOWED_MODULES:
            raise MCPClientError(
                f"-m module must be one of {ALLOWED_MODULES}")
        import importlib.util

        spec = importlib.util.find_spec(argv[2])
        if spec is None or spec.origin is None:
            raise MCPClientError(f"module {argv[2]} unresolvable")
        return Path(spec.origin)
    script = Path(argv[1])
    if not script.is_absolute() or not script.is_file():
        raise MCPClientError(
            "server script must be an absolute file path")
    return script


def pin_of(argv: List[str]) -> str:
    """Identity pin: sha256 of the resolved server file."""
    return hashlib.sha256(
        _resolve_script(list(argv)).read_bytes()).hexdigest()


def _check_schema(tool: Any) -> Dict[str, Any]:
    if not isinstance(tool, dict):
        raise MCPClientError("tool manifest entry must be an object")
    name = tool.get("name")
    if not isinstance(name, str) or not name or len(name) > 128:
        raise MCPClientError("tool name malformed")
    schema = tool.get("inputSchema", {})
    if not isinstance(schema, dict):
        raise MCPClientError(f"tool {name}: inputSchema malformed")
    if schema.get("type", "object") != "object":
        raise MCPClientError(f"tool {name}: only object schemas")
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        raise MCPClientError(f"tool {name}: bad properties")
    for prop_key, prop_val in props.items():
        # Every downstream reader does (declared or {}).get(...):
        # a non-dict value (properties:{x:42}) would crash with a
        # raw AttributeError instead of a typed refusal.
        if not isinstance(prop_key, str) or not isinstance(
                prop_val, dict):
            raise MCPClientError(
                f"tool {name}: bad property {prop_key!r}")
    required = schema.get("required", [])
    if not isinstance(required, list) or not all(
            isinstance(r, str) for r in required):
        raise MCPClientError(f"tool {name}: bad required list")
    return {"name": name,
            "description": str(tool.get("description", ""))[:2000],
            "properties": {k: v for k, v in props.items()
                           if isinstance(k, str)},
            "required": list(required)}


class MCPClient:
    """One stdio connection with a pinned manifest."""

    def __init__(self, argv: List[str], *,
                 timeout: float = 30.0,
                 max_response_bytes: int = 1024 * 1024) -> None:
        self._argv = list(argv)
        self._timeout = max(1.0, float(timeout))
        self._cap = max(1024, int(max_response_bytes))
        self._pin = pin_of(self._argv)
        self._proc: Optional[subprocess.Popen] = None
        self._next_id = 0
        self._manifest: Dict[str, Dict[str, Any]] = {}
        self._server_info: Dict[str, Any] = {}
        self._lock = threading.Lock()

    @property
    def pin(self) -> str:
        return self._pin

    @property
    def manifest(self) -> Dict[str, Dict[str, Any]]:
        return {k: dict(v) for k, v in self._manifest.items()}

    # -- lifecycle ---------------------------------------------------

    def connect(self) -> Dict[str, Any]:
        """Spawn, handshake, and pin the manifest. Idempotent-ish:
        a second connect re-pins from scratch (review gate lives in
        the gateway, which refuses silent changes)."""
        script = _resolve_script(self._argv)
        if hashlib.sha256(script.read_bytes()).hexdigest() != \
                self._pin:
            raise MCPClientError(
                "server file changed since registration; "
                "re-register after review")
        self.close()
        try:
            self._proc = subprocess.Popen(
                self._argv, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=False, start_new_session=True)
        except OSError as exc:
            raise MCPClientError(
                f"cannot spawn server: {exc}") from None
        try:
            hello = self._request("initialize", {
                "protocolVersion": MCP_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "chimera-mcp",
                               "version": "1.0.0"}})
            if not isinstance(hello, dict):
                raise MCPClientError("bad initialize response")
            if hello.get("protocolVersion") != MCP_VERSION:
                raise MCPClientError(
                    "protocol version mismatch: server speaks "
                    f"{hello.get('protocolVersion')!r}")
            self._server_info = hello.get("serverInfo", {}) \
                if isinstance(hello.get("serverInfo"), dict) else {}
            self._notify("notifications/initialized")
            listed = self._request("tools/list", {})
            if not isinstance(listed, dict) or not isinstance(
                    listed.get("tools"), list):
                raise MCPClientError("bad tools/list response")
            self._manifest = {}
            for tool in listed["tools"]:
                checked = _check_schema(tool)
                self._manifest[checked["name"]] = checked
        except Exception:
            self.close()
            raise
        return self.manifest

    def refresh(self) -> Dict[str, Any]:
        """Re-list and DIFF against the pinned manifest.

        Identical re-lists are fine; any added/removed/altered tool
        raises MCPManifestError and poisons this connection (close
        + re-register after human review to proceed).
        """
        listed = self._request("tools/list", {})
        if not isinstance(listed, dict) or not isinstance(
                listed.get("tools"), list):
            raise MCPClientError("bad tools/list response")
        fresh = {}
        for tool in listed["tools"]:
            checked = _check_schema(tool)
            fresh[checked["name"]] = checked
        if fresh != self._manifest:
            added = sorted(set(fresh) - set(self._manifest))
            removed = sorted(set(self._manifest) - set(fresh))
            altered = sorted(
                k for k in fresh
                if k in self._manifest
                and fresh[k] != self._manifest[k])
            self.close()
            raise MCPManifestError(
                f"tool manifest changed: added={added} "
                f"removed={removed} altered={altered}")
        return self.manifest

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                import os
                import signal

                if os.name == "nt":
                    proc.kill()
                else:
                    os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            try:
                proc.kill()
            except OSError:
                pass
            proc.wait(timeout=10)

    # -- calls --------------------------------------------------------

    def call(self, name: str, arguments: Dict[str, Any], *,
             timeout: Optional[float] = None) -> str:
        """Call a pinned tool: client-side schema check, timeout,
        response validation. Returns the text of the first text
        block (untrusted data, never executed)."""
        spec = self._manifest.get(name)
        if spec is None:
            raise MCPClientError(f"tool {name!r} not in manifest")
        if not isinstance(arguments, dict):
            raise MCPClientError("arguments must be an object")
        for key in spec["required"]:
            if key not in arguments:
                raise MCPClientError(f"missing argument {key!r}")
        unknown = set(arguments) - set(spec["properties"])
        if unknown:
            raise MCPClientError(
                f"unknown arguments {sorted(unknown)}")
        for key, value in arguments.items():
            declared = (spec["properties"].get(key) or {}).get(
                "type", "string")
            if declared == "string" and not isinstance(value, str):
                raise MCPClientError(f"{key} must be text")
            if declared == "object" and not isinstance(value, dict):
                raise MCPClientError(f"{key} must be an object")
            if declared == "integer" and type(value) is not int:
                raise MCPClientError(f"{key} must be an integer")
            if declared == "boolean" and type(value) is not bool:
                raise MCPClientError(f"{key} must be a bool")
        if len(json.dumps(arguments)) > proto.MAX_LINE_BYTES // 2:
            raise MCPClientError("arguments exceed size cap")
        answer = self._request("tools/call",
                               {"name": name, "arguments": arguments},
                               timeout=timeout)
        if not isinstance(answer, dict):
            raise MCPClientError("bad tools/call response")
        blocks = answer.get("content")
        if not isinstance(blocks, list) or not blocks:
            raise MCPClientError("tool returned no content")
        try:
            texts = [proto.check_text_block(b) for b in blocks]
        except proto.ProtocolError as exc:
            raise MCPClientError(f"bad content: {exc}") from None
        if answer.get("isError") is True:
            raise MCPClientError(f"tool {name} error: {texts[0][:500]}")
        return texts[0]

    # -- wire ----------------------------------------------------------

    def _request(self, method: str, params: Dict[str, Any], *,
                 timeout: Optional[float] = None) -> Any:
        proc = self._proc
        if proc is None or proc.stdin is None \
                or proc.stdout is None:
            raise MCPClientError("not connected")
        with self._lock:
            self._next_id += 1
            ident = self._next_id
            line = proto.encode({"jsonrpc": "2.0", "id": ident,
                                 "method": method, "params": params})
            try:
                proc.stdin.write(line)
                proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise MCPClientError(
                    f"server write failed: {exc}") from None
            raw = self._readline(proc, timeout or self._timeout)
        try:
            doc = proto.parse_message(raw)
        except proto.ProtocolError as exc:
            raise MCPClientError(f"bad response: {exc}") from None
        if doc.get("id") != ident:
            raise MCPClientError("response id mismatch")
        if "error" in doc:
            error = doc["error"]
            raise MCPClientError(
                f"server error {error.get('code')}: "
                f"{error.get('message', '')}"[:500])
        if "result" not in doc:
            raise MCPClientError("response has no result")
        return doc["result"]

    def _notify(self, method: str) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise MCPClientError("not connected")
        with self._lock:
            try:
                proc.stdin.write(proto.encode(
                    proto.notification(method)))
                proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise MCPClientError(
                    f"server write failed: {exc}") from None

    def _readline(self, proc: subprocess.Popen,
                  budget: float) -> bytes:
        import select

        out = proc.stdout
        assert out is not None
        deadline = time.monotonic() + max(0.5, budget)
        chunks = []
        total = 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MCPTimeoutError("server read timed out")
            ready, _, _ = select.select([out], [], [], remaining)
            if not ready:
                raise MCPTimeoutError("server read timed out")
            piece = out.readline(65536)
            if not piece:
                raise MCPClientError(
                    "server closed stdout (crashed?)")
            chunks.append(piece)
            total += len(piece)
            if total > self._cap:
                raise MCPClientError("response exceeds size cap")
            if piece.endswith(b"\n"):
                return b"".join(chunks)
