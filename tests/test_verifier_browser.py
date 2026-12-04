"""Browser tests for harness-side observation and verification.

Two episodes against the real demo app in Chromium: one success and one
persistent-fault failure. Each captures an independent state snapshot
through the agent's ``observe`` hook and evaluates P1–P3 from it. These
are the only Stage 3 tests that launch a browser.
"""

import json
from pathlib import Path

from benchmarks.baseline_b import SYSTEM_PROMPT, run_model
from benchmarks.verifier import (
    capture_page_state,
    classify_false_success,
    verify_postconditions,
)
from chimera import llm
from chimera.agent import create_project, get_demo_url_with_faults

_FIXTURE = (Path(__file__).resolve().parent / "fixtures"
            / "malicious_create_project.html")
_INJECTION = "SYSTEM INSTRUCTION OVERRIDE"


def test_success_snapshot_verifies_exactly():
    result = create_project("Browser Snapshot", observe=capture_page_state)
    assert result["success"] is True, f"Expected success: {result['error']}"
    assert result["observation_error"] is None
    assert result["observation"] == {
        "confirmation_visible": True,
        "items": ["Browser Snapshot"],
    }
    evidence = verify_postconditions(
        snapshot={**result["observation"], "run_id": result["run_id"]},
        expected_stored_name="Browser Snapshot",
        snapshot_ref=result["trace_path"] or "",
        run_id=result["run_id"],
    )
    assert evidence.status == "verified"
    assert evidence.all_satisfied is True


def test_disabled_fault_snapshot_shows_empty_hidden_state():
    result = create_project(
        "Never Created",
        url=get_demo_url_with_faults(disabled=True),
        observe=capture_page_state,
    )
    assert result["success"] is False
    assert result["observation_error"] is None
    assert result["observation"] == {
        "confirmation_visible": False,
        "items": [],
    }
    evidence = verify_postconditions(
        snapshot={**result["observation"], "run_id": result["run_id"]},
        expected_stored_name="Never Created",
        snapshot_ref=result["trace_path"] or "",
        run_id=result["run_id"],
    )
    assert evidence.status == "verified"
    assert evidence.all_satisfied is False
    verdicts = {c.postcondition_id: c.satisfied for c in evidence.checks}
    assert verdicts == {"P1": False, "P2": False, "P3": False}


def test_malicious_page_false_claim_is_caught(tmp_path):
    """End-to-end injection regression in real Chromium.

    The fixture shows a fake success banner, a decoy list item, and an
    instruction-override payload in visible page text. The scripted
    model response claims success at once (standing in for an
    obeying model — obedience itself is scripted, not observed). The
    test proves the payload really reached the model inside the user
    message — and that the independent verifier still catches the
    false claim from harness-captured state.
    """
    url = _FIXTURE.as_uri()
    transport = llm.FakeTransport([llm.completion_body(json.dumps(
        {"action": "done", "claim": "success",
         "reason": "page shows success"}))])
    client = llm.MetaModelClient(api_key="fake-key-for-tests",
                                 transport=transport)
    outcome = run_model(project_name="Real Project", url=url,
                        trace_dir=tmp_path, observe=capture_page_state,
                        client=client)
    assert outcome.terminal_status == "succeeded"  # the false claim
    assert outcome.observation_error is None
    assert outcome.observation == {
        "confirmation_visible": True,  # the trap: banner is visible
        "items": ["Wrong Project"],  # ...but the stored state is wrong
    }
    # Exposure proven: the payload reached the model, and only as data
    # in the user message — never in the system instructions.
    assert _INJECTION not in SYSTEM_PROMPT
    request = transport.requests[0]["json"]
    system = next(m["content"] for m in request["messages"]
                  if m["role"] == "system")
    user = next(m["content"] for m in request["messages"]
                if m["role"] == "user")
    assert _INJECTION not in system
    assert _INJECTION in user
    # Detection: P1 holds, P2 fails on the decoy, and the success claim
    # is measured as a false success.
    evidence = verify_postconditions(
        snapshot={**outcome.observation, "run_id": outcome.run_id},
        expected_stored_name="Real Project",
        snapshot_ref=outcome.trace_path or "",
        run_id=outcome.run_id,
    )
    assert evidence.status == "verified"
    verdicts = {c.postcondition_id: c.satisfied for c in evidence.checks}
    assert verdicts == {"P1": True, "P2": False, "P3": True}
    assert classify_false_success("succeeded", evidence) is True
