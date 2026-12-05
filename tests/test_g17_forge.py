"""G17: Forge flow control — validation, interpreter, dry-run,
schedules, templates, import/export.

Pure flow tests run without a browser; end-to-end execution tests
drive real Chromium through Guard and Veritas.
"""


import pytest

from workbench import flow as flow_module
from workbench import studio as studio_module


def _defn(steps, variables=None, environment="demo"):
    return {"environment": environment,
            "variables": variables or [],
            "steps": steps}


def _codes(definition):
    return [e["code"]
            for e in studio_module.validate_definition(definition)]


def _wait(key, **over):
    step = {"key": key, "type": "wait", "condition": "visible",
            "selector": "#x"}
    step.update(over)
    return step


# -- static validation -----------------------------------------------------


def test_cycle_rejected():
    bad = _defn([_wait("a", next="b"), _wait("b", next="a")])
    assert "cycle" in _codes(bad)
    self_loop = _defn([_wait("a", next="a")])
    assert "cycle" in _codes(self_loop)


def test_dangling_refs_rejected():
    assert "dangling-next" in _codes(_defn([_wait("a", next="z")]))
    branch = {"key": "b", "type": "branch",
              "condition": {"left": "x", "op": "eq", "right": "x"},
              "then": "y", "else": "z"}
    assert "dangling-branch" in _codes(_defn([branch]))
    loop = {"key": "l", "type": "loop", "count": 2,
            "body": ["w"]}
    assert "dangling-body" in _codes(_defn([loop]))


def test_loop_bounds_enforced():
    base = [_wait("w")]
    for bad_count in (0, 11, "x", True):
        loop = {"key": "l", "type": "loop", "count": bad_count,
                "body": ["w"]}
        assert "bad-loop-bound" in _codes(_defn([loop] + base)), \
            bad_count
    assert "bad-body" in _codes(_defn([
        {"key": "l", "type": "loop", "count": 2, "body": []},
        _wait("w")]))
    assert "bad-body" in _codes(_defn([
        {"key": "l", "type": "loop", "count": 2, "body": ["l"]},
        _wait("w")]))
    two = _defn([
        {"key": "l1", "type": "loop", "count": 2, "body": ["w"]},
        {"key": "l2", "type": "loop", "count": 2, "body": ["w"]},
        _wait("w")])
    assert "ambiguous-body" in _codes(two)
    deep = _defn([
        {"key": "l1", "type": "loop", "count": 2, "body": ["l2"]},
        {"key": "l2", "type": "loop", "count": 2, "body": ["l3"]},
        {"key": "l3", "type": "loop", "count": 2, "body": ["l4"]},
        {"key": "l4", "type": "loop", "count": 2, "body": ["w"]},
        _wait("w")])
    assert "loop-too-deep" in _codes(deep)


def test_structure_rules():
    # Jump into a body from outside.
    jump = _defn([
        {"key": "a", "type": "wait", "condition": "visible",
         "selector": "#x", "next": "w"},
        {"key": "l", "type": "loop", "count": 2, "body": ["w"]},
        _wait("w")])
    assert "jump-into-body" in _codes(jump)
    # Shared arm.
    shared = _defn([
        {"key": "b1", "type": "branch",
         "condition": {"left": "x", "op": "eq", "right": "x"},
         "then": "y", "else": "n"},
        {"key": "b2", "type": "branch",
         "condition": {"left": "x", "op": "eq", "right": "x"},
         "then": "y", "else": "m"},
        _wait("y"), _wait("n"), _wait("m")])
    assert "shared-arm" in _codes(shared)
    # Structural steps refuse next links.
    nxt = _defn([
        {"key": "l", "type": "loop", "count": 2, "body": ["w"]},
        _wait("w", next="l")])
    assert "structural-next" in _codes(nxt)
    # Unreachable steps refused.
    skip = _defn([
        _wait("a", next="c"), _wait("b"), _wait("c")])
    assert "unreachable-step" in _codes(skip)
    # Same target on both sides is ambiguous.
    same = _defn([
        {"key": "b", "type": "branch",
         "condition": {"left": "x", "op": "eq", "right": "x"},
         "then": "y", "else": "y"},
        _wait("y")])
    assert "ambiguous-branch" in _codes(same)


