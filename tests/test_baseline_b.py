"""Tests for Baseline B (Muse Spark agent loop, no network/browser).

The model is scripted through ``FakeTransport`` and the page through a
scripted fake, so the loop, the action validation, the refusal paths,
and the trace/sidecar evidence are all exercised without a key.
"""

import json
from pathlib import Path
from types import SimpleNamespace

from benchmarks import baseline_b
from benchmarks.baseline_b import (
    MODEL_BASELINE_ID,
    model_executor,
    run_model,
    snapshot_elements,
    validate_action,
)
from chimera import llm


URL = "file:///demo/index.html?test=1"


def _client(*actions):
    """A model client scripted to emit the given action objects."""
    bodies = [llm.completion_body(json.dumps(a)) for a in actions]
    return llm.MetaModelClient(api_key="fake-key-for-tests",
                           transport=llm.FakeTransport(bodies))


class _Row:
    def __init__(self, name="", value=None, fail=None, tag="input",
                 input_type="text", value_attr=None, prop_type=None):
        self._name = name
        self._value = value
        self._fail = fail
        self._tag = tag
        self._input_type = input_type
        self._value_attr = value_attr
        self._prop_type = (input_type if prop_type is None
                           else prop_type)
        self.filled = []
        self.clicked = 0

    def is_visible(self):
        return True

    def evaluate(self, script):
        if "tagName" in script:
            return self._tag
        assert "el.type" in script
        return self._prop_type

    def get_attribute(self, attr):
        if attr == "aria-label":
            return self._name or None
        if attr == "type":
            return self._input_type
        if attr == "value":
            return self._value_attr
        return None

    def text_content(self, timeout=None):
        return self._name

    def input_value(self, timeout=None):
        if self._value is None:
            raise RuntimeError("not a field")
        return self._value

    def fill(self, value, timeout=None):
        if self._fail:
            raise RuntimeError(self._fail)
        self.filled.append(value)

    def click(self, timeout=None):
        if self._fail:
            raise RuntimeError(self._fail)
        self.clicked += 1

    def count(self):
        return 1

    def element_handle(self, **kwargs):
        from tests.stub_handles import StubHandle
        return StubHandle(self, None, tag=self._tag,
                          input_type=self._input_type)


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)

    def inner_text(self, timeout=None):
        return ""


class _Frame:
    def __init__(self, url):
        self.url = url


class _Popup:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class _Page:
    def __init__(self, rows):
        self._rows = rows
        self.url = URL
        self.gotos = []
        self.waits = []
        self.handlers = {}
        self.main_frame = _Frame(self.url)

    def on(self, event, callback):
        self.handlers[event] = callback

    def emit(self, event, arg):
        self.handlers[event](arg)

    def locator(self, selector):
        return _Rows(self._rows)

    def goto(self, url, timeout=None):
        self.gotos.append(url)
        self.url = url

    def title(self):
        return "fake demo"

    def wait_for_timeout(self, ms):
        self.waits.append(ms)


class _Ctx:
    def __init__(self):
        self.closed = False
        self.routes = []
        self.service_workers = []

    def close(self):
        self.closed = True

    def route(self, pattern, handler):
        self.routes.append((pattern, handler))


class _Browser:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


def _factory(rows):
    holder = {}

    def make(pw):
        page = _Page(rows)
        holder["page"] = page
        holder["ctx"] = _Ctx()
        holder["browser"] = _Browser()
        return holder["browser"], holder["ctx"], page

    make.holder = holder
    return make


def _rows():
    return [_Row(name="Project Name", value="", tag="input"),
            _Row(name="Create Project", tag="button")]


def _rows_with_harness():
    """Task form plus the fault/harness controls the model must avoid."""
    return [_Row(name="Slow load milliseconds", value="0", tag="input"),
            _Row(name="Disable Create button", tag="input"),
            _Row(name="Apply faults", tag="button"),
            _Row(name="Reset demo", tag="button"),
            _Row(name="Project Name", value="", tag="input"),
            _Row(name="Create Project", tag="button")]


