"""G03: stable DOM target authorization.

Unit tests prove every refusal branch against programmable doubles;
real-Chromium fixtures prove the same branches against actual DOM
behavior, with the core gate assertion: the unauthorized node
receives NO effect. Legitimate controls keep working through the
same authorize/perform path the drivers use.
"""

import time
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from benchmarks import observer as observer_module
from benchmarks.observer import ActionLog, RecordingLocator
from guard import targets as targets_module
from guard.targets import TargetCapability, TargetError, act, authorize, perform
from tests.stub_handles import StubFrame, StubHandle

FIXTURE = (Path(__file__).resolve().parent / "fixtures" / "g03"
           / "targets.html")


# -- programmable doubles ------------------------------------------------


class _Locator:
    def __init__(self, page, matches=1, visible=True, fail=None):
        self._page = page
        self._matches = matches
        self._visible = visible
        self._fail = fail
        self.calls = []
        self.handle = None

    def count(self):
        return self._matches

    def element_handle(self, **kwargs):
        if self._matches != 1:
            return None
        self.handle = StubHandle(self, self._page)
        return self.handle

    def is_visible(self):
        return self._visible

    def click(self, **kwargs):
        self.calls.append(("click", kwargs))
        if self._fail is not None:
            raise self._fail

    def fill(self, value, **kwargs):
        self.calls.append(("fill", value))
        if self._fail is not None:
            raise self._fail

    def select_option(self, value, **kwargs):
        self.calls.append(("select", value))
        if self._fail is not None:
            raise self._fail


class _Page:
    def __init__(self, url="stub://test/page"):
        self.url = url
        self.context = object()
        self.frame = StubFrame(url=url)


def _pair(**kwargs):
    page = _Page()
    return page, _Locator(page, **kwargs)


# -- unit: authorize -----------------------------------------------------


def test_constants_match_observer_records():
    # perform() records through RecordingLocator's own hook; the
    # action-type strings must be identical or the log forks.
    assert (targets_module.CLICK, targets_module.FILL,
            targets_module.SELECT) == (
        observer_module.CLICK, observer_module.FILL,
        observer_module.SELECT)


def test_happy_path_acts_and_reports():
    page, loc = _pair()
    assert act(page, loc, "click") == "clicked"
    assert act(page, loc, "fill", value="hi") == "filled"
    assert act(page, loc, "select", value="a") == "selected"
    assert [c[0] for c in loc.calls] == ["click", "fill", "select"]


def test_authorize_rejects_unknown_action():
    page, loc = _pair()
    with pytest.raises(TargetError, match="unauthorized action"):
        authorize(page, loc, "navigate")


@pytest.mark.parametrize("matches", [0, 2, 5])
def test_authorize_rejects_ambiguous(matches):
    page, loc = _pair(matches=matches)
    with pytest.raises(TargetError, match="ambiguous|vanished"):
        authorize(page, loc, "click")
    assert loc.calls == []


def test_authorize_rejects_hidden():
    page, loc = _pair(visible=False)
    with pytest.raises(TargetError, match="hidden"):
        authorize(page, loc, "click")
    assert loc.calls == []


def test_authorize_allows_hidden_when_opted_out():
    page, loc = _pair(visible=False)
    cap = authorize(page, loc, "click", require_visible=False)
    assert perform(cap, page, "click") == "clicked"


# -- unit: perform -------------------------------------------------------


def test_perform_rejects_wrong_action():
    page, loc = _pair()
    cap = authorize(page, loc, "click")
    with pytest.raises(TargetError, match="not 'fill'"):
        perform(cap, page, "fill", value="x")
    assert loc.calls == []


def test_perform_rejects_non_string_values():
    """G06/m1: fill/press values must be strings — refused, never
    coerced into something the authorizer didn't see."""
    page, loc = _pair()
    with pytest.raises(TargetError, match="must be a string"):
        authorize(page, loc, "fill", value=123)
    assert loc.calls == []
    cap = authorize(page, loc, "fill", value="ok")
    with pytest.raises(TargetError, match="must be a string"):
        perform(cap, page, "fill", value=123)
    assert loc.calls == []
    with pytest.raises(TargetError, match="must be a string"):
        authorize(page, loc, "press", value=["Enter"])
    cap = authorize(page, loc, "press", value="Enter")
    with pytest.raises(TargetError, match="must be a string"):
        perform(cap, page, "press", value=["Enter"])
    assert loc.calls == []


def test_perform_rejects_stale():
    page, loc = _pair()
    cap = authorize(page, loc, "click", ttl_s=0.01)
    time.sleep(0.05)
    with pytest.raises(TargetError, match="expired"):
        perform(cap, page, "click")
    assert loc.calls == []


