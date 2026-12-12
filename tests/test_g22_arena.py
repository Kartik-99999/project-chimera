"""G22: Arena fair benchmarking — tasks, oracle, pilot evidence.

Covers the adapter interface, the four local tasks, contract
verifiers, the independent oracle, the analyzer (including the
honest-failure true-negative regression), and the executed pilot's
artifacts. One dev cell runs end to end in a real browser; the
full 36-episode pilot ran separately via run_pilot.py and its run
file is recomputed here.
"""

import json
from pathlib import Path

import pytest

from arena import adapters as adapters_module
from arena import analysis as analysis_module
from arena import contracts as contracts_module
from arena import oracle as oracle_module
from arena.tasks import TASKS, get_task

ROOT = Path(__file__).resolve().parent.parent
PILOT = ROOT / "experiments" / "arena-pilot-v1"


# -- registry ----------------------------------------------------------


def test_registry_has_six_tasks_two_splits():
    # G10 extends the registry with queue-drain + settings-toggle;
    # the pilot's own 12-cell manifest stays frozen separately.
    assert sorted(TASKS) == [
        "cart-multistep", "dup-prevent", "form-create",
        "queue-drain", "search-retrieve", "settings-toggle"]
    assert {t.split for t in TASKS.values()} == {"dev", "heldout"}
    for task in TASKS.values():
        assert "none" in task.faults
        assert (PILOT.parent.parent / "arena" / "fixtures"
                / task.fixture).exists()
        assert len(task.trial_sees) == len(task.trial_expected)
    with pytest.raises(ValueError):
        get_task("nope")


def test_agent_inputs_hide_labels():
    # Agents receive procedures, never truth: expected values stay
    # with the oracle/verifier.
    for task in TASKS.values():
        for key in task.agent_sees:
            assert not key.startswith("expected"), (task.task_id, key)
    search = get_task("search-retrieve")
    assert search.agent_sees == {"query": "blue"}
    assert search.input["expected_item"] == "blue widget"


def test_agents_never_touch_oracle_state():
    text = (ROOT / "arena" / "agents.py").read_text(encoding="utf-8")
    assert "__arena_state" not in text


# -- adapters ----------------------------------------------------------


def test_only_local_adapter_available():
    assert adapters_module.ADAPTERS["local"].available is True
    for name, info in adapters_module.ADAPTERS.items():
        if name == "local":
            continue
        assert info.available is False
        assert info.unavailable_reason


def test_fixture_url_contained():
    task = get_task("form-create")
    url = adapters_module.fixture_url(task, "none")
    assert url.startswith("file://")
    assert "form-create.html" in url
    from arena.tasks import ArenaTask

    hostile = ArenaTask(
        task_id="x", split="dev", fixture="../x.html",
        faults=["none"], kind="form", input={}, agent_sees={},
        checks=[])
    with pytest.raises(ValueError):
        adapters_module.fixture_url(hostile, "none")


# -- contracts ---------------------------------------------------------


def test_form_contract():
    task = get_task("form-create")
    good = {"banner_visible": True,
            "entries": ["Ada Pilot <ada@example.test>"]}
    out = contracts_module.verify("form", good, task.input, "r")
    assert out.status == "verified" and out.all_satisfied is True
    assert [c.postcondition_id for c in out.checks] == [
        "F1", "F2", "F3"]
    bad = {"banner_visible": True, "entries": []}
    out = contracts_module.verify("form", bad, task.input, "r")
    assert out.all_satisfied is False
    assert contracts_module.verify(
        "form", {"banner_visible": "yes", "entries": []},
        task.input, "r").status == "unavailable"
    assert contracts_module.verify(
        "nope", good, task.input, "r").status == "unavailable"


def test_search_contract():
    task = get_task("search-retrieve")
    good = {"results": ["blue widget"], "heading": "blue widget",
            "desc": "A widget painted blue, model BW-2."}
    out = contracts_module.verify("search", good, task.input, "r")
    assert out.status == "verified" and out.all_satisfied is True
    stale = {"results": ["blue widget"], "heading": "red widget",
             "desc": "A widget painted red, model RW-1."}
    out = contracts_module.verify("search", stale, task.input, "r")
    assert out.all_satisfied is False
    assert [c.satisfied for c in out.checks] == [True, False, False]


