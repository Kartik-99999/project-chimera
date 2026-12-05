"""Narrow MCP server: read-only verification operations over stdio.

Exposes exactly three tools — ``verify_receipt`` (offline receipt
triaging from an inline document), ``policy_check`` (Guard dry-run),
``get_verdict`` (read-only run verdict + checks) — and zero
mutations, zero resources, zero prompts. Argument shapes are
validated before dispatch; unknown methods and over-eager protocol
versions get spec-shaped errors, never tracebacks.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote as _quote

from mcp import MCP_VERSION, protocol as proto


class MCPServerError(ValueError):
    pass


def _tool_defs() -> List[Dict[str, Any]]:
    return [
        {"name": "verify_receipt",
         "description": "Triage an inline receipt WITHOUT keys: "
                        "reports malformed/unsigned/unverifiable "
                        "status. Unsigned status never implies truth.",
         "inputSchema": {
             "type": "object", "required": ["receipt"],
             "properties": {"receipt": {"type": "object"}}}},
        {"name": "policy_check",
         "description": "Dry-run the Guard policy for an action "
                        "and scope. No side effects.",
         "inputSchema": {
             "type": "object", "required": ["action", "scope"],
             "properties": {"action": {"type": "string"},
                            "scope": {"type": "object"}}}},
        {"name": "get_verdict",
         "description": "Read a run's status, verdict, and checks "
                        "from the workbench database (read-only).",
         "inputSchema": {
             "type": "object", "required": ["run_id"],
             "properties": {"run_id": {"type": "string"}}}},
    ]


def _text(payload: Any) -> Dict[str, Any]:
    return {"content": [{"type": "text",
                         "text": json.dumps(payload,
                                            sort_keys=True)}],
            "isError": False}


def _tool_error(message: str) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": message[:2000]}],
            "isError": True}


class MCPServer:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self._db_path = db_path
        self._initialized = False
        self._tools = {t["name"]: t for t in _tool_defs()}

    # -- dispatch ----------------------------------------------------

    def handle(self, doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        method = doc.get("method")
        ident = doc.get("id")
        if method is None:
            return None  # responses to our (nonexistent) requests
        if method == "notifications/initialized":
            self._initialized = True
            return None
        if method == "initialize":
            return proto.response(ident, self._hello(doc))
        if not self._initialized and method != "ping":
            return proto.error(ident, proto.INVALID_REQUEST,
                               "initialize first")
        if method == "ping":
            return proto.response(ident, {})
        if method == "tools/list":
            return proto.response(
                ident, {"tools": _tool_defs()})
        if method == "tools/call":
            return self._call(ident, doc.get("params", {}))
        return proto.error(ident, proto.METHOD_NOT_FOUND,
                           f"unknown method {method!r}")

    def _hello(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        params = doc.get("params", {})
        if not isinstance(params, dict):
            raise proto.ProtocolError(proto.INVALID_PARAMS,
                                      "initialize needs params")
        # Version negotiation per spec: echo ours when the client
        # asks for something we do not speak.
        asked = params.get("protocolVersion")
        version = MCP_VERSION if asked != MCP_VERSION else asked
        return {"protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "chimera-mcp",
                               "version": "1.0.0"}}

    # -- tools -------------------------------------------------------

    def _call(self, ident: Any, params: Any) -> Dict[str, Any]:
        if not isinstance(params, dict):
            return proto.error(ident, proto.INVALID_PARAMS,
                               "params must be an object")
        name = params.get("name")
        spec = self._tools.get(name) \
            if isinstance(name, str) else None
        if spec is None:
            return proto.error(ident, proto.INVALID_PARAMS,
                               f"unknown tool {name!r}")
        arguments = params.get("arguments", {})
        if not isinstance(arguments, dict):
            return proto.error(ident, proto.INVALID_PARAMS,
                               "arguments must be an object")
        try:
            if name == "verify_receipt":
                return proto.response(
                    ident, self._verify_receipt(arguments))
            if name == "policy_check":
                return proto.response(
                    ident, self._policy_check(arguments))
            return proto.response(
                ident, self._get_verdict(arguments))
        except MCPServerError as exc:
            return proto.response(ident, _tool_error(str(exc)))

    def _verify_receipt(
            self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        from benchmarks import receipts as receipts_module

        receipt = arguments.get("receipt")
        if not isinstance(receipt, dict):
            raise MCPServerError("receipt must be an object")
        # No keys on this path: signed receipts report
        # unverifiable (unknown key), never valid.
        result = receipts_module.verify_receipt(receipt, keys=None)
        return _text({"status": result.get("status"),
                      "valid": result.get("valid", False),
                      "reason": result.get("reason", "")})

    def _policy_check(
            self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        from guard import authz as authz_module

        action = arguments.get("action")
        scope = arguments.get("scope")
        if not isinstance(action, str) or not action:
            raise MCPServerError("action must be text")
        if not isinstance(scope, dict):
            raise MCPServerError("scope must be an object")
        gateway = authz_module.AuthorizationGateway()
        decision = gateway.decide(action, scope)
        return _text({"action": action, "scope": scope,
                      "effect": decision.effect,
                      "reason": decision.reason})

    def _get_verdict(
            self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        run_id = arguments.get("run_id")
        if not isinstance(run_id, str) or not run_id \
                or len(run_id) > 128:
            raise MCPServerError("run_id must be short text")
        if self._db_path is None:
            raise MCPServerError("server has no database")
        path = Path(self._db_path)
        if not path.is_file():
            raise MCPServerError("database file missing")
        conn = sqlite3.connect(
            f"file:{_quote(str(path), safe='/:')}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT status, verdict FROM executions WHERE id=?",
                (run_id,)).fetchone()
            if row is None:
                raise MCPServerError("unknown run")
            checks = [{
                "check_id": r[0], "satisfied": r[1],
                "detail": r[2]} for r in conn.execute(
                "SELECT check_id, satisfied, detail FROM "
                "verification WHERE exec_id=? ORDER BY check_id",
                (run_id,))]
        finally:
            conn.close()
        return _text({"run_id": run_id, "status": row[0],
                      "verdict": row[1], "checks": checks})


def serve(db_path: Optional[str] = None) -> int:
    """Run the stdio loop until stdin closes (nothing else exits)."""
    server = MCPServer(db_path=db_path)
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        line = stdin.readline()
        if not line:
            return 0
        line = line.strip()
        if not line:
            continue
        try:
            doc = proto.parse_message(line)
        except proto.ProtocolError as exc:
            stdout.write(proto.encode(proto.error(
                exc.ident, exc.code, str(exc))))
            stdout.flush()
            continue
        try:
            answer = server.handle(doc)
        except proto.ProtocolError as exc:
            answer = proto.error(doc.get("id"), exc.code, str(exc))
        except Exception:  # noqa: BLE001 — wire stays spec-shaped
            answer = proto.error(doc.get("id"),
                                 proto.INTERNAL_ERROR,
                                 "internal error")
        if answer is not None:
            stdout.write(proto.encode(answer))
            stdout.flush()


def main(argv: Any = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="mcp.server")
    parser.add_argument("--db", default=None)
    args = parser.parse_args(argv)
    return serve(db_path=args.db)


if __name__ == "__main__":
    raise SystemExit(main())
