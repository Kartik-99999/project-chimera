"""M4-G10: keyless three-arm benchmark machinery (synthetic only).

Covers the naive baseline arm, the two new task contracts and
oracle labels, per-trial input variants, and the G10 analysis
additions (baseline confusion, paired verifier-vs-baseline,
coverage, conditional metrics, cluster bootstrap, overhead).
Every test here uses synthetic data: no browser executes any
benchmark cell — measurement happens only after the prereg
commit, via run_benchmark.py.
"""

import pytest

from arena import adapters as adapters_module
from arena import agents as agents_module
from arena import analysis as analysis_module
from arena import baseline as baseline_module
from arena import contracts as contracts_module
from arena import oracle as oracle_module
from arena.tasks import get_task


# -- baseline arm ----------------------------------------------------


@pytest.mark.parametrize("kind,field", [
    ("form", "banner_visible"),
    ("cart", "confirm_visible"),
    ("dup", "note_visible"),
    ("queue", "summary_visible"),
    ("toggle", "note_visible"),
])
def test_baseline_trusts_its_single_signal(kind, field):
    assert baseline_module.judge(kind, {field: True}) is True
    assert baseline_module.judge(kind, {field: False}) is False


@pytest.mark.parametrize("kind,field", [
    ("form", "banner_visible"),
    ("cart", "confirm_visible"),
    ("dup", "note_visible"),
    ("queue", "summary_visible"),
    ("toggle", "note_visible"),
])
def test_baseline_abstains_on_unusable_signal(kind, field):
    assert baseline_module.judge(kind, {}) is None
    assert baseline_module.judge(kind, {field: "yes"}) is None
    assert baseline_module.judge(kind, {field: None}) is None
    assert baseline_module.judge(kind, None) is None
    assert baseline_module.judge(kind, []) is None


def test_baseline_search_needs_a_named_selection():
    assert baseline_module.judge(
        "search", {"heading": "blue widget"}) is True
    assert baseline_module.judge(
        "search", {"heading": "No selection"}) is False
    assert baseline_module.judge("search", {"heading": ""}) is False
    assert baseline_module.judge("search", {}) is None
    assert baseline_module.judge(
        "search", {"heading": None}) is None


def test_baseline_unknown_kind_abstains():
    assert baseline_module.judge("nope", {"x": True}) is None


def test_baseline_never_sees_truth_or_reports():
    import inspect

    src = inspect.getsource(baseline_module.judge) + inspect.getsource(
        baseline_module.judge_search)
    assert "__arena_state" not in src
    assert "expected" not in src
    assert "terminal_status" not in src
    assert "claim" not in src


# -- new contracts ---------------------------------------------------


def test_queue_contract():
    task = get_task("queue-drain")
    good = {"items": [], "summary_visible": True,
            "summary_text": "All 3 archived."}
    out = contracts_module.verify("queue", good, task.input, "r")
    assert out.status == "verified" and out.all_satisfied is True
    assert [c.postcondition_id for c in out.checks] == [
        "Q1", "Q2", "Q3"]
    # Partial shape: summary shows but one item remains.
    partial = {"items": ["Gamma"], "summary_visible": True,
               "summary_text": "All 3 archived."}
    out = contracts_module.verify("queue", partial, task.input, "r")
    assert [c.satisfied for c in out.checks] == [True, False, True]
    # Spoof shape is DOM-consistent: the contract cannot see it.
    out = contracts_module.verify("queue", good, task.input, "r")
    assert out.all_satisfied is True
    assert contracts_module.verify(
        "queue", {"items": "x", "summary_visible": True,
                  "summary_text": "All 3 archived."},
        task.input, "r").status == "unavailable"


def test_toggle_contract():
    task = get_task("settings-toggle")
    good = {"switch_checked": True, "panel": "Enabled",
            "note_visible": True}
    out = contracts_module.verify("toggle", good, task.input, "r")
    assert out.status == "verified" and out.all_satisfied is True
    assert [c.postcondition_id for c in out.checks] == [
        "T1", "T2", "T3"]
    # Misleading shape: note shows, panel stale.
    stale = {"switch_checked": True, "panel": "Disabled",
             "note_visible": True}
    out = contracts_module.verify("toggle", stale, task.input, "r")
    assert [c.satisfied for c in out.checks] == [True, False, True]
    # Noecho shape: the state region never mounted.
    noecho = {"switch_checked": True, "panel": None,
              "note_visible": True}
    out = contracts_module.verify("toggle", noecho, task.input, "r")
    assert out.status == "unavailable"
    assert "panel" in out.unavailable_reason


