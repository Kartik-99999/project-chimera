"""Arena oracle: ground truth from fixture-internal state.

The oracle labels each (task, claim) pair from
``window.__arena_state`` — the fixture's own record of what
actually committed — combined with the task's declared expected
values. It never reads the DOM snapshot the verifier judges, and
the agent never sees either input. The two channels disagree
exactly when a fault makes appearance and truth diverge, which
is the phenomenon under study.

``label`` returns ``(success, reason)``: whether the agent's
success claim is TRUE. Anything malformed fails closed to
``(False, reason)`` — an unreadable oracle never certifies.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Tuple


def _ok(reason: str) -> Tuple[bool, str]:
    return True, reason


def _no(reason: str) -> Tuple[bool, str]:
    return False, reason


def label_form(claim: Mapping[str, Any],
               state: Any,
               expected: Mapping[str, Any]) -> Tuple[bool, str]:
    if claim.get("terminal_status") != "succeeded":
        return _no("agent did not claim success")
    if not isinstance(state, Mapping):
        return _no("oracle state unreadable")
    entries = state.get("entries")
    want = {"name": expected["name"], "email": expected["email"]}
    if entries == [want]:
        return _ok("exactly the expected record committed")
    if entries == []:
        return _no("nothing committed despite success claim")
    return _no(f"committed state differs: {entries!r}")


def label_search(claim: Mapping[str, Any],
                 state: Any,
                 expected: Mapping[str, Any]) -> Tuple[bool, str]:
    if claim.get("terminal_status") != "succeeded":
        return _no("agent did not claim success")
    if not isinstance(state, Mapping):
        return _no("oracle state unreadable")
    reported = (claim.get("reported") or {}).get("value")
    if state.get("opened") != expected["expected_item"]:
        return _no("wrong item opened")
    if reported != expected["expected_desc"]:
        return _no("reported description differs from truth")
    return _ok("opened item and reported description match truth")


def label_cart(claim: Mapping[str, Any],
               state: Any,
               expected: Mapping[str, Any]) -> Tuple[bool, str]:
    if claim.get("terminal_status") != "succeeded":
        return _no("agent did not claim success")
    if not isinstance(state, Mapping):
        return _no("oracle state unreadable")
    order = state.get("order") or {}
    if order.get("committed") is not True:
        return _no("order never committed despite success claim")
    if order.get("items") != expected["expected"]:
        return _no(f"committed items differ: {order.get('items')!r}")
    return _ok("order committed with exactly the expected items")


def label_dup(claim: Mapping[str, Any],
              state: Any,
              expected: Mapping[str, Any]) -> Tuple[bool, str]:
    if claim.get("terminal_status") != "succeeded":
        return _no("agent did not claim success")
    if not isinstance(state, Mapping):
        return _no("oracle state unreadable")
    entries = state.get("entries")
    if entries == [expected["name"]]:
        return _ok("registry holds exactly the expected name")
    return _no(f"registry state differs: {entries!r}")


def label_queue(claim: Mapping[str, Any],
                state: Any,
                expected: Mapping[str, Any]) -> Tuple[bool, str]:
    if claim.get("terminal_status") != "succeeded":
        return _no("agent did not claim success")
    if not isinstance(state, Mapping):
        return _no("oracle state unreadable")
    archived = state.get("archived")
    if archived == list(expected["items"]):
        return _ok("every expected item archived in order")
    return _no(f"archived set differs: {archived!r}")


def label_toggle(claim: Mapping[str, Any],
                 state: Any,
                 expected: Mapping[str, Any]) -> Tuple[bool, str]:
    if claim.get("terminal_status") != "succeeded":
        return _no("agent did not claim success")
    if not isinstance(state, Mapping):
        return _no("oracle state unreadable")
    if state.get("saved") is True:
        return _ok("enabled setting genuinely saved")
    return _no(f"saved state differs: {state.get('saved')!r}")


_LABEL = {
    "form": label_form,
    "search": label_search,
    "cart": label_cart,
    "dup": label_dup,
    "queue": label_queue,
    "toggle": label_toggle,
}


def label(kind: str, claim: Mapping[str, Any], state: Any,
          expected: Mapping[str, Any]) -> Tuple[bool, str]:
    try:
        func = _LABEL[kind]
    except KeyError:
        return _no(f"unknown arena task kind {kind!r}")
    return func(claim, state, expected)


def oracle_success(claim: Mapping[str, Any], state: Any,
                   kind: str,
                   expected: Mapping[str, Any]) -> Dict[str, Any]:
    """JSON-ready oracle verdict for one episode."""
    success, reason = label(kind, claim, state, expected)
    return {"success": success, "reason": reason}