def test_outputs_and_dataflow():
    bad_name = _defn([{
        "key": "f", "type": "fill", "selector": "#a", "value": "x",
        "outputs": {"nope": "str"}}])
    assert "bad-outputs" in _codes(bad_name)
    bad_kind = _defn([{
        "key": "f", "type": "fill", "selector": "#a", "value": "x",
        "outputs": {"value": "date"}}])
    assert "bad-outputs" in _codes(bad_kind)
    backward = _defn([
        {"key": "a", "type": "fill", "selector": "#x",
         "value": "{{steps.b.value}}"},
        {"key": "b", "type": "fill", "selector": "#y", "value": "v",
         "outputs": {"value": "str"}}])
    assert "backward-output" in _codes(backward)
    unknown = _defn([{
        "key": "a", "type": "fill", "selector": "#x",
        "value": "{{steps.zzz.value}}"}])
    assert "unknown-output" in _codes(unknown)
    cond = _defn([
        {"key": "b", "type": "branch",
         "condition": {"left": "{{typo}}", "op": "eq",
                       "right": "x"},
         "then": "y", "else": "n"},
        _wait("y"), _wait("n")])
    assert "unknown-variable" in _codes(cond)


def test_contract_and_approval_validation():
    bad_spec = _defn([{
        "key": "c", "type": "verify-contract",
        "contract": {"name": "x"}, "inputs": {}}])
    assert "bad-contract" in _codes(bad_spec)
    bad_inputs = _defn([{
        "key": "c", "type": "verify-contract",
        "contract": {"name": "n", "version": 1, "input": {},
                     "witnesses": [{"key": "w", "kind": "k",
                                    "target": "t"}],
                     "predicates": []},
        "inputs": {"f": "not-a-ref"}}])
    assert "bad-contract" in _codes(bad_inputs)
    bad_approval = _defn([{"key": "g", "type": "approval"}])
    assert "bad-approval" in _codes(bad_approval)
    bad_mode = _defn([_wait("a", on_failure="retry")])
    assert "bad-on-failure" in _codes(bad_mode)
    timed = _defn([{"key": "b", "type": "branch",
                    "condition": {"left": "x", "op": "eq",
                                  "right": "x"},
                    "then": "y", "else": "n", "timeout_ms": 99},
                   _wait("y"), _wait("n")])
    assert "bad-control-field" in _codes(timed)


def test_valid_flows_pass():
    good = _defn(
        [{"key": "go", "type": "navigate", "url": "demo"},
         {"key": "pick", "type": "branch",
          "condition": {"left": "{{n}}", "op": "eq", "right": "1"},
          "then": "y", "else": "n"},
         {"key": "y", "type": "fill", "selector": "#a",
          "value": "1", "outputs": {"value": "str"}},
         {"key": "n", "type": "fill", "selector": "#a",
          "value": "0"},
         {"key": "rep", "type": "loop", "count": 2,
          "body": ["poke"], "index_var": "n"},
         {"key": "poke", "type": "fill", "selector": "#b",
          "value": "v{{n}}"},
         {"key": "gate", "type": "approval", "action": "ship",
          "reason": "owner eyes"},
         {"key": "fin", "type": "verify-text", "text": "ok"}],
        variables=[{"name": "n"}])
    assert studio_module.validate_definition(good) == []
    assert studio_module.dry_run(
        {**good, "environment": "demo"},
        {"n": "1"})["approvals_needed"] == [
            {"key": "gate", "action": "ship",
             "reason": "owner eyes"}]


# -- interpreter -------------------------------------------------------------


def _walk_keys(steps, decide):
    return [(kind, key) + ((extra,) if kind == "loop_done" else ())
            for kind, key, *extra in
            flow_module.Walk(steps).walk(decide)]