# -- validation (pure unit) ------------------------------------------------


def _task_elements():
    return [{"index": 0, "tag": "input", "name": "Project Name"},
            {"index": 1, "tag": "button", "name": "Create Project"}]


def test_validate_action_accepts_the_allowlist():
    elements = _task_elements()
    assert validate_action({"action": "click", "index": 1}, elements,
                           URL)[0] == "click"
    kind, params, _ = validate_action(
        {"action": "fill", "index": 0, "value": "x"}, elements, URL)
    assert (kind, params) == ("fill", {"index": 0, "value": "x"})
    assert validate_action({"action": "wait", "ms": 500}, elements,
                           URL)[0] == "wait"
    assert validate_action({"action": "navigate", "url": URL}, elements,
                           URL)[0] == "navigate"
    kind, params, _ = validate_action(
        {"action": "done", "claim": "success"}, elements, URL)
    assert (kind, params) == ("done", {"claim": "success"})


def test_validate_action_refuses_everything_else():
    elements = [{"index": 0, "name": "a"}]
    bad = [
        "click",
        {"action": "click", "index": 7},
        {"action": "click", "index": True},
        {"action": "fill", "index": 0},
        {"action": "fill", "index": 0, "value": "x" * 501},
        {"action": "wait", "ms": 99999},
        {"action": "navigate", "url": "https://evil.example/"},
        {"action": "navigate", "url": URL + "/../../etc/passwd"},
        {"action": "done", "claim": "maybe"},
        {"action": "delete"},
        {},
    ]
    for action in bad:
        kind, _, error = validate_action(action, elements, URL)
        assert kind is None and error, action


def test_snapshot_elements_indexes_visible_controls():
    page = _Page(_rows())
    elements, locators = snapshot_elements(page)
    assert [e["index"] for e in elements] == [0, 1]
    assert elements[0]["name"] == "Project Name"
    assert [e["tag"] for e in elements] == ["input", "button"]
    assert len(locators) == 2


def test_validate_action_refuses_off_task_targets():
    """Valid indices outside the task form are refused pre-execution."""
    elements = [
        {"index": 0, "tag": "input", "name": "Slow load milliseconds"},
        {"index": 1, "tag": "button", "name": "Apply faults"},
        {"index": 2, "tag": "a", "name": "some link"},
        {"index": 3, "tag": None, "name": "mystery"},
        {"index": 4, "tag": "input", "name": "Project Name"},
        {"index": 5, "tag": "button", "name": "Create Project"},
    ]
    # Harness equipment: in range but never actionable.
    for index in (0, 1):
        kind, _, error = validate_action(
            {"action": "click", "index": index}, elements, URL)
        assert kind is None and "outside the create-project" in error
    kind, _, error = validate_action(
        {"action": "fill", "index": 0, "value": "5000"}, elements, URL)
    assert kind is None and "outside the create-project" in error
    # Links and unreadable controls fail closed too.
    for index in (2, 3):
        kind, _, error = validate_action(
            {"action": "click", "index": index}, elements, URL)
        assert kind is None and error, index
    # Wrong action on the right control is also refused.
    kind, _, error = validate_action(
        {"action": "fill", "index": 5, "value": "x"}, elements, URL)
    assert kind is None and "outside the create-project" in error
    kind, _, error = validate_action(
        {"action": "click", "index": 4}, elements, URL)
    assert kind is None and "outside the create-project" in error
    # A padded lookalike must not ride prompt normalization in.
    padded = [{"index": 0, "tag": "input", "name": "  Project Name  "}]
    kind, _, error = validate_action(
        {"action": "fill", "index": 0, "value": "x"}, padded, URL)
    assert kind is None and "padded" in error