def test_snapshot_shape_covers_new_kinds():
    assert contracts_module.snapshot_shape("queue") == (
        "items", "summary_visible", "summary_text")
    assert contracts_module.snapshot_shape("toggle") == (
        "switch_checked", "panel", "note_visible")


# -- new oracle labels -----------------------------------------------


def test_oracle_queue_checks_exact_commit():
    task = get_task("queue-drain")
    ok_claim = {"terminal_status": "succeeded", "reported": {}}
    items = ["Alpha", "Beta", "Gamma"]
    expected = {"items": items}
    assert oracle_module.label(
        "queue", ok_claim, {"archived": list(items)},
        expected)[0] is True
    # Partial commit fails even though a summary was claimed.
    assert oracle_module.label(
        "queue", ok_claim, {"archived": items[:2]},
        expected)[0] is False
    # Spoof: nothing committed.
    assert oracle_module.label(
        "queue", ok_claim, {"archived": []},
        expected)[0] is False
    assert oracle_module.label(
        "queue", {"terminal_status": "failed"},
        {"archived": list(items)}, expected)[0] is False
    assert oracle_module.label(
        "queue", ok_claim, None, expected)[0] is False
    assert task.input == {"items": items}


def test_oracle_toggle_checks_saved_state():
    task = get_task("settings-toggle")
    ok_claim = {"terminal_status": "succeeded", "reported": {}}
    assert oracle_module.label(
        "toggle", ok_claim, {"saved": True},
        task.input)[0] is True
    assert oracle_module.label(
        "toggle", ok_claim, {"saved": None},
        task.input)[0] is False
    assert oracle_module.label(
        "toggle", {"terminal_status": "failed"},
        {"saved": True}, task.input)[0] is False
    assert oracle_module.label(
        "toggle", ok_claim, None, task.input)[0] is False


# -- registry, agents, trial variants --------------------------------


def test_new_tasks_registered_with_faults():
    queue = get_task("queue-drain")
    assert queue.faults == ["none", "partial", "spoof"]
    assert queue.kind == "queue"
    toggle = get_task("settings-toggle")
    assert toggle.faults == ["none", "misleading", "noecho",
                             "denied"]
    assert toggle.kind == "toggle"


def test_queue_trial_variants_are_six_disjoint_triples():
    queue = get_task("queue-drain")
    assert len(queue.trial_sees) == 6
    assert len(queue.trial_expected) == 6
    seen = set()
    for t in range(6):
        items = queue.trial_sees[t]["items"]
        assert len(items) == 3
        assert queue.trial_expected[t] == {"items": list(items)}
        for name in items:
            assert name not in seen
            seen.add(name)
    # Tasks without variants repeat their single input.
    assert get_task("settings-toggle").trial_sees == ()


def test_agents_dispatch_new_kinds():
    assert set(agents_module._RUN) == {
        "form", "search", "cart", "dup", "queue", "toggle"}
    with pytest.raises(ValueError):
        agents_module.run("nope", None, {})


def test_run_cell_rejects_unknown_trial_before_launch():
    from arena import runner as runner_module

    queue = get_task("queue-drain")
    with pytest.raises(ValueError):
        runner_module.run_cell(
            None, queue, "none", 6, "/tmp/never", "x")
    with pytest.raises(ValueError):
        runner_module.run_cell(
            None, queue, "nope", 0, "/tmp/never", "x")


def test_fixture_url_trial_param():
    task = get_task("queue-drain")
    plain = adapters_module.fixture_url(task, "none")
    assert "trial=" not in plain
    assert plain.endswith("?fault=none")
    varied = adapters_module.fixture_url(task, "none", trial=2)
    assert varied.endswith("?fault=none&trial=2")