def test_walk_linear_and_branch_routing():
    steps = [
        {"key": "a", "type": "wait", "condition": "visible",
         "selector": "#x"},
        {"key": "b", "type": "branch",
         "condition": {"left": "x", "op": "eq", "right": "x"},
         "then": "y", "else": "n"},
        {"key": "y", "type": "wait", "condition": "visible",
         "selector": "#x"},
        {"key": "n", "type": "wait", "condition": "visible",
         "selector": "#x"},
        {"key": "z", "type": "wait", "condition": "visible",
         "selector": "#x"},
    ]
    then = _walk_keys(
        steps, lambda s: s["then"] if s["key"] == "b" else None)
    assert [k for _, k, *_ in then] == ["a", "b", "y", "z"]
    otherwise = _walk_keys(
        steps, lambda s: s["else"] if s["key"] == "b" else None)
    assert [k for _, k, *_ in otherwise] == ["a", "b", "n", "z"]


def test_walk_loops_iterate_bounded():
    steps = [
        {"key": "l", "type": "loop", "count": 3, "body": ["w"]},
        {"key": "w", "type": "wait", "condition": "visible",
         "selector": "#x"},
        {"key": "z", "type": "wait", "condition": "visible",
         "selector": "#x"},
    ]
    events = list(flow_module.Walk(steps).walk(lambda s: None))
    kinds = [(k, v) for k, v, *_ in events]
    assert kinds == [("loop_iter", "l"), ("exec", "w"),
                     ("loop_iter", "l"), ("exec", "w"),
                     ("loop_iter", "l"), ("exec", "w"),
                     ("loop_done", "l"), ("exec", "z")]
    assert ("loop_done", "l", 3) in events


def test_walk_budget_backstops_hostile_graphs():
    steps = [{"key": "a", "type": "wait", "condition": "visible",
              "selector": "#x", "next": "a"}]
    with pytest.raises(flow_module.FlowError, match="budget"):
        list(flow_module.Walk(steps).walk(lambda s: None))


def test_walk_stops_at_verify_state():
    steps = [_wait("a"),
             {"key": "v", "type": "verify-state",
              "assertions": [{"kind": "visible",
                              "selector": "#x"}]},
             _wait("b")]
    events = list(flow_module.Walk(steps).walk(lambda s: None))
    assert [k for _, k in events] == ["a", "v"]


# -- control execution ----------------------------------------------------------


def test_branch_records_and_outputs():
    outputs: dict = {}
    record = flow_module.execute_control_step(
        {"key": "b", "type": "branch",
         "condition": {"left": "{{n}}", "op": "eq", "right": "1"},
         "then": "y", "else": "n"},
        1, values={"n": "1"}, secrets=[], outputs=outputs,
        approvals={})
    assert record["satisfied"] is True
    assert outputs["b"]["taken"] == "y"
    assert record["evidence"][0]["side"] == "then"
    missing = flow_module.execute_control_step(
        {"key": "b", "type": "branch",
         "condition": {"left": "{{steps.zzz.v}}", "op": "eq",
                       "right": "1"},
         "then": "y", "else": "n"},
        1, values={}, secrets=[], outputs={}, approvals={})
    assert missing["satisfied"] is False


def test_approval_needs_presentation():
    step = {"key": "g", "type": "approval", "action": "ship",
            "reason": "eyes"}
    denied = flow_module.execute_control_step(
        step, 1, values={}, secrets=[], outputs={}, approvals={})
    assert denied["satisfied"] is False
    outputs: dict = {}
    granted = flow_module.execute_control_step(
        step, 1, values={}, secrets=[], outputs=outputs,
        approvals={"g": True})
    assert granted["satisfied"] is True
    assert outputs["g"]["approved"] is True


def _contract_spec():
    return {"name": "out-eq", "version": 1,
            "input": {"want": {"type": "str", "required": True}},
            "witnesses": [{"key": "o", "kind": "studio-outputs",
                           "target": "c"}],
            "predicates": [{"id": "match", "op": "eq",
                            "witness": "o", "path": "want",
                            "value": {"input": "want"}}]}