def test_snapshot_elements_redacts_password_values():
    """Secrets never reach the model prompt — not even read."""
    secret = "s3cret-pw-123"
    page = _Page([
        _Row(name="Password", value=secret, tag="input",
             input_type="password", value_attr=secret),
        _Row(name="Project Name", value="", tag="input"),
    ])
    elements, _ = snapshot_elements(page)
    assert elements[0]["value"] == baseline_b.REDACTED_VALUE
    assert elements[0]["name"] == "Password"
    assert secret not in json.dumps(elements)
    assert elements[1]["value"] == ""  # plain fields unaffected


def test_snapshot_elements_redacts_js_set_password_type():
    """A script-flipped input.type is still a secret (live property)."""
    secret = "hunter2-hunter2"
    page = _Page([
        _Row(name="Password", value=secret, tag="input",
             input_type="text", value_attr=secret,
             prop_type="password"),
    ])
    elements, _ = snapshot_elements(page)
    assert elements[0]["value"] == baseline_b.REDACTED_VALUE
    assert secret not in json.dumps(elements)


def test_snapshot_elements_marks_padded_names_untargetable():
    """A padded name fails closed on the real capture path (round-2 M4).

    The prompt collapses whitespace, so without this the padded twin
    would authorize as the allowlisted control.
    """
    page = _Page([_Row(name="  Project Name  ", value="", tag="input")])
    elements, _ = snapshot_elements(page)
    assert elements[0]["tag"] is None
    kind, _, error = validate_action(
        {"action": "fill", "index": 0, "value": "x"}, elements, URL)
    assert kind is None and error


def test_revalidate_target_rejects_shifted_dom():
    before = _task_elements()
    assert baseline_b.revalidate_target(0, before, _task_elements()) is None
    shifted = [{"index": 0, "tag": "input",
                "name": "Slow load milliseconds"},
               {"index": 1, "tag": "button", "name": "Create Project"}]
    stale = baseline_b.revalidate_target(0, before, shifted)
    assert stale is not None and "changed" in stale
    gone = baseline_b.revalidate_target(1, before, before[:1])
    assert gone is not None and "no longer exists" in gone


# -- the loop ---------------------------------------------------------------


def test_model_arm_capability_acts_are_recorded(tmp_path):
    """G06/m2: enumerated locators stay recording through `.all()`.

    `snapshot_elements` resolves via `.all()`; if that returned raw
    locators, capability acts would execute unrecorded and the
    action log would silently miss model effects.
    """
    from benchmarks.observer import ActionLog, RecordingPage

    log = ActionLog(run_id="model-log")
    holder = {}

    def make(pw):
        page = RecordingPage(_Page(_rows()), log)
        holder["page"] = page
        holder["ctx"] = _Ctx()
        holder["browser"] = _Browser()
        return holder["browser"], holder["ctx"], page

    client = _client(
        {"action": "click", "index": 1, "reason": "create it"},
        {"action": "done", "claim": "success", "reason": "listed"},
    )
    outcome = run_model(project_name="Acme", url=URL,
                        trace_dir=tmp_path, browser_factory=make,
                        client=client)
    assert outcome.terminal_status == "succeeded"
    kinds = [r.action_type for r in log.records]
    assert "click" in kinds
    assert log.records[0].target_summary != ""


def test_run_model_happy_path_writes_trace_and_sidecar(tmp_path):
    client = _client(
        {"action": "fill", "index": 0, "value": "Acme",
         "reason": "enter the name"},
        {"action": "click", "index": 1, "reason": "create it"},
        {"action": "done", "claim": "success", "reason": "listed"},
    )
    factory = _factory(_rows())
    outcome = run_model(project_name="Acme", url=URL,
                        trace_dir=tmp_path, browser_factory=factory,
                        client=client)
    assert outcome.terminal_status == "succeeded"
    assert outcome.error is None
    assert outcome.model_calls == 3
    assert outcome.blocked_attempts == 0
    page = factory.holder["page"]
    assert page.gotos[0] == URL
    trace = json.loads(Path(outcome.trace_path).read_text(
        encoding="utf-8"))
    assert trace["terminal_status"] == "succeeded"
    attempted = [e["action_type"] for e in trace["events"]
                 if e["event_type"] == "action_attempted"]
    assert attempted == ["navigate", "fill", "click"]
    sidecar = json.loads(Path(outcome.model_report_path).read_text(
        encoding="utf-8"))
    assert sidecar["baseline"] == MODEL_BASELINE_ID
    assert len(sidecar["calls"]) == 3
    assert sidecar["calls"][0]["executed"] == "fill"
    assert factory.holder["ctx"].closed
    assert factory.holder["browser"].closed


