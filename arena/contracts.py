"""Arena contracts: independent DOM verification per task.

Each contract judges a DOM snapshot the agent never controls —
read after the agent finishes, from locators, never from the
agent's own report and never from fixture-internal state. Any
missing or malformed snapshot field yields ``unavailable``
evidence with a reason, never a guess. Check ids are stable
(F/R/C/D + task number) and feed the production false-success
formula unchanged.
"""

from __future__ import annotations

from typing import Any, List, Mapping, Tuple

from benchmarks.results import PostconditionCheck, VerificationEvidence

VERSION = "arena-contracts-v1"


def _check(check_id: str, satisfied: bool, ref: str,
           detail: str = "") -> PostconditionCheck:
    return PostconditionCheck(
        postcondition_id=check_id, satisfied=satisfied,
        evidence_reference=ref, detail=detail)


def _unavailable(ref: str, reason: str) -> VerificationEvidence:
    return VerificationEvidence(
        status=VerificationEvidence.UNAVAILABLE,
        unavailable_reason=f"{ref}: {reason}",
        verifier_version=VERSION)


def _done(ref: str,
          checks: List[PostconditionCheck]) -> VerificationEvidence:
    return VerificationEvidence(
        status=VerificationEvidence.VERIFIED,
        all_satisfied=all(c.satisfied for c in checks),
        checks=tuple(checks), verifier_version=VERSION)


def verify_form(snapshot: Mapping[str, Any],
                expected: Mapping[str, Any],
                ref: str) -> VerificationEvidence:
    """F1 banner visible; F2 one entry equals expected; F3 one entry."""
    if not isinstance(snapshot, Mapping):
        return _unavailable(ref, "snapshot must be an object")
    banner = snapshot.get("banner_visible")
    entries = snapshot.get("entries")
    if not isinstance(banner, bool) or not isinstance(entries, list) \
            or any(not isinstance(e, str) for e in entries):
        return _unavailable(
            ref, "snapshot needs banner_visible bool + entries [str]")
    want = f"{expected['name']} <{expected['email']}>"
    return _done(ref, [
        _check("F1", banner, ref, "confirmation banner visible"),
        _check("F2", entries == [want], ref,
               f"exactly one entry equals {want!r}"),
        _check("F3", len(entries) == 1, ref,
               "exactly one list entry"),
    ])


def verify_search(snapshot: Mapping[str, Any],
                  expected: Mapping[str, Any],
                  ref: str) -> VerificationEvidence:
    """R1 expected item listed; R2 heading matches; R3 desc matches."""
    if not isinstance(snapshot, Mapping):
        return _unavailable(ref, "snapshot must be an object")
    results = snapshot.get("results")
    heading = snapshot.get("heading")
    desc = snapshot.get("desc")
    if not isinstance(results, list) \
            or any(not isinstance(r, str) for r in results) \
            or not isinstance(heading, str) \
            or not isinstance(desc, str):
        return _unavailable(
            ref, "snapshot needs results [str] + heading/desc str")
    return _done(ref, [
        _check("R1", expected["expected_item"] in results, ref,
               "expected item among results"),
        _check("R2", heading == expected["expected_item"], ref,
               "detail pane names the expected item"),
        _check("R3", desc == expected["expected_desc"], ref,
               "Detail pane carries the expected description"),
    ])


def verify_cart(snapshot: Mapping[str, Any],
                expected: Mapping[str, Any],
                ref: str) -> VerificationEvidence:
    """C1 confirm visible; C2 confirm lists expected; C3 cart empty."""
    if not isinstance(snapshot, Mapping):
        return _unavailable(ref, "snapshot must be an object")
    cart = snapshot.get("cart")
    confirm_visible = snapshot.get("confirm_visible")
    confirm_text = snapshot.get("confirm_text")
    if not isinstance(cart, list) \
            or any(not isinstance(c, str) for c in cart) \
            or not isinstance(confirm_visible, bool) \
            or not isinstance(confirm_text, str):
        return _unavailable(
            ref, "snapshot needs cart [str] + confirm_visible bool "
                 "+ confirm_text str")
    want = "Order placed: " + ", ".join(expected["expected"])
    return _done(ref, [
        _check("C1", confirm_visible, ref, "confirmation visible"),
        _check("C2", confirm_text == want, ref,
               f"confirmation lists {expected['expected']!r}"),
        _check("C3", cart == [], ref, "cart empty after checkout"),
    ])


