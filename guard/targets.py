"""Scoped target capabilities for browser actions (G03).

A Playwright locator re-resolves on every call: the node it matched
at inspection time can be a different node — or an attacker's
same-name replacement — by action time. Retries widen the window to
seconds. This module replaces tag/name-only identity with a
short-lived capability bound to:

- the browser context (object identity),
- the frame (URL + name) and document (URL) that owned the node,
- the concrete element node (an ``ElementHandle`` plus an
  in-page witness token the handle stamped on it),
- the single authorized action, and
- an expiration deadline.

``authorize()`` inspects and binds; ``perform()`` re-validates
immediately before acting and refuses detached, replaced, morphed,
hidden, cross-frame, cross-document, cross-context, stale, ambiguous
or action-mismatched targets. Actions execute through the bound
handle — never through a re-resolving locator — so a replacement
node cannot receive the effect.

Residual race (stated, not closed): validation and the action are
separate protocol round-trips; Playwright offers no atomic
check-and-act. The window is milliseconds (down from seconds), and a
node detached inside it still fails closed: actions on detached or
collected nodes raise, which surfaces as an action error, never as
an effect on the wrong node.

No third-party imports; pages/handles are duck-typed so recording
proxies and test doubles work unchanged.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, Mapping, Optional

#: Actions a capability can authorize. Kept in sync with the
#: observer's record constants by test (drift would fork the log).
CLICK = "click"
FILL = "fill"
SELECT = "select"
PRESS = "press"

_ACTIONS = (CLICK, FILL, SELECT, PRESS)

#: Default capability lifetime (seconds). Authorize-then-act spans
#: milliseconds; anything older is re-authorized, never reused.
DEFAULT_TTL_S = 5.0


class TargetError(RuntimeError):
    """A target failed authorization or re-validation.

    Raised INSTEAD of acting. Distinct from action errors (a bound,
    valid target whose click/fill itself failed), which propagate
    unchanged so retry and classification keep working.
    """


@dataclass(frozen=True)
class TargetCapability:
    """A bound, expiring authorization to act on one DOM node."""

    action: str
    handle: Any
    context: Any
    frame_url: str
    frame_name: str
    doc_url: str
    witness: str
    tag: str
    input_type: str
    expires_at: float
    require_visible: bool
    #: Recording hook (RecordingLocator.record_call) or None; keeps
    #: the action log identical to locator-direct acts.
    record_call: Optional[Callable[..., Any]]
    target: Mapping[str, Any]


_STAMP_JS = """(el, tok) => {
    el.__chimera_tok = tok;
    return {tok: el.__chimera_tok, connected: el.isConnected,
            doc: el.ownerDocument ? el.ownerDocument.URL : '',
            tag: (el.tagName || '').toLowerCase(),
            type: (el.type || '').toLowerCase()};
}"""

_VERIFY_JS = """(el, tok) => ({
    tok: el.__chimera_tok, connected: el.isConnected,
    doc: el.ownerDocument ? el.ownerDocument.URL : '',
    tag: (el.tagName || '').toLowerCase(),
    type: (el.type || '').toLowerCase()})"""


def _describe(locator: Any) -> str:
    # Unwrap recording proxies so messages are identical with and
    # without instrumentation (a FactorySeam invariant).
    inner = locator
    for _ in range(4):
        if type(inner).__name__ != "RecordingLocator":
            break
        inner = getattr(inner, "_locator", inner)
    for attr in ("_selector", "_value", "_label"):
        value = getattr(inner, attr, None)
        if value:
            return str(value)[:80]
    return type(inner).__name__


def _page_context(page: Any) -> Any:
    return getattr(page, "context", None)


def _frame_identity(frame: Any) -> tuple:
    try:
        url = frame.url
    except Exception:  # noqa: BLE001 — exotic frame objects
        url = ""
    try:
        name = frame.name
    except Exception:  # noqa: BLE001 — exotic frame objects
        name = ""
    return str(url or ""), str(name or "")


def authorize(page: Any, locator: Any, action: str, *,
              ttl_s: float = DEFAULT_TTL_S,
              require_visible: bool = True) -> TargetCapability:
    """Inspect a locator and bind one node for one action.

    Fails closed: ambiguous (0 or 2+) matches, missing handles,
    hidden nodes (when ``require_visible``), and unreadable nodes
    all raise :class:`TargetError` instead of yielding a capability.
    """
    if action not in _ACTIONS:
        raise TargetError(f"unauthorized action {action!r}: want one of "
                          f"{', '.join(_ACTIONS)}")
    try:
        count = locator.count()
    except Exception as exc:  # noqa: BLE001 — unresolvable
        raise TargetError(
            f"cannot resolve target {_describe(locator)!r}: "
            f"{type(exc).__name__}") from exc
    if count != 1:
        raise TargetError(
            f"ambiguous target {_describe(locator)!r}: resolves to "
            f"{count} nodes, refusing to pick one")
    try:
        handle = locator.element_handle()
    except Exception as exc:  # noqa: BLE001 — unresolvable
        raise TargetError(
            f"cannot bind target {_describe(locator)!r}: "
            f"{type(exc).__name__}") from exc
    if handle is None:
        raise TargetError(
            f"target {_describe(locator)!r} vanished between resolve "
            "and bind")
    context = _page_context(page)
    try:
        frame_url, frame_name = _frame_identity(handle.owner_frame)
    except Exception as exc:  # noqa: BLE001 — frameless handle
        raise TargetError(
            f"target {_describe(locator)!r} has no readable frame: "
            f"{type(exc).__name__}") from exc
    witness = uuid.uuid4().hex
    try:
        snap = dict(handle.evaluate(_STAMP_JS, witness))
    except Exception as exc:  # noqa: BLE001 — dead node
        raise TargetError(
            f"target {_describe(locator)!r} is not inspectable "
            f"(detached?): {type(exc).__name__}") from exc
    if not snap.get("connected"):
        raise TargetError(
            f"target {_describe(locator)!r} is detached")
    if require_visible:
        try:
            visible = handle.is_visible()
        except Exception as exc:  # noqa: BLE001 — unreadable
            raise TargetError(
                f"target {_describe(locator)!r} visibility unreadable: "
                f"{type(exc).__name__}") from exc
        if not visible:
            raise TargetError(
                f"target {_describe(locator)!r} is hidden; refusing "
                f"{action}")
    record_call = getattr(locator, "record_call", None)
    if not callable(record_call):
        record_call = None
    target = getattr(locator, "locator_target", None)
    if not isinstance(target, Mapping):
        target = {"by": "handle"}
    return TargetCapability(
        action=action, handle=handle, context=context,
        frame_url=frame_url, frame_name=frame_name,
        doc_url=str(snap.get("doc") or ""),
        witness=witness, tag=str(snap.get("tag") or ""),
        input_type=str(snap.get("type") or ""),
        expires_at=time.monotonic() + ttl_s,
        require_visible=require_visible,
        record_call=record_call, target=dict(target))


def _check_frame(cap: TargetCapability) -> None:
    try:
        frame_url, frame_name = _frame_identity(
            cap.handle.owner_frame)
    except Exception as exc:  # noqa: BLE001 — dead handle
        raise TargetError(
            "target frame unreadable (detached?): "
            f"{type(exc).__name__}") from exc
    if (frame_url, frame_name) != (cap.frame_url, cap.frame_name):
        raise TargetError(
            f"target moved frames ({cap.frame_url!r} -> "
            f"{frame_url!r}); refusing {cap.action}")


def _check_witness(cap: TargetCapability) -> None:
    try:
        snap = dict(cap.handle.evaluate(_VERIFY_JS, cap.witness))
    except Exception as exc:  # noqa: BLE001 — dead node
        raise TargetError(
            "target no longer inspectable (navigated away or "
            f"detached?): {type(exc).__name__}") from exc
    if snap.get("tok") != cap.witness or not snap.get("connected"):
        raise TargetError(
            f"target node was replaced or detached; refusing "
            f"{cap.action}")
    if str(snap.get("doc") or "") != cap.doc_url:
        raise TargetError(
            f"target document changed ({cap.doc_url!r} -> "
            f"{snap.get('doc')!r}); refusing {cap.action}")
    if (str(snap.get("tag") or ""), str(snap.get("type") or "")) != (
            cap.tag, cap.input_type):
        raise TargetError(
            f"target morphed ({cap.tag}/{cap.input_type} -> "
            f"{snap.get('tag')}/{snap.get('type')}); refusing "
            f"{cap.action}")
    if cap.require_visible:
        try:
            visible = cap.handle.is_visible()
        except Exception as exc:  # noqa: BLE001 — unreadable
            raise TargetError(
                "target visibility unreadable at act time: "
                f"{type(exc).__name__}") from exc
        if not visible:
            raise TargetError(
                f"target hid before the {cap.action}; refusing it")


def _dispatch(cap: TargetCapability, action: str, value: Any,
              timeout_ms: int) -> str:
    handle = cap.handle
    if action == CLICK:
        handle.click(timeout=timeout_ms)
        return "clicked"
    if action == FILL:
        handle.fill("" if value is None else value,
                    timeout=timeout_ms)
        return "filled"
    if action == SELECT:
        handle.select_option(value, timeout=timeout_ms)
        return "selected"
    handle.press(value, timeout=timeout_ms)
    return "pressed"


def perform(cap: TargetCapability, page: Any, action: str, *,
            value: Any = None,
            timeout_ms: int = 5000) -> str:
    """Re-validate a capability and act through its bound handle.

    Every check runs immediately before the action. Authorization
    failures raise :class:`TargetError`; a validated action whose
    click/fill itself fails propagates the original error unchanged
    (recorded, like any attempt).
    """
    if action != cap.action:
        raise TargetError(
            f"capability authorizes {cap.action!r}, not {action!r}")
    if time.monotonic() >= cap.expires_at:
        raise TargetError(
            f"capability for {action} expired; re-authorize instead "
            "of reusing it")
    if _page_context(page) is not cap.context:
        raise TargetError(
            f"capability belongs to another context; refusing "
            f"{action}")
    _check_frame(cap)
    _check_witness(cap)
    # Fill/press values must be strings: capabilities authorize exact
    # actions, so a non-string value is refused, never coerced into
    # something the authorizer didn't see. (Select values stay
    # untyped — Playwright accepts str, list, and dict there.)
    if action in (FILL, PRESS) and value is not None \
            and not isinstance(value, str):
        raise TargetError(
            f"{action} value must be a string, got "
            f"{type(value).__name__}")
    extra: Dict[str, Any] = {}
    if action == FILL:
        extra = {"value_length": len("" if value is None else value)}

    def _run() -> str:
        return _dispatch(cap, action, value, timeout_ms)

    if cap.record_call is not None:
        return cap.record_call(action, extra, _run)
    return _run()


def act(page: Any, locator: Any, action: str, *,
        value: Any = None, timeout_ms: int = 5000,
        ttl_s: float = DEFAULT_TTL_S,
        require_visible: bool = True) -> str:
    """Authorize a locator and immediately act on the bound node.

    One-shot form for call sites that resolve and act together; each
    call (including each retry attempt) binds a fresh capability, so
    nothing resolved seconds ago is ever acted on.
    """
    cap = authorize(page, locator, action, ttl_s=ttl_s,
                    require_visible=require_visible)
    return perform(cap, page, action, value=value,
                   timeout_ms=timeout_ms)