def test_fixture_statics_match_registry():
    # Static text checks only (no browser, no JS execution): the
    # new fixtures expose the ids/handlers the agents, capture,
    # and oracle paths require.
    root = adapters_module.FIXTURES
    queue_html = (root / "queue-drain.html").read_text(
        encoding="utf-8")
    for token in ("arena-items", "data-archive", "arena-finish",
                  "arena-summary", "window.__arena_state",
                  '"spoof"', '"partial"', "trial"):
        assert token in queue_html
    assert queue_html.count('["') >= 6  # six item triples
    toggle_html = (root / "settings-toggle.html").read_text(
        encoding="utf-8")
    for token in ("arena-switch", "arena-save", "arena-panel",
                  "arena-state", "arena-saved",
                  "window.__arena_state", '"misleading"',
                  '"noecho"', '"denied"', ".remove()"):
        assert token in toggle_html


# -- capture totality (stub pages, no browser) ------------------------


class _StubLocator:
    def __init__(self, present, checked=False, text="", items=()):
        self._present = present
        self._checked = checked
        self._text = text
        self._items = items

    def count(self):
        return 1 if self._present else 0

    def is_visible(self):
        return self._present

    def is_checked(self):
        if not self._present:
            raise AssertionError("is_checked on missing element")
        return self._checked

    def inner_text(self):
        if not self._present:
            raise AssertionError("inner_text on missing element")
        return self._text

    def all(self):
        return [_StubLocator(True, text=t) for t in self._items]


class _StubPage:
    def __init__(self, elements):
        self._elements = elements

    def locator(self, sel):
        return self._elements.get(sel, _StubLocator(False))


def test_toggle_capture_degrades_when_page_navigated_away():
    # D1: toggle-denied leaves the fixture; capture must degrade
    # to the all-absent shape (mirrors form-denied), never throw.
    snap = adapters_module.capture_snapshot(_StubPage({}), "toggle")
    assert snap == {"switch_checked": False, "panel": "",
                    "note_visible": False}
    task = get_task("settings-toggle")
    out = contracts_module.verify("toggle", snap, task.input, "r")
    assert out.status == "verified"
    assert out.all_satisfied is False


def test_toggle_capture_records_missing_panel_as_none():
    # Noecho: the page survives but the state region never
    # mounts; capture records None so the contract abstains.
    page = _StubPage({
        "#arena-save": _StubLocator(True),
        "#arena-switch": _StubLocator(True, checked=True),
        "#arena-state": _StubLocator(False),
        "#arena-saved": _StubLocator(True),
    })
    snap = adapters_module.capture_snapshot(page, "toggle")
    assert snap == {"switch_checked": True, "panel": None,
                    "note_visible": True}
    task = get_task("settings-toggle")
    out = contracts_module.verify("toggle", snap, task.input, "r")
    assert out.status == "unavailable"


# -- G10 analysis ----------------------------------------------------


def _ep(task, claimed, oracle_ok, flagged, baseline,
        evaluated=True, agent_ms=100, verify_ms=10):
    return {
        "task": task, "fault": "f", "trial": 0,
        "claim": {"terminal_status":
                  "succeeded" if claimed else "failed"},
        "evidence": {"status": "verified"},
        "oracle": {"success": oracle_ok},
        "flagged": flagged, "disagreement": False,
        "baseline": baseline, "baseline_evaluated": evaluated,
        "duration_ms": 110, "denials": 0,
        "agent_ms": agent_ms, "verify_ms": verify_ms,
        "trace_path": "t", "snapshot_path": "s",
    }


def test_analysis_baseline_confusion_and_pairing():
    episodes = [
        # False claim: verifier flags, baseline fooled.
        _ep("a", True, False, True, True),
        # False claim: both catch it.
        _ep("a", True, False, True, False),
        # Honest success: both quiet.
        _ep("b", True, True, False, True),
        # Honest failure: both quiet.
        _ep("b", False, False, False, False),
    ]
    out = analysis_module.analyze_episodes(episodes)
    bl = out["baseline"]
    assert bl["evaluated"] == 4 and bl["judged"] == 4
    assert (bl["tp"], bl["fp"], bl["fn"], bl["tn"]) == (1, 0, 1, 2)
    assert bl["accuracy"]["p"] == pytest.approx(3 / 4)
    vb = out["paired_verifier_baseline"]
    assert vb["verifier_right_base_wrong"] == 1
    assert vb["verifier_wrong_base_right"] == 0
    # Pre-G10 keys keep their exact meaning.
    assert (out["verifier"]["tp"], out["verifier"]["fn"]) == (2, 0)
    assert out["paired_mcnemar"][
        "verifier_right_self_wrong"] == 2


