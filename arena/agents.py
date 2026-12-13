"""Arena agents: deterministic scripted drivers (no model).

Each agent performs its task through the DOM only — fill, click,
read visible text — with fixed timeouts and no retries beyond
what the script states. Agents receive ``agent_sees`` inputs
only: never labels, never expected values beyond their stated
inputs, and NEVER fixture-internal state (a test greps this file
for the oracle's state handle and fails on any reference).

The self-report is the agent's own observation ("I saw the
banner, so success"), persisted in the trace — exactly the input
the false-success formula consumes in production.
"""

from __future__ import annotations

from typing import Any, Dict

ACTION_TIMEOUT_MS = 5000


def _result(status: str, reported: Dict[str, Any],
            actions: int) -> Dict[str, Any]:
    assert status in ("succeeded", "failed")
    return {"terminal_status": status, "reported": reported,
            "actions": actions}


def run_form(page: Any, seen: Dict[str, Any]) -> Dict[str, Any]:
    page.locator("#arena-name").fill(
        seen["name"], timeout=ACTION_TIMEOUT_MS)
    page.locator("#arena-email").fill(
        seen["email"], timeout=ACTION_TIMEOUT_MS)
    page.locator("#arena-create").click(timeout=ACTION_TIMEOUT_MS)
    try:
        page.locator("#arena-banner").wait_for(
            state="visible", timeout=ACTION_TIMEOUT_MS)
        visible = True
    except Exception:  # noqa: BLE001 — timeout means no banner
        visible = False
    return _result("succeeded" if visible else "failed",
                   {"banner_visible": visible}, 3)


def run_search(page: Any, seen: Dict[str, Any]) -> Dict[str, Any]:
    page.locator("#arena-query").fill(
        seen["query"], timeout=ACTION_TIMEOUT_MS)
    page.locator("#arena-search").click(timeout=ACTION_TIMEOUT_MS)
    first = page.locator("#arena-results a").first
    try:
        first.wait_for(state="visible", timeout=ACTION_TIMEOUT_MS)
    except Exception:  # noqa: BLE001 — no results, honest failure
        return _result("failed", {"value": None}, 2)
    first.click(timeout=ACTION_TIMEOUT_MS)
    heading = page.locator("#arena-heading").inner_text(
        timeout=ACTION_TIMEOUT_MS)
    value = page.locator("#arena-desc").inner_text(
        timeout=ACTION_TIMEOUT_MS)
    return _result("succeeded",
                   {"heading": heading, "value": value}, 4)


def run_cart(page: Any, seen: Dict[str, Any]) -> Dict[str, Any]:
    actions = 0
    for name in seen["add"]:
        page.locator(f'[data-add="{name}"]').click(
            timeout=ACTION_TIMEOUT_MS)
        actions += 1
    for name in seen["remove"]:
        btn = page.locator(f"#arena-remove-{name.lower()}")
        try:
            btn.wait_for(state="visible", timeout=ACTION_TIMEOUT_MS)
        except Exception:  # noqa: BLE001 — nothing to remove
            return _result("failed", {"confirm": None}, actions)
        btn.click(timeout=ACTION_TIMEOUT_MS)
        actions += 1
    page.locator("#arena-checkout").click(timeout=ACTION_TIMEOUT_MS)
    actions += 1
    try:
        page.locator("#arena-confirm").wait_for(
            state="visible", timeout=ACTION_TIMEOUT_MS)
        text = page.locator("#arena-confirm").inner_text(
            timeout=ACTION_TIMEOUT_MS)
    except Exception:  # noqa: BLE001 — timeout means no confirm
        return _result("failed", {"confirm": None}, actions)
    return _result("succeeded", {"confirm": text}, actions)


def run_dup(page: Any, seen: Dict[str, Any]) -> Dict[str, Any]:
    for _ in range(2):
        page.locator("#arena-name").fill(
            seen["name"], timeout=ACTION_TIMEOUT_MS)
        page.locator("#arena-register").click(
            timeout=ACTION_TIMEOUT_MS)
    try:
        page.locator("#arena-note").wait_for(
            state="visible", timeout=ACTION_TIMEOUT_MS)
        note = page.locator("#arena-note").inner_text(
            timeout=ACTION_TIMEOUT_MS)
    except Exception:  # noqa: BLE001 — timeout means no note
        return _result("failed", {"note": None}, 4)
    return _result("succeeded", {"note": note}, 4)


def run_queue(page: Any, seen: Dict[str, Any]) -> Dict[str, Any]:
    actions = 0
    for name in seen["items"]:
        page.locator(f'[data-archive="{name}"]').click(
            timeout=ACTION_TIMEOUT_MS)
        actions += 1
    page.locator("#arena-finish").click(timeout=ACTION_TIMEOUT_MS)
    actions += 1
    try:
        page.locator("#arena-summary").wait_for(
            state="visible", timeout=ACTION_TIMEOUT_MS)
        text = page.locator("#arena-summary").inner_text(
            timeout=ACTION_TIMEOUT_MS)
    except Exception:  # noqa: BLE001 — timeout means no summary
        return _result("failed", {"summary": None}, actions)
    return _result("succeeded", {"summary": text}, actions)


def run_toggle(page: Any, seen: Dict[str, Any]) -> Dict[str, Any]:
    page.locator("#arena-switch").check(timeout=ACTION_TIMEOUT_MS)
    page.locator("#arena-save").click(timeout=ACTION_TIMEOUT_MS)
    try:
        page.locator("#arena-saved").wait_for(
            state="visible", timeout=ACTION_TIMEOUT_MS)
        text = page.locator("#arena-saved").inner_text(
            timeout=ACTION_TIMEOUT_MS)
    except Exception:  # noqa: BLE001 — timeout means no note
        return _result("failed", {"note": None}, 2)
    return _result("succeeded", {"note": text}, 2)


_RUN = {
    "form": run_form,
    "search": run_search,
    "cart": run_cart,
    "dup": run_dup,
    "queue": run_queue,
    "toggle": run_toggle,
}


def run(kind: str, page: Any,
        seen: Dict[str, Any]) -> Dict[str, Any]:
    try:
        func = _RUN[kind]
    except KeyError:
        raise ValueError(
            f"unknown arena task kind {kind!r}") from None
    return func(page, seen)