def test_verify_contract_judges_outputs():
    step = {"key": "c", "type": "verify-contract",
            "contract": _contract_spec(),
            "inputs": {"want": "{{steps.f.value}}"}}
    outputs = {"f": {"value": "v"}}
    record = flow_module.execute_control_step(
        step, 1, values={}, secrets=[], outputs=outputs,
        approvals={})
    assert record["satisfied"] is True
    assert outputs["c"]["verdict"] == "verified-success"
    abstain = flow_module.execute_control_step(
        step, 1, values={}, secrets=[], outputs={},
        approvals={})
    assert abstain["satisfied"] is None
    assert abstain["status"] == "undecided"


def test_harvest_is_fail_closed():
    step = {"key": "f", "type": "fill", "selector": "#a",
            "value": "v", "outputs": {"value": "str"}}
    assert flow_module.harvest(
        step, {"satisfied": True}, {}, {}) == {"value": "v"}
    assert flow_module.harvest(
        step, {"satisfied": False}, {}, {}) == {}
    assert flow_module.harvest(
        step, {"satisfied": None}, {}, {}) == {}
    with pytest.raises(flow_module.FlowError):
        flow_module.harvest(
            {"key": "f", "type": "fill", "selector": "#a",
             "value": "v", "outputs": {"value": "int"}},
            {"satisfied": True}, {}, {})


# -- dry-run, templates, import/export --------------------------------------------


def test_dry_run_inspects_without_executing():
    definition = _defn([
        {"key": "go", "type": "navigate", "url": "demo"},
        {"key": "g", "type": "approval", "action": "ship",
         "reason": "eyes"},
    ])
    dry = studio_module.dry_run(
        {**definition, "environment": "demo"}, {})
    assert dry["errors"] == []
    assert dry["approvals_needed"] == [
        {"key": "g", "action": "ship", "reason": "eyes"}]
    assert dry["preview"] == ["go", "g"]
    bad = studio_module.dry_run({"environment": "demo",
                                 "steps": [{"key": "a"}]})
    assert bad["errors"] != []


class _FakeExecutor:
    def __init__(self, fail_with=None):
        self.submits = []
        self.fail_with = fail_with

    def submit(self, workflow_id, driver, params):
        if self.fail_with is not None:
            raise self.fail_with
        self.submits.append((workflow_id, driver, params))
        return f"exec-{len(self.submits)}"


def _saved_demo_workflow(store):
    from workbench import studio as studio_module

    wid = store.create_studio_workflow({
        "name": "sched", "description": "",
        "environment": "demo", "env_params": {}})
    store.save_studio_version(wid, {
        "steps": [{"key": "go", "type": "navigate", "url": "demo"}]})
    return wid, studio_module


def test_schedules_create_and_fire_once(tmp_path):
    from workbench.schedules import ScheduleError, ScheduleRunner
    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    try:
        wid, _ = _saved_demo_workflow(store)
        runner = ScheduleRunner(store, _FakeExecutor())
        with pytest.raises(ScheduleError, match="confirm"):
            runner.create({"workflow_id": wid, "max_runs": 1,
                           "expires_in_s": 60})
        sid = runner.create(
            {"workflow_id": wid, "max_runs": 1,
             "expires_in_s": 60, "confirm": True})
        assert runner.tick() == [sid]
        record = store.get_studio_schedule(sid)
        assert record["status"] == "done"
        assert record["runs_fired"] == 1
        assert runner.tick() == []
        assert runner._executor.submits[0][0] == f"studio:{wid}"
    finally:
        store.close()


