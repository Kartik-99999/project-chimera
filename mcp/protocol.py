"""Strict JSON-RPC 2.0 message layer for MCP stdio.

Every inbound line is size-capped, parsed, and shape-checked;
anything malformed yields a JSON-RPC error object, never an
exception across the wire and never a best-effort parse. All
server text is untrusted data on the client side.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

MAX_LINE_BYTES = 1024 * 1024
MAX_STRING = 256 * 1024


class ProtocolError(ValueError):
    """A message violates JSON-RPC shape (carries the RPC code)."""

    def __init__(self, code: int, message: str,
                 ident: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.ident = ident


def _valid_id(value: Any) -> bool:
    return isinstance(value, (str, int)) and not isinstance(
        value, bool) and (not isinstance(value, str) or
                           (0 < len(value) <= 128))


def parse_message(line: bytes) -> Dict[str, Any]:
    """Parse one newline-delimited JSON-RPC message (strict)."""
    if len(line) > MAX_LINE_BYTES:
        raise ProtocolError(INVALID_REQUEST,
                            "message exceeds 1 MB cap")
    try:
        text = line.decode("utf-8")
    except ValueError:
        raise ProtocolError(PARSE_ERROR,
                            "message is not UTF-8") from None
    try:
        doc = json.loads(text)
    except ValueError:
        raise ProtocolError(PARSE_ERROR, "message is not JSON") \
            from None
    if not isinstance(doc, dict):
        raise ProtocolError(INVALID_REQUEST,
                            "message must be an object")
    if doc.get("jsonrpc") != "2.0":
        raise ProtocolError(INVALID_REQUEST,
                            "jsonrpc must be '2.0'")
    if "method" in doc:
        if not isinstance(doc["method"], str) or not doc["method"]:
            raise ProtocolError(INVALID_REQUEST,
                                "method must be text")
        params = doc.get("params", {})
        if not isinstance(params, (dict, list)):
            raise ProtocolError(INVALID_REQUEST,
                                "params must be object/array")
        if "id" in doc and not _valid_id(doc["id"]):
            raise ProtocolError(INVALID_REQUEST, "bad id")
        return doc
    if "result" in doc or "error" in doc:
        if "id" not in doc or not _valid_id(doc["id"]):
            raise ProtocolError(INVALID_REQUEST,
                                "response needs an id")
        if "error" in doc:
            error = doc["error"]
            if not isinstance(error, dict) or not isinstance(
                    error.get("code"), int):
                raise ProtocolError(INVALID_REQUEST,
                                    "error needs int code")
        return doc
    raise ProtocolError(INVALID_REQUEST,
                        "message is neither call nor response")


def encode(obj: Any) -> bytes:
    """Encode one outbound message (no embedded newlines)."""
    raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    if b"\n" in raw or len(raw) > MAX_LINE_BYTES:
        raise ProtocolError(INTERNAL_ERROR,
                            "outbound message unshippable")
    return raw + b"\n"


def response(ident: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def error(ident: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident,
            "error": {"code": code, "message": message[:500]}}


def notification(method: str,
                 params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    doc: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        doc["params"] = params
    return doc


def check_text_block(block: Any) -> str:
    """Validate one MCP content block; return its text.

    Only ``type: text`` blocks are accepted; anything else
    (images, resources, embedded calls) is refused — the client
    never fetches or renders server-supplied non-text.
    """
    if not isinstance(block, dict) or block.get("type") != "text":
        raise ProtocolError(INVALID_REQUEST,
                            "only text content blocks accepted")
    text = block.get("text", "")
    if not isinstance(text, str) or len(text) > MAX_STRING:
        raise ProtocolError(INVALID_REQUEST,
                            "text block malformed/oversize")
    return text
