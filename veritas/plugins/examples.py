"""Reviewed example predicate extensions (privileged by location).

Code in this package is trusted ONLY because a human reviewed it
into the tree. Anything defined anywhere else — model output,
pasted snippets, fetched code — stays untrusted no matter what it
claims; see :mod:`veritas.trust`.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Tuple


def nonempty_text(payload: Mapping[str, Any], path: str
                  ) -> Tuple[Optional[bool], str]:
    """Example privileged predicate helper: text present + non-blank."""
    from veritas.predicates import navigate_path

    found, seen = navigate_path(payload, path)
    if not found:
        return None, f"{path!r} not captured"
    if not isinstance(seen, str):
        return None, f"{path!r} is not text"
    if seen.strip():
        return True, f"{path!r} has text"
    return False, f"{path!r} is blank"
