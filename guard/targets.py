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
- the single authorized action,
- the action's exact value (fill/select/press bind a hash of the
  value the authorizer saw; substitution is refused, never
  coerced),
- the node's purpose attributes (link href, button/input resolved
  form action, owner-form action — mutation is refused), and
- an expiration deadline plus single use (a capability acts at
  most once; retries re-authorize).

``authorize()`` inspects and binds; ``perform()`` re-validates
immediately before acting and refuses detached, replaced, morphed,
hidden, cross-frame, cross-document, cross-context, stale, reused,
value-substituted, purpose-changed, ambiguous or action-mismatched
targets. Actions execute through the bound handle — never through
a re-resolving locator — so a replacement node cannot receive
the effect.

Residual race (stated, not closed): validation and the action are
separate protocol round-trips; Playwright offers no atomic
check-and-act. The window is milliseconds (down from seconds), and a
node detached inside it still fails closed: actions on detached or
collected nodes raise, which surfaces as an action error, never as
an effect on the wrong node.

Further residuals (inherent, documented): event-handler swaps
(``addEventListener``/``onclick`` reassignment) are not enumerable
and therefore not snapshotted — a same-node handler swap between
authorize and perform is invisible; shadow-DOM retargeting inside
the bound node is likewise invisible. Purpose binding covers the
declarative routing surface (href, form + overrides, field
identity, anchor exfil attributes), not imperative handlers.

No third-party imports; pages/handles are duck-typed so recording
proxies and test doubles work unchanged.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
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

#: Upper bound on requested lifetimes. Long TTLs widen every race
#: window the module narrows (finding 5); legitimate flows act in
#: milliseconds, so anything beyond ten minutes is refused.
MAX_TTL_S = 600.0


class TargetError(RuntimeError):
    """A target failed authorization or re-validation.

    Raised INSTEAD of acting. Distinct from action errors (a bound,
    valid target whose click/fill itself failed), which propagate
    unchanged so retry and classification keep working.
    """


@dataclass(frozen=True)
class TargetCapability:
    """A bound, expiring, single-use authorization for one DOM node."""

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
    #: sha256 of the canonical action value (fill/select/press) or
    #: None for click. The plaintext is never stored: fill values
    #: routinely contain secrets.
    value_hash: Optional[str] = None
    #: Purpose snapshot: canonical JSON over the fields that decide
    #: WHERE the effect goes (link href/target/download/ping,
    #: button form action + overrides + value, owner-form identity
    #: + action + method + enctype + target, field name). Compared
    #: by string equality; any drift refuses the act.
    purpose: str = ""


#: Single-use registry: witness -> expires_at, guarded by _USE_LOCK.
#: Pruned when large; eviction is safe because evicted entries are
#: necessarily long-expired (perform() refuses stale first).
_CONSUMED: Dict[str, float] = {}
_CONSUMED_CAP = 16384
_USE_LOCK = threading.Lock()


def _canonical_value(value: Any) -> bytes:
    """Deterministic TYPE-TAGGED bytes for a fill/select/press value.

    The tag matters: ``'["b"]'`` (str) and ``["b"]`` (list) select
    different options and must never share a digest (M4-G04 review
    finding 1). ``None`` is unrepresentable — callers bind it as
    ``value_hash=None`` instead of hashing here.
    """
    return json.dumps(
        {"t": type(value).__name__, "v": value},
        sort_keys=True, default=repr).encode("utf-8")


def _value_digest(value: Any) -> str:
    return hashlib.sha256(_canonical_value(value)).hexdigest()


def _note_consumed(witness: str, expires_at: float) -> bool:
    """Mark a witness used. False if it was already consumed.

    Raises :class:`TargetError` when the registry is full of LIVE
    entries: evicting an unexpired witness would re-arm it, so
    saturation fails closed instead (M4-G04 review finding 5).
    """
    now = time.monotonic()
    with _USE_LOCK:
        if witness in _CONSUMED:
            return False
        if len(_CONSUMED) >= _CONSUMED_CAP:
            for key, deadline in list(_CONSUMED.items()):
                if deadline <= now:
                    del _CONSUMED[key]
        if len(_CONSUMED) >= _CONSUMED_CAP:
            raise TargetError(
                "capability registry saturated with live entries; "
                "refusing to evict (retry after expiry)")
        _CONSUMED[witness] = expires_at
        return True


#: Purpose fields: everything that decides WHERE the effect goes.
#: Compared as one canonical JSON string; any drift refuses.
_PURPOSE_KEYS = ("href", "target", "download", "ping", "name",
                 "value", "formTok", "formAction", "method",
                 "enctype", "formTarget")

#: Shared purpose probe (stamp and verify MUST agree — one source).
#: ``tag`` compares case-insensitively: SVG links report lowercase
#: ``a`` (M4-G04 review finding 7). ``formTok`` is stamped on the
#: owner form at authorize time, so moves between equal-action
#: forms still refuse (finding 2). Per-button overrides win over
#: the form's own method/enctype/target (finding 3). ``name`` and
#: button ``value`` pin field identity (finding 4).
_PURPOSE_FN = """(el, tok, stamp) => {
    const tag = String(el.tagName || '').toUpperCase();
    const out = {href: '', target: '', download: '', ping: '',
                 name: '', value: '', formTok: '', formAction: '',
                 method: '', enctype: '', formTarget: ''};
    try { out.name = String(el.name || ''); } catch (e) {}
    try {
        if (tag === 'A') {
            const h = el.href;
            out.href = (h && typeof h === 'object' && 'baseVal' in h)
                ? String(h.baseVal || '') : String(h || '');
            out.target = String(el.target || '');
            out.download = String(
                el.getAttribute ? (el.getAttribute('download')
                                   || '') : '');
            out.ping = String(el.ping || '');
        } else if (tag === 'BUTTON') {
            if ('formAction' in el)
                out.href = String(el.formAction || '');
            out.value = String(el.value || '');
        } else if ('formAction' in el) {
            out.href = String(el.formAction || '');
        }
    } catch (e) {}
    try {
        const f = el.form || null;
        if (f) {
            if (stamp) { f.__chimera_ftok = tok; }
            out.formTok = String(f.__chimera_ftok || '');
            out.formAction = String(f.action || '');
            out.method = String(f.method || '');
            out.enctype = String(f.enctype || '');
            out.formTarget = String(f.target || '');
        }
    } catch (e) {}
    try {
        if ('formMethod' in el && el.formMethod)
            out.method = String(el.formMethod);
        if ('formEnctype' in el && el.formEnctype)
            out.enctype = String(el.formEnctype);
        if ('formTarget' in el && el.formTarget)
            out.formTarget = String(el.formTarget);
    } catch (e) {}
    return out;
}"""

