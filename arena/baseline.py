"""Arena baseline arm: naive single-signal success rules (G10).

The baseline judges the SAME DOM snapshot the verifier judges but
applies a deliberately naive rule per task kind: trust one success
signal and cross-check nothing. Faults that leave a DOM-visible
inconsistency fool the baseline exactly when they fool a naive
reader, while the verifier's cross-checks catch them — the gap
between the arms measures what independent verification adds over
naive observation reading.

Rules (frozen by the G10 preregistration):
- form: success iff the confirmation banner is visible.
- search: success iff the detail heading names any selected item.
- cart: success iff the confirmation is visible.
- dup: success iff the registry note is visible.
- queue: success iff the summary is visible.
- toggle: success iff the saved note is visible.

The baseline abstains (``None``) exactly when its one signal is
missing or mistyped — the same fail-closed shape as the verifier's
``unavailable``, reported as per-arm coverage. It never reads the
agent report, the oracle state, or expected values.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Tuple


def _signal(snapshot: Any, field: str) -> Tuple[bool, Optional[bool]]:
    """Return (usable, value): usable False means abstain."""
    if not isinstance(snapshot, Mapping):
        return False, None
    value = snapshot.get(field)
    if not isinstance(value, bool):
        return False, None
    return True, value


def judge_search(snapshot: Any) -> Optional[bool]:
    if not isinstance(snapshot, Mapping):
        return None
    heading = snapshot.get("heading")
    if not isinstance(heading, str):
        return None
    return heading != "" and heading != "No selection"


def judge(kind: str, snapshot: Any) -> Optional[bool]:
    """Naive success judgment, or None when the signal is unusable."""
    if kind == "search":
        return judge_search(snapshot)
    field = {
        "form": "banner_visible",
        "cart": "confirm_visible",
        "dup": "note_visible",
        "queue": "summary_visible",
        "toggle": "note_visible",
    }.get(kind)
    if field is None:
        return None
    usable, value = _signal(snapshot, field)
    if not usable:
        return None
    return value