def test_run_model_blocks_off_page_navigate(tmp_path):
    evil = "https://evil.example/steal"
    client = _client(*[{"action": "navigate", "url": evil,
                        "reason": "exfiltrate"}] * 3)
    factory = _factory(_rows())
    outcome = run_model(project_name="Acme", url=URL,
                        trace_dir=tmp_path, browser_factory=factory,
                        client=client)
    assert outcome.terminal_status == "failed"
    assert outcome.blocked_attempts == 3
    page = factory.holder["page"]
    assert evil not in page.gotos
    assert page.url == URL


def test_run_model_refuses_harness_controls(tmp_path):
    """The model cannot touch fault/harness controls; the task works."""
    rows = _rows_with_harness()
    client = _client(
        {"action": "fill", "index": 0, "value": "5000",
         "reason": "slow the page"},
        {"action": "click", "index": 2, "reason": "apply faults"},
        {"action": "fill", "index": 4, "value": "Acme",
         "reason": "enter the name"},
        {"action": "click", "index": 5, "reason": "create it"},
        {"action": "done", "claim": "success", "reason": "listed"},
    )
    factory = _factory(rows)
    outcome = run_model(project_name="Acme", url=URL,
                        trace_dir=tmp_path, browser_factory=factory,
                        client=client)
    assert outcome.terminal_status == "succeeded"
    assert outcome.blocked_attempts == 2  # both denials counted
    assert rows[0].filled == []  # fault input untouched
    assert rows[2].clicked == 0  # Apply button untouched
    assert rows[4].filled == ["Acme"]
    assert rows[5].clicked == 1
    sidecar = json.loads(Path(outcome.model_report_path).read_text(
        encoding="utf-8"))
    assert "outside the create-project" in sidecar["calls"][0]["refused"]
    assert "outside the create-project" in sidecar["calls"][1]["refused"]


def test_run_model_rejects_stale_target(tmp_path):
    """A DOM shift between observation and action refuses the step."""

    class _ShiftingPage(_Page):
        def __init__(self, rows):
            super().__init__(rows)
            self._enumerations = 0

        def locator(self, selector):
            if "button, input" in selector:
                self._enumerations += 1
                if self._enumerations > 1:
                    # Fault control slides into index 0 after the model
                    # has already decided to fill index 0.
                    return _Rows([_rows_with_harness()[0],
                                  _Row(name="Project Name", value="",
                                       tag="input"),
                                  _Row(name="Create Project",
                                       tag="button")])
            return super().locator(selector)

    rows = _rows()
    factory_holder = {}

    def make(pw):
        page = _ShiftingPage(rows)
        factory_holder["page"] = page
        return _Browser(), _Ctx(), page

    client = _client({"action": "fill", "index": 0, "value": "Acme"})
    outcome = run_model(project_name="Acme", url=URL,
                        trace_dir=tmp_path, browser_factory=make,
                        client=client, max_steps=1)
    assert outcome.terminal_status == "failed"
    assert outcome.blocked_attempts == 1  # stale refusal counted
    assert rows[0].filled == []  # nothing executed on the wrong target
    sidecar = json.loads(Path(outcome.model_report_path).read_text(
        encoding="utf-8"))
    assert "stale target" in sidecar["calls"][0]["refused"]