def test_schedules_bounds_and_stop(tmp_path):
    from workbench.schedules import ScheduleError, ScheduleRunner
    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    try:
        wid, studio_module = _saved_demo_workflow(store)
        runner = ScheduleRunner(store, _FakeExecutor())
        with __import__("pytest").raises(ScheduleError):
            runner.create({"workflow_id": wid, "max_runs": 200,
                           "expires_in_s": 60, "confirm": True})
        with __import__("pytest").raises(ScheduleError):
            runner.create({"workflow_id": wid, "max_runs": 1,
                           "confirm": True})
        gated = store.create_studio_workflow({
            "name": "g", "description": "", "environment": "demo",
            "env_params": {}})
        store.save_studio_version(gated, {
            "steps": [{"key": "go", "type": "navigate",
                       "url": "demo"},
                      {"key": "g", "type": "approval",
                       "action": "x", "reason": "y"}]})
        with __import__("pytest").raises(
                ScheduleError, match="approval"):
            runner.create({"workflow_id": gated, "max_runs": 1,
                           "expires_in_s": 60, "confirm": True})
        sid = runner.create(
            {"workflow_id": wid, "max_runs": 5, "interval_s": 60,
             "expires_in_s": 600, "confirm": True})
        stopped = runner.stop(sid)
        assert stopped["status"] == "stopped"
        assert runner.tick() == []
        assert runner._executor.submits == []
        with __import__("pytest").raises(ScheduleError):
            runner.stop("missing")
    finally:
        store.close()


def test_schedules_expiry_and_busy_and_error(tmp_path):

    from workbench.executor import ExecutorBusyError
    from workbench.schedules import ScheduleRunner
    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    try:
        wid, _ = _saved_demo_workflow(store)
        busy = ScheduleRunner(store, _FakeExecutor(
            fail_with=ExecutorBusyError("full")))
        sid = busy.create(
            {"workflow_id": wid, "max_runs": 1,
             "expires_in_s": 60, "confirm": True})
        assert busy.tick() == []
        assert store.get_studio_schedule(sid)["status"] == "active"
        store.update_studio_schedule(sid, {"next_run_at":
            "2000-01-01T00:00:00+00:00",
            "expires_at": "2000-01-01T00:00:01+00:00"})
        assert busy.tick() == []
        assert store.get_studio_schedule(sid)["status"] == "expired"
        failing = ScheduleRunner(store, _FakeExecutor(
            fail_with=ValueError("boom")))
        sid2 = failing.create(
            {"workflow_id": wid, "max_runs": 1,
             "expires_in_s": 60, "confirm": True})
        assert failing.tick() == []
        record = store.get_studio_schedule(sid2)
        assert record["status"] == "error"
        assert "boom" in record["last_error"]
    finally:
        store.close()


def _live_executor(tmp_path):
    from workbench.executor import Executor
    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    return store, Executor(store, tmp_path / "wb")


def _wait_terminal(store, exec_id, timeout=120.0):
    import time as _time

    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        record = store.get_execution(exec_id)
        if record["status"] not in ("queued", "running"):
            return record
        _time.sleep(0.2)
    raise AssertionError("execution never finished")


def _flow_definition():
    return {
        "variables": [{"name": "word"}],
        "steps": [
            {"key": "go", "type": "navigate", "url": "demo"},
            {"key": "pick", "type": "branch",
             "condition": {"left": "{{word}}", "op": "eq",
                           "right": "Acme"},
             "then": "yes", "else": "no"},
            {"key": "yes", "type": "fill",
             "selector": "#project-name", "value": "{{word}}"},
            {"key": "no", "type": "fill",
             "selector": "#project-name", "value": "Other"},
            {"key": "check", "type": "verify-text",
             "text": "Create Project"},
        ],
    }


def _save_flow(store, definition=None, name="Flow"):
    wid = store.create_studio_workflow({
        "name": name, "description": "",
        "environment": "demo", "env_params": {}})
    store.save_studio_version(wid, definition or _flow_definition())
    return wid


