"""Approved HTTP fetch: GET-only urllib with hard bounds.

Allowlisted origins, no credentials anywhere (no auth headers, no
cookies persisted), redirects followed only within the same
approved origin (max 3), 1 MB body cap, socket timeouts. Proxy
environment is IGNORED by default (pinned direct connection):
ambient ``HTTP(S)_PROXY`` must not silently reroute a governed
fetch while sandboxed children run scrubbed — set
``CHIMERA_TRUST_PROXY_ENV=1`` to honor it explicitly. The
observation recomputes status/bytes/digest from the raw bytes —
independent of any parsed view.
"""

from __future__ import annotations

import hashlib
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict

from tools.tools import Tool, ToolContext, ToolDeniedError, ToolSpec, register

_MAX_REDIRECTS = 3
_BODY_CAP = 1024 * 1024


def _build_opener(*handlers: Any) -> Any:
    """Opener with pinned proxy behavior.

    Default: an empty ProxyHandler bypasses ambient proxy env
    (direct connection, same as scrubbed children). Only an
    explicit ``CHIMERA_TRUST_PROXY_ENV=1`` restores the default
    ProxyHandler that honors the environment.
    """
    if os.environ.get("CHIMERA_TRUST_PROXY_ENV") != "1":
        handlers = (urllib.request.ProxyHandler({}), *handlers)
    return urllib.request.build_opener(*handlers)


def _origin(url: str) -> str:
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https"):
        raise ToolDeniedError(f"refusing scheme of {url!r}")
    host = (parts.hostname or "").lower()
    if not host:
        raise ToolDeniedError(f"refusing dataless url {url!r}")
    origin = f"{parts.scheme}://{host}"
    if parts.port:
        origin += f":{parts.port}"
    return origin


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int,
                         msg: str, headers: Any,
                         newurl: str) -> Any:
        return None


def _fetch(params: Dict[str, Any], ctx: ToolContext,
           budget: float) -> tuple:
    url = params["url"]
    start = _origin(url)
    if start not in ctx.origins:
        raise ToolDeniedError(f"origin {start} not approved")
    opener = _build_opener(_NoRedirect)
    current = url
    history = []
    for _ in range(_MAX_REDIRECTS + 1):
        req = urllib.request.Request(
            current, method="GET",
            headers={"User-Agent": "chimera-tools/1",
                     "Accept": "*/*"})
        try:
            with opener.open(req, timeout=max(1.0, budget)) as res:
                status = res.status
                raw = res.read(_BODY_CAP + 1)
        except urllib.error.HTTPError as exc:
            if exc.code not in (301, 302, 303, 307, 308):
                raise ToolDeniedError(
                    f"fetch failed: HTTP {exc.code}") from None
            # Manual redirect hop: same approved origin only.
            nxt = (exc.headers or {}).get("Location", "")
            current = urllib.parse.urljoin(current, nxt)
            if _origin(current) != start:
                raise ToolDeniedError(
                    "redirect leaves the approved origin")
            history.append(current)
            continue
        except ToolDeniedError:
            raise
        except Exception as exc:  # noqa: BLE001 — typed below
            from tools.tools import ToolError

            raise ToolError(
                f"fetch failed: {type(exc).__name__}") from None
        if len(raw) > _BODY_CAP:
            raise ToolDeniedError("body exceeds 1 MB cap")
        digest = hashlib.sha256(raw).hexdigest()
        try:
            text = raw.decode("utf-8")
        except ValueError:
            text = ""
        observation = {"url": current, "status": status,
                       "bytes": len(raw), "sha256": digest,
                       "redirects": len(history)}
        return {"status": status, "text": text[:8000],
                "bytes": len(raw)}, observation
    raise ToolDeniedError("too many redirects")


def register_all() -> None:
    register(Tool(ToolSpec(
        name="http_fetch", effects=("http.fetch",),
        params={"url": str}, timeout_s=30.0,
        description="GET an approved origin (bounded)"), _fetch))