_STAMP_JS = (
    "(el, tok) => {\n"
    "    el.__chimera_tok = tok;\n"
    "    const p = (" + _PURPOSE_FN + ")(el, tok, true);\n"
    "    return {tok: el.__chimera_tok, connected: el.isConnected,\n"
    "            doc: el.ownerDocument ? el.ownerDocument.URL : '',\n"
    "            tag: (el.tagName || '').toLowerCase(),\n"
    "            type: (el.type || '').toLowerCase(),\n"
    "            purpose: p};\n"
    "}")

_VERIFY_JS = (
    "(el, tok) => {\n"
    "    const p = (" + _PURPOSE_FN + ")(el, tok, false);\n"
    "    return {\n"
    "        tok: el.__chimera_tok, connected: el.isConnected,\n"
    "        doc: el.ownerDocument ? el.ownerDocument.URL : '',\n"
    "        tag: (el.tagName || '').toLowerCase(),\n"
    "        type: (el.type || '').toLowerCase(),\n"
    "        purpose: p};\n"
    "}")


def _purpose_json(snap: Mapping[str, Any]) -> str:
    """Canonical purpose string from a stamp/verify snapshot."""
    raw = snap.get("purpose")
    if not isinstance(raw, Mapping):
        raw = {}
    flat = {key: str(raw.get(key) or "")
            for key in _PURPOSE_KEYS}
    return json.dumps(flat, sort_keys=True)


def _purpose_diff(first: str, second: str) -> str:
    """Name the first drifted purpose field (key only, no values)."""
    try:
        old = json.loads(first)
        new = json.loads(second)
    except ValueError:
        return "unreadable"
    if not isinstance(old, dict) or not isinstance(new, dict):
        return "unreadable"
    for key in _PURPOSE_KEYS:
        if old.get(key) != new.get(key):
            return key
    return "unknown"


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
              value: Any = None,
              ttl_s: float = DEFAULT_TTL_S,
              require_visible: bool = True) -> TargetCapability:
    """Inspect a locator and bind one node for one action+value.

    Fails closed: ambiguous (0 or 2+) matches, missing handles,
    hidden nodes (when ``require_visible``), unreadable nodes, and
    missing/mistyped values for fill/select/press all raise
    :class:`TargetError` instead of yielding a capability. The
    value binds as a hash (never the plaintext); ``perform()``
    refuses anything but the identical value.
    """
    if action not in _ACTIONS:
        raise TargetError(f"unauthorized action {action!r}: want one of "
                          f"{', '.join(_ACTIONS)}")
    if action in (FILL, SELECT, PRESS) and value is None:
        raise TargetError(
            f"{action} needs its exact value at authorize time; "
            "refusing an unbound capability")
    if action in (FILL, PRESS) and value is not None \
            and not isinstance(value, str):
        raise TargetError(
            f"{action} value must be a string, got "
            f"{type(value).__name__}")
    if action == CLICK and value is not None:
        raise TargetError(
            f"click takes no value, got {type(value).__name__}")
    try:
        ttl = float(ttl_s)
    except (TypeError, ValueError):
        raise TargetError(
            f"bad capability lifetime {ttl_s!r}") from None
    if not 0 < ttl <= MAX_TTL_S:
        raise TargetError(
            f"capability lifetime {ttl!r} outside (0, {MAX_TTL_S}]s")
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
        expires_at=time.monotonic() + ttl,
        require_visible=require_visible,
        record_call=record_call, target=dict(target),
        value_hash=(None if value is None
                    else _value_digest(value)),
        purpose=_purpose_json(snap))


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
    purpose = _purpose_json(snap)
    if not hmac.compare_digest(cap.purpose, purpose):
        drifted = _purpose_diff(cap.purpose, purpose)
        raise TargetError(
            f"target purpose changed ({drifted} drifted); "
            f"refusing {cap.action}")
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
    if cap.value_hash is not None:
        if value is None or not hmac.compare_digest(
                cap.value_hash, _value_digest(value)):
            raise TargetError(
                f"{action} value differs from the authorized one; "
                "refusing the substitution")
    elif value is not None:
        raise TargetError(
            f"{action} takes no value, got {type(value).__name__}")
    if not _note_consumed(cap.witness, cap.expires_at):
        raise TargetError(
            f"capability for {action} was already used; "
            "re-authorize instead of reusing it")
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
    nothing resolved seconds ago is ever acted on. The value binds
    at authorize time — ``perform()`` refuses any substitution.
    """
    cap = authorize(page, locator, action, value=value, ttl_s=ttl_s,
                    require_visible=require_visible)
    return perform(cap, page, action, value=value,
                   timeout_ms=timeout_ms)