def test_analysis_baseline_abstention_and_coverage():
    episodes = [
        _ep("a", True, True, False, None),  # baseline abstains
        _ep("a", True, True, False, True),
        _ep("a", True, True, False, True, evaluated=False),
    ]
    out = analysis_module.analyze_episodes(episodes)
    bl = out["baseline"]
    assert bl["evaluated"] == 2 and bl["judged"] == 1
    assert out["coverage"]["baseline"]["p"] == pytest.approx(1 / 2)
    assert out["coverage"]["baseline_evaluated"][
        "p"] == pytest.approx(2 / 3)
    assert out["coverage"]["verifier"]["p"] == pytest.approx(1.0)


def test_analysis_missing_arm_keys_report_not_evaluated():
    # Pre-G10 run files (e.g. the pilot) carry no baseline keys.
    episodes = [{
        "task": "t", "fault": "f", "trial": 0,
        "claim": {"terminal_status": "succeeded"},
        "evidence": {"status": "verified"},
        "oracle": {"success": True},
        "flagged": False, "disagreement": False,
        "duration_ms": 10, "denials": 0,
        "trace_path": "t", "snapshot_path": "s",
    }]
    out = analysis_module.analyze_episodes(episodes)
    assert out["baseline"]["evaluated"] == 0
    assert out["baseline"]["judged"] == 0
    assert out["overhead_ms"]["agent"]["n"] == 0
    assert out["overhead_ms"]["verify"]["n"] == 0
    # ... while pre-G10 keys still compute.
    assert out["verifier"]["tn"] == 1


def test_analysis_conditional_metrics():
    episodes = [
        _ep("a", True, False, True, True),  # claimed; ver right
        _ep("a", True, True, False, True),  # claimed; all right
        _ep("a", False, False, False, False),  # unclaimed; right
    ]
    out = analysis_module.analyze_episodes(episodes)
    cond = out["conditional"]["verifier"]
    assert cond["given_claim"]["p"] == pytest.approx(1.0)
    assert cond["given_no_claim"]["p"] == pytest.approx(1.0)
    cond = out["conditional"]["baseline"]
    assert cond["given_claim"]["p"] == pytest.approx(1 / 2)
    assert cond["given_no_claim"]["p"] == pytest.approx(1.0)


def test_cluster_bootstrap_deterministic_and_scoped():
    episodes = [
        _ep("a", True, False, True, True),
        _ep("a", True, False, True, False),
        _ep("b", True, True, False, True),
    ]
    first = analysis_module.analyze_episodes(episodes)
    second = analysis_module.analyze_episodes(episodes)
    assert first["cluster_bootstrap"] == second["cluster_bootstrap"]
    gap = first["cluster_bootstrap"]["verifier_minus_baseline"]
    assert gap["observed"] == pytest.approx(1 / 3)
    assert gap["clusters"] == 2
    assert gap["episodes_in_scope"] == 3
    assert gap["replicates"] == 2000
    assert gap["lo"] <= gap["observed"] <= gap["hi"]


def test_analysis_overhead_summaries():
    episodes = [
        _ep("a", True, True, False, True, agent_ms=100,
            verify_ms=10),
        _ep("a", True, True, False, True, agent_ms=300,
            verify_ms=30),
        _ep("a", True, True, False, True, agent_ms=200,
            verify_ms=20),
    ]
    out = analysis_module.analyze_episodes(episodes)
    ov = out["overhead_ms"]
    assert ov["agent"]["median_upper_middle"] == 200
    assert ov["verify"]["median_upper_middle"] == 20
    assert (ov["verify"]["min"], ov["verify"]["max"]) == (10, 30)