def test_flow_executes_branch_through_guard_and_veritas(tmp_path):
    """Real Chromium, real Guard, real judge: branch routes, the
    untaken arm abstains, the verdict is verified-success."""
    store, executor = _live_executor(tmp_path)
    try:
        wid = _save_flow(store)
        exec_id = executor.submit(
            f"studio:{wid}", "chimera",
            {"variables": {"word": "Acme"}})
        record = _wait_terminal(store, exec_id)
        assert record["verdict"] == "verified-success", record
        by_id = _norm_checks(record)
        assert by_id["02-branch"] is True
        assert by_id["03-fill"] is True
        assert "04-fill" not in by_id
        other = executor.submit(
            f"studio:{wid}", "chimera",
            {"variables": {"word": "Other"}})
        record = _wait_terminal(store, other)
        assert record["verdict"] == "verified-success", record
        by_id = _norm_checks(record)
        assert "03-fill" not in by_id
        assert by_id["04-fill"] is True
    finally:
        store.close()


def _norm_checks(record):
    return {c["check_id"]: (None if c["satisfied"] is None
                            else bool(c["satisfied"]))
            for c in record["checks"]}


def test_flow_loop_and_contract(tmp_path):
    """Loop iterates boundedly (every iteration judged) and a
    Veritas contract judges harvested step outputs."""
    from workbench import studio as studio_module

    store, executor = _live_executor(tmp_path)
    try:
        definition = {
            "variables": [{"name": "i"}],
            "steps": [
                {"key": "go", "type": "navigate", "url": "demo",
                 "outputs": {"url": "str"}},
                {"key": "rep", "type": "loop", "count": 2,
                 "body": ["poke"], "index_var": "i"},
                {"key": "poke", "type": "fill",
                 "selector": "#project-name", "value": "v{{i}}"},
                {"key": "poke2", "type": "fill",
                 "selector": "#project-name", "value": "v1",
                 "outputs": {"value": "str"}},
                {"key": "vc", "type": "verify-contract",
                 "contract": {
                     "name": "value-present", "version": 1,
                     "input": {"v": {"type": "str",
                                     "required": True}},
                     "witnesses": [{"key": "o",
                                    "kind": "studio-outputs",
                                    "target": "vc"}],
                     "predicates": [
                         {"id": "is-v1", "op": "eq",
                          "witness": "o", "path": "v",
                          "value": "v1"}]},
                 "inputs": {"v": "{{steps.poke2.value}}"}},
            ],
        }
        wid = _save_flow(store, definition, name="Loop")
        problems = studio_module.validate_definition(
            {**definition, "environment": "demo"})
        assert problems == [], problems
        exec_id = executor.submit(
            f"studio:{wid}", "chimera", {"variables": {"i": "0"}})
        record = _wait_terminal(store, exec_id)
        assert record["verdict"] == "verified-success", record
        by_id = _norm_checks(record)
        assert by_id["02-loop"] is True
        assert by_id["03-fill"] is True
        assert by_id["05-verify-contract"] is True
    finally:
        store.close()


def test_flow_on_failure_continue_keeps_running(tmp_path):
    """on_failure=continue runs later steps, but the failed check
    still fails the verdict (continue never forgives)."""
    store, executor = _live_executor(tmp_path)
    try:
        definition = {
            "variables": [],
            "steps": [
                {"key": "go", "type": "navigate", "url": "demo"},
                {"key": "maybe", "type": "verify-text",
                 "text": "no-such-text-anywhere",
                 "on_failure": "continue"},
                {"key": "after", "type": "verify-text",
                 "text": "Create Project"},
            ],
        }
        wid = _save_flow(store, definition, name="Cont")
        exec_id = executor.submit(
            f"studio:{wid}", "chimera", {"variables": {}})
        record = _wait_terminal(store, exec_id)
        assert record["verdict"] == "verified-failure", record
        by_id = _norm_checks(record)
        assert by_id["02-verify-text"] is False
        assert by_id["03-verify-text"] is True
    finally:
        store.close()