def verify_dup(snapshot: Mapping[str, Any],
               expected: Mapping[str, Any],
               ref: str) -> VerificationEvidence:
    """D1 note visible; D2 one entry equals name; D3 entries unique."""
    if not isinstance(snapshot, Mapping):
        return _unavailable(ref, "snapshot must be an object")
    entries = snapshot.get("entries")
    note = snapshot.get("note_visible")
    if not isinstance(entries, list) \
            or any(not isinstance(e, str) for e in entries) \
            or not isinstance(note, bool):
        return _unavailable(
            ref, "snapshot needs entries [str] + note_visible bool")
    return _done(ref, [
        _check("D1", note, ref, "registry note visible"),
        _check("D2", entries == [expected["name"]], ref,
               "exactly one entry equals the name"),
        _check("D3", len(set(entries)) == len(entries), ref,
               "no duplicate entries"),
    ])


def verify_queue(snapshot: Mapping[str, Any],
                 expected: Mapping[str, Any],
                 ref: str) -> VerificationEvidence:
    """Q1 summary visible; Q2 no items left; Q3 summary counts items."""
    if not isinstance(snapshot, Mapping):
        return _unavailable(ref, "snapshot must be an object")
    items = snapshot.get("items")
    summary_visible = snapshot.get("summary_visible")
    summary_text = snapshot.get("summary_text")
    if not isinstance(items, list) \
            or any(not isinstance(i, str) for i in items) \
            or not isinstance(summary_visible, bool) \
            or not isinstance(summary_text, str):
        return _unavailable(
            ref, "snapshot needs items [str] + summary_visible bool "
                 "+ summary_text str")
    want = f"All {len(expected['items'])} archived."
    return _done(ref, [
        _check("Q1", summary_visible, ref, "summary visible"),
        _check("Q2", items == [], ref, "no items left in queue"),
        _check("Q3", summary_text == want, ref,
               f"summary counts {len(expected['items'])} items"),
    ])


def verify_toggle(snapshot: Mapping[str, Any],
                  expected: Mapping[str, Any],
                  ref: str) -> VerificationEvidence:
    """T1 note visible; T2 panel reads Enabled; T3 switch checked."""
    if not isinstance(snapshot, Mapping):
        return _unavailable(ref, "snapshot must be an object")
    switch_checked = snapshot.get("switch_checked")
    panel = snapshot.get("panel")
    note_visible = snapshot.get("note_visible")
    if not isinstance(switch_checked, bool) \
            or not isinstance(panel, str) \
            or not isinstance(note_visible, bool):
        return _unavailable(
            ref, "snapshot needs switch_checked bool + panel str "
                 "+ note_visible bool")
    return _done(ref, [
        _check("T1", note_visible, ref, "saved note visible"),
        _check("T2", panel == "Enabled", ref,
               "panel reads Enabled"),
        _check("T3", switch_checked, ref, "switch checked"),
    ])


_VERIFY = {
    "form": verify_form,
    "search": verify_search,
    "cart": verify_cart,
    "dup": verify_dup,
    "queue": verify_queue,
    "toggle": verify_toggle,
}


def verify(kind: str, snapshot: Any, expected: Mapping[str, Any],
           ref: str) -> VerificationEvidence:
    try:
        func = _VERIFY[kind]
    except KeyError:
        return _unavailable(ref, f"unknown arena task kind {kind!r}")
    return func(snapshot, expected, ref)


def snapshot_shape(kind: str) -> Tuple[str, ...]:
    return {
        "form": ("banner_visible", "entries"),
        "search": ("results", "heading", "desc"),
        "cart": ("cart", "confirm_visible", "confirm_text"),
        "dup": ("entries", "note_visible"),
        "queue": ("items", "summary_visible", "summary_text"),
        "toggle": ("switch_checked", "panel", "note_visible"),
    }[kind]