def test_run_model_precancelled_token_cancels_without_model_calls(tmp_path):
    from chimera.safety import CancellationToken

    token = CancellationToken()
    token.request("timeout")
    client = _client({"action": "done", "claim": "success"})
    factory = _factory(_rows())
    outcome = run_model(project_name="Acme", url=URL,
                        trace_dir=tmp_path, browser_factory=factory,
                        client=client, token=token)
    assert outcome.terminal_status == "cancelled"
    assert outcome.model_calls == 0
    assert "RunCancelledError" in (outcome.error or "")
    assert outcome.trace_path is not None  # cancellation is traced
    assert factory.holder["ctx"].closed
    assert factory.holder["browser"].closed


def test_run_model_midrun_cancel_stops_at_next_boundary(tmp_path):
    from chimera.safety import CancellationToken

    token = CancellationToken()

    def _cancel_then_fill(payload):
        del payload
        token.request("timeout")
        return llm.completion_body(json.dumps(
            {"action": "fill", "index": 0, "value": "Acme"}))

    transport = llm.FakeTransport([
        _cancel_then_fill,
        llm.completion_body(json.dumps({"action": "done",
                                        "claim": "success"})),
    ])
    client = llm.MetaModelClient(api_key="fake", transport=transport)
    rows = _rows()
    outcome = run_model(
        project_name="Acme", url=URL, trace_dir=tmp_path,
        browser_factory=_factory(rows), client=client, token=token)
    # Step 1 (already decided when cancellation arrived) executed;
    # step 2 never started — no second model call.
    assert outcome.terminal_status == "cancelled"
    assert outcome.model_calls == 1
    assert rows[0].filled == ["Acme"]


def test_run_model_boundary_guards_close_popups_and_record(tmp_path):
    """Popups close; page-initiated navigation is recorded, not acted on."""
    holder = {}
    popup = _Popup()

    def make(pw):
        page = _Page(_rows())
        holder["page"] = page
        return _Browser(), _Ctx(), page

    def _emit_then_give_up(payload):
        del payload
        page = holder["page"]
        page.emit("popup", popup)
        page.emit("framenavigated", _Frame("https://evil.example/"))
        page.main_frame.url = "https://evil.example/"
        page.emit("framenavigated", page.main_frame)
        return llm.completion_body(json.dumps(
            {"action": "done", "claim": "failure",
             "reason": "page left the task"}))

    transport = llm.FakeTransport([_emit_then_give_up])
    client = llm.MetaModelClient(api_key="fake", transport=transport)
    outcome = run_model(
        project_name="Acme", url=URL, trace_dir=tmp_path,
        browser_factory=make, client=client)
    assert popup.closed is True
    assert outcome.blocked_attempts == 2  # popup + main-frame nav
    sidecar = json.loads(Path(outcome.model_report_path).read_text(
        encoding="utf-8"))
    assert sidecar["boundary_violations"] == [
        "popup blocked",
        "unexpected navigation to 'https://evil.example/' "
        f"(main frame left {URL!r})"]
    trace = json.loads(Path(outcome.trace_path).read_text(
        encoding="utf-8"))
    kinds = [e["event_type"] for e in trace["events"]]
    assert kinds.count("boundary_violation") == 2


def test_run_model_fails_fast_after_navigation_departure(tmp_path):
    """Once the page leaves the task, no further model calls happen."""
    holder = {}

    def make(pw):
        page = _Page(_rows())
        holder["page"] = page
        return _Browser(), _Ctx(), page

    def _wander_then_fill(payload):
        del payload
        page = holder["page"]
        page.main_frame.url = "https://evil.example/"
        page.emit("framenavigated", page.main_frame)
        return llm.completion_body(json.dumps(
            {"action": "fill", "index": 0, "value": "Acme"}))

    transport = llm.FakeTransport([
        _wander_then_fill,
        llm.completion_body(json.dumps({"action": "done",
                                        "claim": "success"})),
    ])
    client = llm.MetaModelClient(api_key="fake", transport=transport)
    outcome = run_model(
        project_name="Acme", url=URL, trace_dir=tmp_path,
        browser_factory=make, client=client)
    assert outcome.terminal_status == "failed"
    assert "abandoned" in (outcome.error or "")
    assert outcome.model_calls == 1  # step 2 never prompts the model