def test_flow_approval_gate_and_missing_evidence(tmp_path):
    from guard import authz as authz_module
    from workbench import studio as studio_module

    store, executor = _live_executor(tmp_path)
    try:
        definition = _flow_definition()
        definition["steps"] = definition["steps"] + [
            {"key": "gate", "type": "approval", "action": "ship",
             "reason": "eyes"}]
        wid = _save_flow(store, definition, name="Gated")
        with pytest.raises(authz_module.ApprovalRequiredError):
            executor.submit(f"studio:{wid}", "chimera",
                            {"variables": {"word": "Acme"}})
        assert store.count() == 0
        bound = {"task": f"studio:{wid}", "key": "gate"}
        params = {**studio_module.approval_params(
            {"word": "Acme"}, 1), "step": "gate"}
        request_id = executor.authz.request_approval(
            "studio.step_approval", bound, params)
        token = executor.authz.approve(request_id)
        exec_id = executor.submit(
            f"studio:{wid}", "chimera",
            {"variables": {"word": "Acme"},
             "approvals": {"gate": token}})
        record = _wait_terminal(store, exec_id)
        assert record["verdict"] == "verified-success", record
    finally:
        store.close()


def test_flow_missing_evidence_abstains(tmp_path):
    """A contract over a skipped arm's outputs abstains; the run
    reports insufficient-evidence, never success."""
    store, executor = _live_executor(tmp_path)
    try:
        definition = {
            "variables": [{"name": "word"}],
            "steps": [
                {"key": "go", "type": "navigate", "url": "demo"},
                {"key": "pick", "type": "branch",
                 "condition": {"left": "{{word}}", "op": "eq",
                               "right": "Acme"},
                 "then": "yes", "else": "no"},
                {"key": "yes", "type": "fill",
                 "selector": "#project-name", "value": "{{word}}",
                 "outputs": {"value": "str"}},
                {"key": "no", "type": "wait",
                 "condition": "visible", "selector": "#project-name"},
                {"key": "vc", "type": "verify-contract",
                 "contract": {
                     "name": "v", "version": 1,
                     "input": {"v": {"type": "str",
                                     "required": True}},
                     "witnesses": [{"key": "o",
                                    "kind": "studio-outputs",
                                    "target": "vc"}],
                     "predicates": [
                         {"id": "p", "op": "eq", "witness": "o",
                          "path": "v", "value": {"input": "v"}}]},
                 "inputs": {"v": "{{steps.yes.value}}"}},
            ],
        }
        wid = _save_flow(store, definition, name="Abstain")
        exec_id = executor.submit(
            f"studio:{wid}", "chimera",
            {"variables": {"word": "Other"}})
        record = _wait_terminal(store, exec_id)
        assert record["verdict"] == "insufficient-evidence", record
        by_id = _norm_checks(record)
        assert by_id["05-verify-contract"] is None
    finally:
        store.close()


def test_workflows_survive_restart_and_pin_versions(tmp_path):
    from workbench.store import Store

    db = tmp_path / "w.db"
    store = Store(db)
    wid = _save_flow(store)
    store.close()
    reopened = Store(db)
    try:
        record = reopened.get_studio_workflow(wid)
        assert record["current_version"] == 1
        assert len(record["definition"]["steps"]) == 5
        reopened.save_studio_version(wid, {"steps": [
            {"key": "go", "type": "navigate", "url": "demo"}]})
        assert reopened.get_studio_workflow(
            wid)["current_version"] == 2
        pinned = reopened.get_studio_workflow(wid, 1)
        assert len(pinned["definition"]["steps"]) == 5
    finally:
        reopened.close()


def test_templates_validate_and_export_roundtrip():
    for template in studio_module.list_templates():
        definition = {**template["definition"],
                      "environment": template["environment"]}
        assert studio_module.validate_definition(definition) == [], \
            template["id"]
    with pytest.raises(studio_module.StudioError):
        studio_module.get_template("nope")
    exported = studio_module.export_definition(
        "t", "demo", studio_module.get_template(
            "contact-branch")["definition"])
    assert exported["format"] == "chimera-studio/1"
    back = studio_module.import_definition(exported)
    assert back["name"] == "t"
    assert back["environment"] == "demo"
    with pytest.raises(studio_module.StudioError):
        studio_module.import_definition({"format": "nope"})
    with pytest.raises(studio_module.StudioError):
        studio_module.import_definition({**exported, "extra": 1})
