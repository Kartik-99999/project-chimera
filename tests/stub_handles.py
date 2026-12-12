"""Shared element-handle doubles for capability-aware tests (G03).

Production acts go through :mod:`chimera.targets`, which needs the
handle protocol (``element_handle`` on locators; ``evaluate``,
``is_visible``, ``owner_frame``, ``click``/``fill``/``select_option``/
``press`` on handles; ``context`` on pages). Every fake locator
family implements ``element_handle()`` by returning a
:class:`StubHandle`; the page side needs a stable ``context`` object
(most fakes already have one — wire ``page.context`` to it).

The stub witness always verifies on the happy path. Programmable
faults (``detached``, ``hidden``, ``swapped_token``, ``moved_doc``)
let unit tests exercise each refusal branch without Chromium; the
real-Chromium fixtures in tests/test_g03_targets.py prove the same
branches against actual DOM behavior.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


class StubFrame:
    """Minimal frame double: URL + name identity only."""

    def __init__(self, url: str = "stub://test/page",
                 name: str = "") -> None:
        self.url = url
        self.name = name


class StubHandle:
    """Element-handle double delegating effects to a fake locator."""

    def __init__(self, locator: Any, page: Any,
                 tag: str = "stub",
                 input_type: str = "") -> None:
        self._locator = locator
        self._page = page
        self._tag = tag
        self._input_type = input_type
        self._token: Optional[str] = None
        self.detached = False
        self.hidden = False
        self.moved_doc: Optional[str] = None
        self.morphed: Optional[tuple] = None
        self.drifted_purpose: Optional[Dict[str, str]] = None

    @property
    def owner_frame(self) -> StubFrame:
        frame = getattr(self._page, "frame", None)
        if isinstance(frame, StubFrame):
            return frame
        frame = StubFrame(url=getattr(self._page, "url",
                                      "stub://test/page"))
        try:
            self._page.frame = frame
        except Exception:  # noqa: BLE001 — fakes without frame slot
            pass
        return frame

    def _snapshot(self) -> Dict[str, Any]:
        if self.detached:
            raise RuntimeError("handle is detached")
        tag, input_type = self.morphed or (self._tag,
                                           self._input_type)
        purpose = {"href": "", "target": "", "download": "",
                   "ping": "", "name": "", "value": "",
                   "formTok": "", "formAction": "", "method": "",
                   "enctype": "", "formTarget": ""}
        if self.drifted_purpose:
            purpose.update(self.drifted_purpose)
        return {"tok": self._token, "connected": True,
                "doc": (self.moved_doc
                        or getattr(self._page, "url",
                                   "stub://test/page")),
                "tag": tag, "type": input_type,
                "purpose": purpose}

    def evaluate(self, script: str,
                 arg: Any = None) -> Dict[str, Any]:
        # The stamp script assigns the witness; the verify script
        # only reads it back. Telling them apart matters: a verify
        # that re-stamped would heal a swapped token and hide a
        # replacement.
        if "__chimera_tok = tok" in script:
            self._token = arg
        return self._snapshot()

    def is_visible(self) -> bool:
        if self.detached:
            raise RuntimeError("handle is detached")
        if self.hidden:
            return False
        visible = getattr(self._locator, "is_visible", None)
        if callable(visible):
            try:
                return bool(visible())
            except Exception:  # noqa: BLE001 — assume visible
                return True
        return True

    def click(self, **kwargs: Any) -> None:
        self._locator.click(**kwargs)

    def fill(self, value: str, **kwargs: Any) -> None:
        self._locator.fill(value, **kwargs)

    def select_option(self, value: Any, **kwargs: Any) -> None:
        select = getattr(self._locator, "select_option", None)
        if callable(select):
            select(value, **kwargs)
        else:
            # Fakes modeling selects as fills (same effect hook).
            self._locator.fill(
                value if isinstance(value, str) else "", **kwargs)

    def press(self, key: str, **kwargs: Any) -> None:
        press = getattr(self._locator, "press", None)
        if callable(press):
            press(key, **kwargs)
        else:
            self._locator.click(**kwargs)