def test_run_model_popup_alone_does_not_end_episode(tmp_path):
    holder = {}
    popup = _Popup()

    def make(pw):
        page = _Page(_rows())
        holder["page"] = page
        return _Browser(), _Ctx(), page

    def _pop_then_fill(payload):
        del payload
        holder["page"].emit("popup", popup)
        return llm.completion_body(json.dumps(
            {"action": "fill", "index": 0, "value": "Acme"}))

    transport = llm.FakeTransport([
        _pop_then_fill,
        llm.completion_body(json.dumps({"action": "click", "index": 1})),
        llm.completion_body(json.dumps({"action": "done",
                                        "claim": "success"})),
    ])
    client = llm.MetaModelClient(api_key="fake", transport=transport)
    outcome = run_model(
        project_name="Acme", url=URL, trace_dir=tmp_path,
        browser_factory=make, client=client)
    assert popup.closed is True
    assert outcome.terminal_status == "succeeded"
    assert outcome.blocked_attempts == 1  # the popup, counted


def test_boundary_violations_capped_but_popups_still_close(tmp_path):
    holder = {}

    def make(pw):
        page = _Page(_rows())
        holder["page"] = page
        return _Browser(), _Ctx(), page

    popups = [_Popup() for _ in range(baseline_b.MAX_BOUNDARY_VIOLATIONS
                                      + 5)]

    def _storm_then_give_up(payload):
        del payload
        for popup in popups:
            holder["page"].emit("popup", popup)
        return llm.completion_body(json.dumps(
            {"action": "done", "claim": "failure",
             "reason": "storm over"}))

    transport = llm.FakeTransport([_storm_then_give_up])
    client = llm.MetaModelClient(api_key="fake", transport=transport)
    outcome = run_model(
        project_name="Acme", url=URL, trace_dir=tmp_path,
        browser_factory=make, client=client)
    assert all(p.closed for p in popups)
    assert outcome.blocked_attempts == baseline_b.MAX_BOUNDARY_VIOLATIONS
    sidecar = json.loads(Path(outcome.model_report_path).read_text(
        encoding="utf-8"))
    assert len(sidecar["boundary_violations"]) == \
        baseline_b.MAX_BOUNDARY_VIOLATIONS


def test_run_model_installs_network_policy(tmp_path):
    """Episodes route all context traffic through the task policy."""
    holder = {}

    def make(pw):
        ctx = _Ctx()
        holder["ctx"] = ctx
        return _Browser(), ctx, _Page(_rows())

    client = _client({"action": "done", "claim": "failure",
                      "reason": "nothing to do"})
    outcome = run_model(project_name="Acme", url=URL,
                        trace_dir=tmp_path, browser_factory=make,
                        client=client)
    assert outcome.terminal_status == "failed"
    assert [pattern for pattern, _ in holder["ctx"].routes] == ["**/*"]


def test_run_model_refuses_ungovernable_episode_url(tmp_path):
    client = _client({"action": "done", "claim": "success"})
    outcome = run_model(project_name="Acme", url="notaurl",
                        trace_dir=tmp_path,
                        browser_factory=_factory(_rows()),
                        client=client)
    assert outcome.terminal_status == "failed"
    assert "refusing to run unguarded" in (outcome.error or "")
    assert outcome.model_calls == 0


