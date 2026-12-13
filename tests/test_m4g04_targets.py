"""M4-G04 battery: single-use, value binding, purpose binding.

Adversarial browser proofs against real Chromium (local file page,
no network): a capability acts at most once, only with the exact
authorized value, and only while the node's purpose (link href,
button/form action) is unchanged. Positive controls prove exact
values still work for fill/click/select/press.
"""

import pytest
from playwright.sync_api import sync_playwright

from guard.targets import TargetError, act, authorize, perform

PAGE = """<html><body>
<form id="f" action="/submit-here" method="post">
  <input id="name" type="text" value="">
  <input id="pw" type="password" value="">
  <button id="go" type="submit">Go</button>
  <a id="link" href="/safe-target">safe</a>
  <a id="ext" href="/x" target="_self">e</a>
  <select id="pick"><option value="a">A</option>
    <option value="b">B</option></select>
  <button id="counter" type="button"
    onclick="window.__clicks=(window.__clicks||0)+1">Count</button>
</form>
<form id="f2" action="/submit-here" method="post"></form>
<svg><a id="svglink" href="/svg-safe"><text>x</text></a></svg>
</body></html>
"""


@pytest.fixture()
def page(tmp_path):
    target = tmp_path / "g04.html"
    target.write_text(PAGE, encoding="utf-8")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context()
        pg = context.new_page()
        pg.goto(target.as_uri())
        try:
            yield pg
        finally:
            context.close()
            browser.close()


def test_double_perform_refused_and_acted_once(page):
    cap = authorize(page, page.locator("#counter"), "click")
    assert perform(cap, page, "click") == "clicked"
    with pytest.raises(TargetError, match="already used"):
        perform(cap, page, "click")
    assert page.evaluate("() => window.__clicks") == 1


def test_value_substitution_refused(page):
    cap = authorize(page, page.locator("#name"), "fill",
                    value="good")
    with pytest.raises(TargetError, match="differs"):
        perform(cap, page, "fill", value="evil")
    assert page.input_value("#name") == ""
    # Refusals don't consume (no act, no burn): the same cap works
    # with the authorized value. Re-authorizing works too.
    assert perform(cap, page, "fill", value="good") == "filled"
    assert page.input_value("#name") == "good"


def test_value_required_at_authorize_time(page):
    with pytest.raises(TargetError, match="exact value"):
        authorize(page, page.locator("#name"), "fill")
    with pytest.raises(TargetError, match="exact value"):
        authorize(page, page.locator("#pick"), "select")
    with pytest.raises(TargetError, match="exact value"):
        authorize(page, page.locator("#name"), "press")
    with pytest.raises(TargetError, match="takes no value"):
        authorize(page, page.locator("#go"), "click", value="x")


def test_value_plaintext_never_stored(page):
    cap = authorize(page, page.locator("#pw"), "fill",
                    value="s3cret-pw")
    assert "s3cret-pw" not in repr(cap)
    assert cap.value_hash is not None and len(cap.value_hash) == 64
    assert perform(cap, page, "fill", value="s3cret-pw") == "filled"
    assert page.input_value("#pw") == "s3cret-pw"


def test_href_mutation_refused(page):
    cap = authorize(page, page.locator("#link"), "click")
    assert "safe-target" in cap.purpose, cap.purpose
    page.evaluate("() => { document.querySelector('#link').href = "
                  "'/evil-target'; }")
    with pytest.raises(TargetError, match=r"purpose changed \(href"):
        perform(cap, page, "click")
    assert page.url.endswith("g04.html")  # no navigation happened


def test_form_action_mutation_refused(page):
    cap = authorize(page, page.locator("#go"), "click")
    assert "submit-here" in cap.purpose, cap.purpose
    page.evaluate("() => { document.querySelector('#f').action = "
                  "'/evil-submit'; }")
    with pytest.raises(TargetError, match=r"purpose changed \(formAction"):
        perform(cap, page, "click")


def test_select_value_binds_and_substitution_refused(page):
    cap = authorize(page, page.locator("#pick"), "select",
                    value="a")
    with pytest.raises(TargetError, match="differs"):
        perform(cap, page, "select", value="b")
    assert act(page, page.locator("#pick"), "select",
               value="b") == "selected"
    assert page.eval_on_selector("#pick", "el => el.value") == "b"


def test_press_exact_key_and_expiry(page):
    # Tab (Enter would submit the form and navigate away).
    assert act(page, page.locator("#name"), "press",
               value="Tab") == "pressed"
    cap = authorize(page, page.locator("#name"), "press",
                    value="Tab", ttl_s=0.01)
    import time as time_module

    time_module.sleep(0.05)
    with pytest.raises(TargetError, match="expired"):
        perform(cap, page, "press", value="Tab")


def test_select_type_confusion_refused(page):
    """Finding 1: '["b"]' (str) and ["b"] (list) never collide."""
    cap = authorize(page, page.locator("#pick"), "select",
                    value='["b"]')
    with pytest.raises(TargetError, match="differs"):
        perform(cap, page, "select", value=["b"])
    cap = authorize(page, page.locator("#pick"), "select",
                    value=["a"])
    with pytest.raises(TargetError, match="differs"):
        perform(cap, page, "select", value='["a"]')


def test_form_identity_move_refused(page):
    """Finding 2: same-action form moves still refuse (formTok)."""
    cap = authorize(page, page.locator("#go"), "click")
    page.evaluate("() => { document.querySelector('#f2')"
                  ".appendChild(document.querySelector('#go')); }")
    with pytest.raises(TargetError, match=r"purpose changed \(formTok"):
        perform(cap, page, "click")


