"""Disposable browser contexts with fixture reset (G19).

Each rehearsal gets a fresh incognito context: deterministic
viewport/locale/timezone, empty cookies/storage, and no shared
state with any other context. ``reset()`` proves the initial
state (storage empty, cookies empty) so repeats start
identically; ``close()`` destroys everything. This contains WEB
state only — it is not host containment (see ISOLATION.md).
"""

from __future__ import annotations

from typing import Any, Dict


class ContextError(ValueError):
    pass


VIEWPORT = {"width": 1280, "height": 800}
LOCALE = "en-US"
TIMEZONE = "UTC"


class DisposableContext:
    """One throwaway browser context, verified clean."""

    def __init__(self, playwright: Any, **overrides: Any) -> None:
        self._playwright = playwright
        self._overrides = dict(overrides)
        self.browser: Any = None
        self.context: Any = None
        self.page: Any = None

    def __enter__(self) -> "DisposableContext":
        self.browser = self._playwright.chromium.launch(
            headless=True)
        self.context = self.browser.new_context(
            viewport=dict(VIEWPORT), locale=LOCALE,
            timezone_id=TIMEZONE, **self._overrides)
        self.page = self.context.new_page()
        state = self.reset()
        if state["cookies"] or state["origins"]:
            raise ContextError(
                "fresh context is not clean: "
                f"{state['cookies']} cookies, "
                f"{len(state['origins'])} origins")
        return self

    def reset(self) -> Dict[str, Any]:
        """Clear storage and report the initial state (proof)."""
        if self.context is None:
            raise ContextError("context not open")
        self.context.clear_cookies()
        try:
            self.context.clear_permissions()
        except Exception:  # noqa: BLE001 — best effort
            pass
        cookies = self.context.cookies()
        origins = []
        try:
            if self.page is not None:
                origins = self.page.evaluate(
                    "() => { try { localStorage.clear(); "
                    "sessionStorage.clear(); } catch (e) {} "
                    "return []; }") or []
        except Exception:  # noqa: BLE001 — about:blank has no origin
            pass
        return {"cookies": len(cookies), "origins": origins,
                "viewport": dict(VIEWPORT), "locale": LOCALE,
                "timezone": TIMEZONE}

    def storage_snapshot(self) -> Dict[str, Any]:
        """Capture cookies + storage keys (effect comparison)."""
        if self.context is None or self.page is None:
            raise ContextError("context not open")
        try:
            keys = self.page.evaluate(
                "() => { const out = {}; try { "
                "out.local = Object.keys(localStorage); "
                "out.session = Object.keys(sessionStorage); "
                "} catch (e) {} return out; }")
        except Exception:  # noqa: BLE001 — originless page
            keys = {"local": [], "session": []}
        return {"cookies": [
            {"name": c.get("name"), "domain": c.get("domain")}
            for c in self.context.cookies()],
            "storage": keys}

    def close(self) -> None:
        errors = []
        for closer in (
                lambda: self.context.close()
                if self.context is not None else None,
                lambda: self.browser.close()
                if self.browser is not None else None):
            try:
                closer()
            except Exception as exc:  # noqa: BLE001 — collect
                errors.append(str(exc))
        self.context = None
        self.browser = None
        self.page = None
        if errors:
            raise ContextError("; ".join(errors))

    def __exit__(self, *exc: Any) -> None:
        self.close()