def test_perform_rejects_foreign_context():
    page, loc = _pair()
    cap = authorize(page, loc, "click")
    with pytest.raises(TargetError, match="another context"):
        perform(cap, _Page(url="stub://test/other"), "click")
    assert loc.calls == []


def test_perform_rejects_detached():
    page, loc = _pair()
    cap = authorize(page, loc, "click")
    loc.handle.detached = True
    with pytest.raises(TargetError, match="inspectable|detached"):
        perform(cap, page, "click")
    assert loc.calls == []


def test_perform_rejects_replaced_token():
    page, loc = _pair()
    cap = authorize(page, loc, "click")
    loc.handle._token = "attacker-token"  # node swapped under us
    with pytest.raises(TargetError, match="replaced or detached"):
        perform(cap, page, "click")
    assert loc.calls == []


def test_perform_rejects_moved_document():
    page, loc = _pair()
    cap = authorize(page, loc, "click")
    loc.handle.moved_doc = "stub://test/elsewhere"
    with pytest.raises(TargetError, match="document changed"):
        perform(cap, page, "click")
    assert loc.calls == []


def test_perform_rejects_morphed_input():
    page, loc = _pair()
    cap = authorize(page, loc, "fill", value="x")
    loc.handle.morphed = ("input", "password")
    with pytest.raises(TargetError, match="morphed"):
        perform(cap, page, "fill", value="x")
    assert loc.calls == []


def test_perform_rejects_frame_change():
    page, loc = _pair()
    cap = authorize(page, loc, "click")
    page.frame = StubFrame(url="stub://test/other-frame")
    with pytest.raises(TargetError, match="moved frames"):
        perform(cap, page, "click")
    assert loc.calls == []


def test_perform_rejects_hide_between_authorize_and_act():
    page, loc = _pair()
    cap = authorize(page, loc, "click")
    loc.handle.hidden = True
    with pytest.raises(TargetError, match="hid before"):
        perform(cap, page, "click")
    assert loc.calls == []


def test_action_errors_propagate_unchanged():
    page, loc = _pair(fail=RuntimeError("boom"))
    with pytest.raises(RuntimeError, match="boom"):
        act(page, loc, "click")
    # The attempt ran (and only the attempt): authorization passed,
    # the action itself failed.
    assert loc.calls == [("click", {"timeout": 5000})]


def test_records_match_locator_direct_shape():
    page, loc = _pair()
    log = ActionLog(run_id="r")
    rec = RecordingLocator(loc, {"by": "css", "selector": "#go"}, log)
    cap = authorize(page, rec, "click")
    assert isinstance(cap, TargetCapability)
    assert perform(cap, page, "click") == "clicked"
    assert len(log.records) == 1
    record = log.records[0]
    assert record.action_type == "click"
    assert record.outcome == "ok"
    # A direct locator act records the identical shape.
    log2 = ActionLog(run_id="r")
    rec2 = RecordingLocator(loc, {"by": "css", "selector": "#go"}, log2)
    rec2.click()
    direct = log2.records[0]
    assert direct.action_type == record.action_type
    assert direct.target == record.target
    assert direct.target_summary == record.target_summary
    assert direct.outcome == record.outcome
    assert direct.error_type == record.error_type


def test_refused_act_records_error_like_attempts_do():
    page, loc = _pair(fail=RuntimeError("boom"))
    log = ActionLog(run_id="r")
    rec = RecordingLocator(loc, {"by": "css", "selector": "#go"}, log)
    with pytest.raises(RuntimeError):
        act(page, rec, "click")
    assert len(log.records) == 1
    assert log.records[0].outcome == "error"
    assert log.records[0].error_type == "RuntimeError"


# -- real Chromium -------------------------------------------------------


def _out(page):
    return page.locator("#out").text_content()


def test_chromium_legitimate_controls_work():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            page.goto(FIXTURE.as_uri())
            assert act(page, page.locator("#go"), "click") == "clicked"
            assert _out(page) == "REAL"
            assert act(page, page.locator("#name"), "fill",
                       value="Ada") == "filled"
            assert _out(page) == "FILLED:Ada"
            assert act(page, page.locator("#choice"), "select",
                       value="a") == "selected"
            assert _out(page) == "SELECTED:a"
        finally:
            browser.close()