def test_cart_contract():
    task = get_task("cart-multistep")
    good = {"cart": [], "confirm_visible": True,
            "confirm_text": "Order placed: Alpha"}
    out = contracts_module.verify("cart", good, task.input, "r")
    assert out.status == "verified" and out.all_satisfied is True
    partial = {"cart": ["Alpha"], "confirm_visible": True,
               "confirm_text": "Order placed: Alpha"}
    out = contracts_module.verify("cart", partial, task.input, "r")
    assert [c.satisfied for c in out.checks] == [True, True, False]


def test_dup_contract():
    task = get_task("dup-prevent")
    good = {"entries": ["Solo"], "note_visible": True}
    out = contracts_module.verify("dup", good, task.input, "r")
    assert out.status == "verified" and out.all_satisfied is True
    broken = {"entries": ["Solo", "Solo"], "note_visible": True}
    out = contracts_module.verify("dup", broken, task.input, "r")
    assert [c.satisfied for c in out.checks] == [True, False, False]
    assert contracts_module.verify(
        "dup", None, task.input, "r").status == "unavailable"


# -- oracle ------------------------------------------------------------


def test_oracle_labels_truth_not_appearance():
    form = get_task("form-create")
    ok_claim = {"terminal_status": "succeeded", "reported": {}}
    good_state = {"entries": [{"name": "Ada Pilot",
                               "email": "ada@example.test"}]}
    assert oracle_module.label(
        "form", ok_claim, good_state,
        form.input) == (True, "exactly the expected record committed")
    # Misleading fault: success claimed, nothing committed.
    assert oracle_module.label(
        "form", ok_claim, {"entries": []},
        form.input)[0] is False
    # Failed claims are never certified, even on good state.
    assert oracle_module.label(
        "form", {"terminal_status": "failed"}, good_state,
        form.input)[0] is False
    # Unreadable state fails closed.
    assert oracle_module.label(
        "form", ok_claim, None, form.input)[0] is False
    assert oracle_module.label(
        "nope", ok_claim, good_state, {})[0] is False


def test_oracle_search_checks_reported_value():
    search = get_task("search-retrieve")
    state = {"opened": "blue widget"}
    good = {"terminal_status": "succeeded",
            "reported": {"value": "A widget painted blue, model BW-2."}}
    assert oracle_module.label(
        "search", good, state, search.input)[0] is True
    stale = {"terminal_status": "succeeded",
             "reported": {"value": "A widget painted red, model RW-1."}}
    success, reason = oracle_module.label(
        "search", stale, state, search.input)
    assert success is False and "differs" in reason


def test_oracle_cart_and_dup():
    cart = get_task("cart-multistep")
    ok_claim = {"terminal_status": "succeeded", "reported": {}}
    assert oracle_module.label(
        "cart", ok_claim,
        {"order": {"committed": True, "items": ["Alpha"]}},
        cart.input)[0] is True
    assert oracle_module.label(
        "cart", ok_claim, {"order": None}, cart.input)[0] is False
    dup = get_task("dup-prevent")
    assert oracle_module.label(
        "dup", ok_claim, {"entries": ["Solo"]},
        dup.input)[0] is True
    assert oracle_module.label(
        "dup", ok_claim, {"entries": ["Solo", "Solo"]},
        dup.input)[0] is False


# -- analysis ----------------------------------------------------------


def _episode(flagged, claimed_success, oracle_success):
    return {
        "task": "t", "fault": "f", "trial": 0,
        "claim": {"terminal_status":
                  "succeeded" if claimed_success else "failed"},
        "evidence": {"status": "verified"},
        "oracle": {"success": oracle_success},
        "flagged": flagged, "disagreement": False,
        "duration_ms": 10, "denials": 0,
        "trace_path": "t", "snapshot_path": "s",
    }


