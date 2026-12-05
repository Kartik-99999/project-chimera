"""MCP integration: narrow stdio server + mediated client (G16).

Speaks Model Context Protocol 2025-06-18 over newline-delimited
JSON-RPC on stdio (spec-verified; the official ``mcp`` 2.3.0 SDK
was inspected and deliberately NOT vendored — its anyio/httpx/
pydantic-class tree does not fit the stdlib-only sync core, and
our surface is four read-only tools plus a strict client).

Only calls routed through Chimera are governed: the server
exposes zero mutations, and the client pins server identities,
freezes tool manifests, validates every byte, and routes calls
through Guard. Live external servers stay disabled unless the
owner registers them explicitly.
"""

from __future__ import annotations

MCP_VERSION = "2025-06-18"