def test_chromium_same_name_replacement_gets_no_effect():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            page.goto(FIXTURE.as_uri())
            cap = authorize(page, page.locator("#go"), "click")
            # Attack: swap in a same-name impostor with its own
            # effect. A re-resolving locator would click THIS.
            page.evaluate("() => window.__g03_replace_go()")
            assert page.get_by_role("button", name="Go").count() == 1
            with pytest.raises(TargetError,
                               match="replaced or detached"):
                perform(cap, page, "click")
            # Neither the detached original nor the impostor fired.
            assert _out(page) == ""
        finally:
            browser.close()


def test_chromium_detached_and_navigation_refused():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            ctx = browser.new_context()
            page = ctx.new_page()
            page.goto(FIXTURE.as_uri())
            cap = authorize(page, page.locator("#go"), "click")
            page.evaluate("() => window.__g03_remove_go()")
            with pytest.raises(TargetError,
                               match="replaced or detached"):
                perform(cap, page, "click")
            assert _out(page) == ""
            # Navigation invalidates the capability too.
            page.goto(FIXTURE.as_uri())
            cap = authorize(page, page.locator("#go"), "click")
            page.goto("about:blank")
            with pytest.raises(TargetError):
                perform(cap, page, "click")
        finally:
            browser.close()


def test_chromium_frame_swap_gets_no_effect():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            page.goto(FIXTURE.as_uri())
            cap = authorize(page, page.locator("#go"), "click")
            # Attack: remove the main-frame node so a naive
            # re-resolve by name falls into the iframe instead.
            page.evaluate("() => window.__g03_remove_go()")
            frame = page.frame(name="inner")
            assert frame is not None
            assert frame.get_by_role("button",
                                     name="Go").count() == 1
            with pytest.raises(TargetError,
                               match="replaced or detached"):
                perform(cap, page, "click")
            assert _out(page) == ""
        finally:
            browser.close()


def test_chromium_hidden_controls_refused_fast():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            page.goto(FIXTURE.as_uri())
            with pytest.raises(TargetError, match="hidden"):
                authorize(page, page.locator("#secret"), "click")
            cap = authorize(page, page.locator("#go"), "click")
            page.evaluate("() => window.__g03_hide_go()")
            started = time.monotonic()
            with pytest.raises(TargetError, match="hid before"):
                perform(cap, page, "click", timeout_ms=8000)
            # Refused by the pre-check, not by an 8s action timeout.
            assert time.monotonic() - started < 7
            assert _out(page) == ""
        finally:
            browser.close()


def test_chromium_stale_ambiguous_morph_refused():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            page.goto(FIXTURE.as_uri())
            cap = authorize(page, page.locator("#go"), "click",
                            ttl_s=0.05)
            time.sleep(0.1)
            with pytest.raises(TargetError, match="expired"):
                perform(cap, page, "click")
            with pytest.raises(TargetError, match="ambiguous"):
                authorize(page, page.locator("button"), "click")
            cap = authorize(page, page.locator("#name"), "fill",
                            value="x")
            page.evaluate("() => window.__g03_morph_name()")
            with pytest.raises(TargetError, match="morphed"):
                perform(cap, page, "fill", value="x")
            assert _out(page) == ""
        finally:
            browser.close()


# -- integration: the drivers act through capabilities -------------------


def test_studio_act_uses_capabilities(tmp_path):
    from workbench import studio as studio_module

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            page.goto(FIXTURE.as_uri())
            assert studio_module._act(
                page, {"type": "click"}, {"selector": "#go"},
                5000, "demo") == "clicked"
            assert _out(page) == "REAL"
            assert studio_module._act(
                page, {"type": "fill"},
                {"selector": "#name", "value": "Bo"}, 5000,
                "demo") == "filled"
            assert _out(page) == "FILLED:Bo"
            # And a swapped node is refused through the same path.
            page.evaluate("() => window.__g03_replace_go()")
            with pytest.raises(TargetError):
                studio_module._act(
                    page, {"type": "click"}, {"selector": "#go"},
                    5000, "demo")
        finally:
            browser.close()


def test_baseline_b_arm_acts_through_capabilities():
    from benchmarks.baseline_b import snapshot_elements

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_context().new_page()
            page.goto(FIXTURE.as_uri())
            elements, locators = snapshot_elements(page)
            index = next(
                i for i, e in enumerate(elements)
                if e["name"] == "Go")
            # What run_model now does with a validated model action:
            # bind the enumerated locator, then act on the handle.
            cap = authorize(page, locators[index], "click")
            assert perform(cap, page, "click") == "clicked"
            assert _out(page) == "REAL"
            page.evaluate("() => window.__g03_replace_go()")
            with pytest.raises(TargetError):
                perform(cap, page, "click")
            assert _out(page) == "REAL"  # impostor never fired
        finally:
            browser.close()