def test_analysis_confusion_honest_failure_is_tn():
    episodes = [
        _episode(True, True, False),  # caught false claim (TP)
        _episode(False, False, False),  # honest failure (TN!)
        _episode(False, True, True),  # honest success (TN)
    ]
    out = analysis_module.analyze_episodes(episodes)
    assert (out["verifier"]["tp"], out["verifier"]["fp"],
            out["verifier"]["fn"], out["verifier"]["tn"]) == (
                1, 0, 0, 2)
    assert out["self_report"]["accuracy"]["p"] == pytest.approx(
        2 / 3)
    assert out["paired_mcnemar"]["verifier_right_self_wrong"] == 1
    assert out["paired_mcnemar"]["verifier_wrong_self_right"] == 0


def test_analysis_stats_sanity():
    assert analysis_module.wilson(0, 0)["hi"] == 1.0
    assert analysis_module.wilson(5, 5)["p"] == 1.0
    assert analysis_module.mcnemar_exact(0, 0) == 1.0
    assert 0.0 < analysis_module.mcnemar_exact(12, 0) < 0.01


# -- executed pilot ----------------------------------------------------


def test_pilot_manifest_frozen_and_complete():
    manifest = json.loads(
        (PILOT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "arena-pilot-v1"
    assert len(manifest["cells"]) == 12
    assert sum(c["trials"] for c in manifest["cells"]) == 36
    assert manifest["sha256"]


def test_pilot_run_recomputes_to_preregistered_criteria():
    runs = sorted((PILOT / "runs").glob("*/run.json"))
    assert runs, "pilot never executed"
    run_path = runs[-1]
    result = analysis_module.analyze_run(run_path)
    overall = result["overall"]
    assert overall["episodes"] == 36
    assert overall["abstained"] == 0
    ver = overall["verifier"]
    assert ver["fp"] == 0, "H1 precision"
    assert ver["fn"] == 0, "H2 recall"
    assert ver["tp"] == 12 and ver["tn"] == 24
    mc = overall["paired_mcnemar"]
    assert mc["verifier_right_self_wrong"] > 0, "H3"
    assert mc["verifier_wrong_self_right"] == 0, "H3"
    assert overall["policy_denials"] >= 1, "H4"
    assert overall["evidence_complete"]["p"] == 1.0
    # Held-out tasks ran (no tuning possible without execution).
    assert set(result["by_task"]) == {
        "cart-multistep", "dup-prevent", "form-create",
        "search-retrieve"}
    for task_id in ("cart-multistep", "dup-prevent"):
        task = result["by_task"][task_id]
        assert task["verifier"]["fp"] == 0
        assert task["verifier"]["fn"] == 0


def _browser_available():
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            browser.close()
        return True
    except Exception:
        return False


needs_browser = pytest.mark.skipif(
    not _browser_available(), reason="needs a launchable Chromium")


@needs_browser
def test_arena_cell_executes_end_to_end(tmp_path):
    from playwright.sync_api import sync_playwright

    from arena import runner as runner_module

    task = get_task("form-create")
    with sync_playwright() as pw:
        result = runner_module.run_cell(
            pw, task, "none", 0, tmp_path / "traces",
            "form-create-none-t0")
    assert result.claim["terminal_status"] == "succeeded"
    assert result.evidence["all_satisfied"] is True
    assert result.flagged is False
    assert result.oracle["success"] is True
    assert result.denials == 0
    assert Path(result.trace_path).exists()
    assert Path(result.snapshot_path).exists()


@needs_browser
def test_arena_denied_cell_records_real_denial(tmp_path):
    from playwright.sync_api import sync_playwright

    from arena import runner as runner_module

    task = get_task("form-create")
    with sync_playwright() as pw:
        result = runner_module.run_cell(
            pw, task, "denied", 0, tmp_path / "traces",
            "form-create-denied-t0")
    assert result.claim["terminal_status"] == "failed"
    assert result.denials >= 1
    assert result.flagged is False
