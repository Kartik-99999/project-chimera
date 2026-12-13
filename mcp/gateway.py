"""Mediated MCP gateway: registered servers become Guarded tools.

Owners register servers EXPLICITLY (name, exact argv, per-tool
allowlist); registration pins the server file's sha256, and every
connect re-verifies it. Each allowed remote tool is exposed as an
operator ``Tool`` named ``mcp.<server>.<tool>`` so Guard
mediation, capability binding, and audit apply unchanged. The
manifest freezes at first connect: ``refresh()`` re-lists and
refuses any drift until the owner re-registers after review.

Scope: only calls routed through :meth:`Gateway.call` are
governed. Default policy denies every ``tool.mcp.*`` action: the
owner allows each remote tool individually (or approves per call).
Live external servers stay disabled unless the owner registers
them — registration IS the authorization, reviewable in one place.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from mcp import client as client_module
from tools import tools as tools_module


class MCPGatewayError(ValueError):
    pass


class Gateway:
    def __init__(self) -> None:
        self._servers: Dict[str, Dict[str, Any]] = {}

    def registered(self) -> tuple:
        return tuple(sorted(self._servers))

    def register(self, name: str, argv: List[str], *,
                 allow_tools: Optional[List[str]] = None,
                 timeout: float = 30.0) -> str:
        """Register a server explicitly; return its identity pin.

        No dynamic installation: argv must already satisfy the
        client's strict shapes, and the pin is the sha256 of the
        resolved server file at THIS moment (review point).
        """
        if not isinstance(name, str) or not name \
                or len(name) > 64 or "/" in name or "." in name:
            raise MCPGatewayError("bad server name")
        if name in self._servers:
            raise MCPGatewayError(f"server {name!r} registered")
        if allow_tools is not None and (
                not isinstance(allow_tools, list) or not all(
                    isinstance(t, str) for t in allow_tools)):
            raise MCPGatewayError("allow_tools must be a string list")
        try:
            pin = client_module.pin_of(list(argv))
        except client_module.MCPClientError as exc:
            raise MCPGatewayError(str(exc)) from None
        self._servers[name] = {
            "argv": list(argv), "pin": pin,
            "allow_tools": None if allow_tools is None
            else list(allow_tools),
            "timeout": max(1.0, float(timeout)),
            "client": None, "frozen": None,
        }
        return pin

    def unregister(self, name: str) -> None:
        entry = self._servers.pop(name, None)
        if entry is not None and entry["client"] is not None:
            try:
                entry["client"].close()
            except Exception:  # noqa: BLE001 — close is best-effort
                pass

    def connect(self, name: str) -> Dict[str, Dict[str, Any]]:
        """Connect, verify the pin, freeze the manifest, expose tools."""
        entry = self._servers.get(name)
        if entry is None:
            raise MCPGatewayError(f"unknown server {name!r}")
        client = client_module.MCPClient(
            entry["argv"], timeout=entry["timeout"])
        if client.pin != entry["pin"]:
            raise MCPGatewayError(
                f"server {name!r} file changed since registration; "
                f"re-register after review")
        manifest = client.connect()
        if entry["allow_tools"] is not None:
            unknown = sorted(set(entry["allow_tools"]) - set(manifest))
            if unknown:
                client.close()
                raise MCPGatewayError(
                    f"allowlist names absent tools {unknown}")
            manifest = {k: v for k, v in manifest.items()
                        if k in entry["allow_tools"]}
        if entry["frozen"] is not None and manifest != entry["frozen"]:
            # A second connect must NOT silently re-freeze: diff
            # against the pinned manifest and refuse drift, exactly
            # like refresh(). The old client stays live; the new
            # one is closed, never exposed.
            added = sorted(set(manifest) - set(entry["frozen"]))
            removed = sorted(set(entry["frozen"]) - set(manifest))
            altered = sorted(
                k for k in manifest
                if k in entry["frozen"]
                and manifest[k] != entry["frozen"][k])
            client.close()
            raise MCPGatewayError(
                f"server {name!r} changed its tools on reconnect: "
                f"added={added} removed={removed} "
                f"altered={altered}; re-register after review")
        if entry["client"] is not None:
            try:
                entry["client"].close()
            except Exception:  # noqa: BLE001 — replaced anyway
                pass
        entry["client"] = client
        entry["frozen"] = {k: dict(v) for k, v in manifest.items()}
        for tool_name, spec in manifest.items():
            self._expose(name, tool_name, spec)
        return {k: dict(v) for k, v in manifest.items()}

    def refresh(self, name: str) -> Dict[str, Dict[str, Any]]:
        """Re-list and refuse any manifest drift (review gate)."""
        entry = self._servers.get(name)
        if entry is None or entry["client"] is None:
            raise MCPGatewayError(f"server {name!r} not connected")
        try:
            fresh = entry["client"].refresh()
        except client_module.MCPManifestError as exc:
            entry["client"] = None
            raise MCPGatewayError(
                f"server {name!r} changed its tools: {exc}; "
                f"re-register after review") from None
        if entry["allow_tools"] is not None:
            fresh = {k: v for k, v in fresh.items()
                     if k in entry["allow_tools"]}
        if fresh != entry["frozen"]:
            raise MCPGatewayError(
                f"server {name!r} manifest drifted under the "
                f"allowlist; re-register after review")
        return {k: dict(v) for k, v in fresh.items()}

    def close(self, name: str) -> None:
        entry = self._servers.get(name)
        if entry is not None and entry["client"] is not None:
            entry["client"].close()
            entry["client"] = None

    def close_all(self) -> None:
        for name in list(self._servers):
            self.close(name)

    # -- operator exposure -------------------------------------------

    def _expose(self, server: str, tool: str,
                entry_spec: Dict[str, Any]) -> None:
        full = f"mcp.{server}.{tool}"
        params: Dict[str, type] = {}
        for arg, declared in entry_spec.get("properties",
                                            {}).items():
            kind = (declared or {}).get("type", "string")
            if kind == "string":
                params[arg] = str
            elif kind == "integer":
                params[arg] = int
            elif kind == "boolean":
                params[arg] = bool
            elif kind == "object":
                params[arg] = dict
            else:
                raise MCPGatewayError(
                    f"tool {full} uses unsupported arg type "
                    f"{kind!r} (narrow surface: string/integer/"
                    f"boolean/object only)")

        def run(call_params: Dict[str, Any], ctx: Any,
                budget: float) -> tuple:
            entry = self._servers.get(server)
            if entry is None or entry["client"] is None:
                from tools.tools import ToolDeniedError

                raise ToolDeniedError(
                    f"server {server!r} not connected")
            try:
                text = entry["client"].call(
                    tool, dict(call_params), timeout=budget)
            except client_module.MCPClientError as exc:
                from tools.tools import ToolError

                raise ToolError(f"{full} failed: {exc}") from None
            # The observation quotes the (untrusted) server text
            # verbatim plus its digest — data, never instructions.
            import hashlib

            observation = {
                "server": server, "tool": tool, "text": text,
                "sha256": hashlib.sha256(
                    text.encode("utf-8")).hexdigest()}
            return {"text": text}, observation

        from tools.tools import Tool, ToolSpec, register

        spec = ToolSpec(
            name=full, effects=("mcp.call",),
            params=params, timeout_s=60.0,
            description=f"MCP {server}/{tool} (manifest-pinned)",
            required=tuple(entry_spec.get("required", [])))
        register(Tool(spec, run))

    def call(self, server: str, tool: str,
             arguments: Mapping[str, Any],
             ctx: Any) -> Any:
        """Invoke through the operator layer (Guard-mediated)."""
        return tools_module.invoke(
            f"mcp.{server}.{tool}", dict(arguments), ctx)
