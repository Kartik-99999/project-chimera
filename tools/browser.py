"""Browser tools: act through a netguard-protected page.

The page comes from the caller (the workbench executor installs
G01 network policy on its contexts); these tools add a second
layer: http(s) navigation only to explicitly approved origins,
``file://`` only under explicitly approved file roots (never
any-path: an open file gate plus read-back would exfiltrate any
local file into an observation), strict selectors/values,
playwright-enforced timeouts, Guard target capabilities for every
consequential act (authorize-then-perform with single use, value
binding, and purpose checks — never locator-direct), and an
INDEPENDENT re-read after every act — the observation never
trusts the action's return.
"""

from __future__ import annotations

import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict

from guard import targets as targets_module
from tools.tools import Tool, ToolContext, ToolDeniedError, ToolSpec, register

_TIMEOUT_MS = 15000


def _need_page(ctx: ToolContext) -> Any:
    page = ctx.page
    if page is None:
        raise ToolDeniedError("browser tools need ctx.page")
    return page


def _file_allowed(url: str, roots: tuple) -> bool:
    """A file:// URL is allowed only under an approved root."""
    parts = urllib.parse.urlparse(url)
    if parts.scheme != "file":
        return False
    if parts.hostname not in ("", None, "localhost"):
        return False
    try:
        candidate = Path(urllib.request.url2pathname(
            parts.path)).resolve()
    except (ValueError, OSError):
        return False
    for root in roots:
        try:
            candidate.relative_to(Path(root).resolve())
        except (ValueError, OSError):
            continue
        return True
    return False


def _origin_allowed(url: str, origins: tuple) -> bool:
    parts = urllib.parse.urlparse(url)
    if parts.scheme == "file":
        # File URLs never clear the ORIGIN bar — _navigate
        # admits them only under ctx.file_roots (below).
        return False
    if parts.scheme not in ("http", "https"):
        return False
    origin = f"{parts.scheme}://{parts.hostname or ''}"
    if parts.port:
        origin += f":{parts.port}"
    return origin in origins


def _navigate(params: Dict[str, Any], ctx: ToolContext,
              budget: float) -> tuple:
    url = params["url"]
    if urllib.parse.urlparse(url).scheme == "file":
        if not _file_allowed(url, ctx.file_roots):
            raise ToolDeniedError(
                f"file URL not under an approved root: {url!r}")
    elif not _origin_allowed(url, ctx.origins):
        raise ToolDeniedError(f"origin not approved for {url!r}")
    page = _need_page(ctx)
    page.goto(url, timeout=min(budget, 60.0) * 1000)
    # Independent re-read: fresh property reads after load.
    observation = {"url": page.url, "title": page.title()}
    return {"navigated": True}, observation


def _snapshot(params: Dict[str, Any], ctx: ToolContext,
              budget: float) -> tuple:
    page = _need_page(ctx)
    observation = {"url": page.url, "title": page.title()}
    return dict(observation), observation


def _fill(params: Dict[str, Any], ctx: ToolContext,
          budget: float) -> tuple:
    page = _need_page(ctx)
    selector, value = params["selector"], params["value"]
    try:
        targets_module.act(
            page, page.locator(selector), "fill", value=value,
            timeout_ms=int(min(budget, 60.0) * 1000))
    except targets_module.TargetError as exc:
        raise ToolDeniedError(
            f"fill target failed Guard re-validation: {exc}") from exc
    # Independent re-read through a fresh locator.
    seen = page.input_value(selector)
    observation = {"selector": selector, "value": seen,
                   "matches": seen == value}
    return {"filled": True}, observation


def _click(params: Dict[str, Any], ctx: ToolContext,
           budget: float) -> tuple:
    page = _need_page(ctx)
    selector = params["selector"]
    try:
        targets_module.act(
            page, page.locator(selector), "click",
            timeout_ms=int(min(budget, 60.0) * 1000))
    except targets_module.TargetError as exc:
        raise ToolDeniedError(
            f"click target failed Guard re-validation: {exc}") from exc
    observation = {"selector": selector, "url": page.url,
                   "title": page.title()}
    return {"clicked": True}, observation


def _read_text(params: Dict[str, Any], ctx: ToolContext,
               budget: float) -> tuple:
    page = _need_page(ctx)
    text = page.inner_text(params["selector"])
    observation = {"selector": params["selector"], "text": text}
    return {"text": text}, observation


def register_all() -> None:
    register(Tool(ToolSpec(
        name="browser_navigate", effects=("browser.act",),
        params={"url": str}, timeout_s=60.0,
        description="Navigate the page (approved origins + file)"),
        _navigate))
    register(Tool(ToolSpec(
        name="browser_snapshot", effects=("browser.read",),
        params={}, timeout_s=30.0,
        description="Read back url + title"), _snapshot))
    register(Tool(ToolSpec(
        name="browser_fill", effects=("browser.act",),
        params={"selector": str, "value": str}, timeout_s=30.0,
        description="Fill a field, then re-read it"), _fill))
    register(Tool(ToolSpec(
        name="browser_click", effects=("browser.act",),
        params={"selector": str}, timeout_s=30.0,
        description="Click, then re-read page state"), _click))
    register(Tool(ToolSpec(
        name="browser_read_text", effects=("browser.read",),
        params={"selector": str}, timeout_s=30.0,
        description="Read an element's text"), _read_text))