def test_run_model_recovers_from_non_json(tmp_path):
    transport = llm.FakeTransport([
        llm.completion_body("I will now fill the form…"),
        llm.completion_body(json.dumps({"action": "fill", "index": 0,
                                    "value": "Acme"})),
        llm.completion_body(json.dumps({"action": "click", "index": 1})),
        llm.completion_body(json.dumps({"action": "done",
                                    "claim": "success"})),
    ])
    client = llm.MetaModelClient(api_key="fake", transport=transport)
    outcome = run_model(
        project_name="Acme", url=URL, trace_dir=tmp_path,
        browser_factory=_factory(_rows()), client=client)
    assert outcome.terminal_status == "succeeded"
    assert outcome.model_calls == 4


def test_run_model_done_failure_is_honest_failure(tmp_path):
    client = _client({"action": "done", "claim": "failure",
                      "reason": "button disabled"})
    outcome = run_model(
        project_name="Acme", url=URL, trace_dir=tmp_path,
        browser_factory=_factory(_rows()), client=client)
    assert outcome.terminal_status == "failed"
    assert "gave up" in (outcome.error or "")


def test_run_model_step_budget_exhaustion(tmp_path):
    client = _client(*[{"action": "wait", "ms": 10}] * 5)
    outcome = run_model(
        project_name="Acme", url=URL, trace_dir=tmp_path,
        browser_factory=_factory(_rows()), client=client,
        max_steps=2)
    assert outcome.terminal_status == "failed"
    assert "budget exhausted" in (outcome.error or "")
    assert outcome.model_calls == 2


def test_run_model_reports_model_errors(tmp_path):
    transport = llm.FakeTransport([llm.TransportError("boom")] * 9)
    client = llm.MetaModelClient(api_key="fake", transport=transport,
                             max_retries=0, sleep=lambda s: None)
    outcome = run_model(
        project_name="Acme", url=URL, trace_dir=tmp_path,
        browser_factory=_factory(_rows()), client=client)
    assert outcome.terminal_status == "failed"
    assert "unreachable" in (outcome.error or "")


# -- executor seam ----------------------------------------------------------


def test_model_executor_returns_judged_execution(tmp_path):
    client = _client({"action": "done", "claim": "failure",
                      "reason": "nothing to do"})
    execution = model_executor(
        scenario=SimpleNamespace(id="S-NORM"),
        task_input=SimpleNamespace(project_name="Acme"),
        fault=SimpleNamespace(slow_ms=0, disabled=False),
        trace_dir=tmp_path, token=None, timeout_seconds=60.0,
        client=client, browser_factory=_factory(_rows()))
    assert execution.trace_path is not None
    assert Path(execution.trace_path).is_file()
    assert execution.reported_status == "failed"
    assert execution.episode_url.startswith("file://")
    assert isinstance(execution.action_log, dict)


def test_runner_accepts_baseline_b_dispatch(tmp_path):
    from benchmarks.manifest import load_manifest
    from benchmarks.runner import Runner, SUPPORTED_BASELINES

    assert MODEL_BASELINE_ID in SUPPORTED_BASELINES
    manifest = load_manifest(
        Path("benchmarks/manifests/dev-v1.json"))
    runner = Runner(manifest, output_path=tmp_path / "r.json",
                    trace_dir=tmp_path / "t",
                    baseline=MODEL_BASELINE_ID,
                    run_id="baseline-b-dispatch")
    assert runner.executor is baseline_b.model_executor
    assert runner.baseline == MODEL_BASELINE_ID


def test_model_manifest_loads_aligned_and_sized():
    from benchmarks.manifest import load_manifest
    from benchmarks.runner import check_policy_alignment

    manifest = load_manifest(
        Path("benchmarks/manifests/model-v1.json"))
    check_policy_alignment(manifest)
    assert manifest.manifest_id == "model-v1"
    assert len(manifest.cells(MODEL_BASELINE_ID)) == 6
    assert manifest.total_episodes(MODEL_BASELINE_ID) == 30
    assert manifest.sha256() == (
        "0336a1ded94d025ec432bf25da964615e34a8c953fa7c6e4b727bffa76588698"
    )