def test_form_method_mutation_refused(page):
    """Finding 3: POST->GET flips refuse."""
    cap = authorize(page, page.locator("#go"), "click")
    assert '"method": "post"' in cap.purpose, cap.purpose
    page.evaluate("() => { document.querySelector('#f').method = "
                  "'get'; }")
    with pytest.raises(TargetError,
                       match=r"purpose changed \(method"):
        perform(cap, page, "click")


def test_field_name_mutation_refused(page):
    """Finding 4: nickname->is_admin renames refuse."""
    cap = authorize(page, page.locator("#name"), "fill",
                    value="x")
    page.evaluate("() => { document.querySelector('#name').name = "
                  "'is_admin'; }")
    with pytest.raises(TargetError, match=r"purpose changed \(name"):
        perform(cap, page, "fill", value="x")


def test_anchor_exfil_attrs_refused(page):
    """Finding 6: target/download/ping flips refuse."""
    cap = authorize(page, page.locator("#ext"), "click")
    page.evaluate("() => { const a = document.querySelector('#ext');"
                  " a.target = '_blank'; a.ping = '/ping';"
                  " a.setAttribute('download', 'x'); }")
    with pytest.raises(TargetError, match="purpose changed"):
        perform(cap, page, "click")


def test_svg_link_href_bound(page):
    """Finding 7: lowercase-tag SVG links bind like HTML ones."""
    cap = authorize(page, page.locator("#svglink"), "click")
    assert "svg-safe" in cap.purpose, cap.purpose
    page.evaluate("() => { document.querySelector('#svglink')"
                  ".setAttribute('href', '/svg-evil'); }")
    with pytest.raises(TargetError, match="purpose changed"):
        perform(cap, page, "click")


def test_button_formaction_override_refused(page):
    cap = authorize(page, page.locator("#go"), "click")
    page.evaluate("() => { document.querySelector('#go').formAction"
                  " = '/evil-btn'; }")
    with pytest.raises(TargetError, match="purpose changed"):
        perform(cap, page, "click")


def test_ttl_ceiling_refused(page):
    """Finding 5: absurd lifetimes fail closed at authorize."""
    for bad in (0, -1, 3600, "x", None):
        with pytest.raises(TargetError, match="lifetime|exact value"):
            authorize(page, page.locator("#go"), "click",
                      ttl_s=bad)


def test_registry_saturation_fails_closed(monkeypatch):
    """Finding 5: a full-of-live registry refuses, never evicts."""
    from tests.test_g03_targets import _pair
    import guard.targets as targets_module

    monkeypatch.setattr(targets_module, "_CONSUMED_CAP", 2)
    targets_module._CONSUMED.clear()
    one, two, three = _pair(), _pair(), _pair()
    c1 = authorize(one[0], one[1], "click")
    c2 = authorize(two[0], two[1], "click")
    assert perform(c1, one[0], "click") == "clicked"
    assert perform(c2, two[0], "click") == "clicked"
    c3 = authorize(three[0], three[1], "click")
    with pytest.raises(TargetError, match="saturated"):
        perform(c3, three[0], "click")
    # No silent reuse: the saturated cap never acted.
    assert three[1].calls == []
    targets_module._CONSUMED.clear()


def test_purpose_drift_unit_shape():
    """Stub-level purpose drift (no browser)."""
    from tests.test_g03_targets import _pair

    page, loc = _pair()
    cap = authorize(page, loc, "click")
    loc.handle.drifted_purpose = {"href": "/evil"}
    with pytest.raises(TargetError, match=r"purpose changed \(href"):
        perform(cap, page, "click")
    assert loc.calls == []


def test_no_locator_direct_acts_in_production():
    """Finding 9 tripwire: shipped code never acts locator-direct.

    Consequential page acts must flow through guard.targets (bound
    handles), never ``page.fill/page.click/...``. The only
    exceptions are the RecordingPage wrappers themselves (no
    callers; tests pin their recording) — anything else fails.
    """
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    shipped = ("chimera", "adapters", "benchmarks", "workbench",
               "veritas", "guard", "nexus", "tools", "mcp",
               "sandbox", "recovery", "arena", "lab")
    pattern = re.compile(
        r"\b(page|wrapped|pg)\.(fill|click|dblclick|check|uncheck"
        r"|tap|press|type|select_option|set_input_files"
        r"|dispatch_event)\(")
    offenders = []
    for pkg in shipped:
        for path in sorted((root / pkg).rglob("*.py")):
            if path.name == "observer.py":
                continue  # the (callerless) wrappers live here
            for lineno, line in enumerate(
                    path.read_text(encoding="utf-8").splitlines(),
                    1):
                if pattern.search(line):
                    offenders.append(f"{path.relative_to(root)}:"
                                     f"{lineno}:{line.strip()}")
    assert offenders == [], offenders


def test_browser_tools_route_through_guard(page):
    """H2: ambiguous tool targets fail via Guard, not Playwright."""
    import sys

    sys.path.insert(0, ".")
    from tools import browser as browser_module
    from tools import tools as tools_module
    from tools.tools import ToolContext
    from guard import authz as authz_module

    browser_module.register_all()

    class _Allow:
        def decide(self, action, scope):
            return authz_module.Decision("allow", "m4g04")

    ctx = ToolContext(authz=_Allow(), page=page)
    # Two text inputs match: Guard refuses ambiguity as ToolDenied.
    from tools.tools import ToolDeniedError

    with pytest.raises(ToolDeniedError, match="Guard"):
        tools_module.invoke(
            "browser_click", {"selector": "input"}, ctx)
    # Exact targets still work through the same path.
    done = tools_module.invoke(
        "browser_fill",
        {"selector": "#name", "value": "via-tool"}, ctx)
    assert done.observation["matches"] is True
    assert page.input_value("#name") == "via-tool"
