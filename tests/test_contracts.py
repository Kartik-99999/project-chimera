"""Tests for versioned verification contracts (no browser needed)."""

import json

import pytest

from benchmarks import contracts
from benchmarks.contracts import (
    CONTRACT_VERSION,
    CheckResult,
    ContractError,
    VerificationResult,
    default_registry,
    get_contract,
    judge_contract,
    register_contract,
    replay_from_disk,
)


@pytest.fixture()
def registry():
    """An isolated registry restored after each test."""
    saved = dict(contracts._REGISTRY)
    contracts._REGISTRY.clear()
    try:
        yield contracts._REGISTRY
    finally:
        contracts._REGISTRY.clear()
        contracts._REGISTRY.update(saved)


def _judge_ok(snapshot, stages, expected):
    del snapshot, stages, expected
    return {"status": "verified",
            "checks": [{"check_id": "K1", "satisfied": True,
                        "detail": "ok"}]}


def _stages(trace_path):
    del trace_path
    return []


def test_default_registry_binds_all_adapter_judges(registry):
    names = default_registry()
    assert names == ("sauce", "sauce-stress", "flipkart", "wiki",
                     "wikt", "pypi", "bbc", "github", "crates",
                     "weather", "gsearch", "steam", "arxiv", "so",
                     "amazon", "studio")
    assert get_contract("sauce") is not None
    assert get_contract("studio") is not None
    assert get_contract("create-project") is None  # P1-P3 stays separate
    assert get_contract(None) is None
    # Idempotent: re-registering keeps one entry per name.
    assert default_registry() == names


def test_judge_contract_rejects_unknown_contract(registry):
    with pytest.raises(ContractError):
        judge_contract("nope", {}, [], {})


def test_judge_contract_guards_inputs(registry):
    register_contract("t", _judge_ok, _stages)
    with pytest.raises(ContractError):
        judge_contract("t", {}, {}, {})
    with pytest.raises(ContractError):
        judge_contract("t", {}, [], ["not-a-mapping"])
    with pytest.raises(ContractError):
        judge_contract("t", ["not-a-dict"], [], {})


def test_judge_contract_missing_evidence_is_unavailable(registry):
    register_contract("t", _judge_ok, _stages)
    result = judge_contract("t", None, [], {})
    assert result.status == "unavailable"
    assert result.all_satisfied is None
    assert "no snapshot" in result.unavailable_reason
    # Stages alone are enough to proceed (judges read stage states).
    result = judge_contract("t", None, [{"stage": "x"}], {})
    assert result.status == "verified"


def test_judge_contract_binds_snapshot_to_run(registry):
    register_contract("t", _judge_ok, _stages)
    good = {"run_id": "run-1"}
    assert judge_contract("t", good, [], {}, run_id="run-1").status \
        == "verified"
    mismatch = judge_contract(
        "t", {"run_id": "run-2"}, [], {}, run_id="run-1")
    assert mismatch.status == "unavailable"
    assert "run-2" in mismatch.unavailable_reason
    # No binding requested: legacy snapshots without run_id still judge.
    assert judge_contract("t", {"x": 1}, [], {}).status == "verified"


@pytest.mark.parametrize("raw", [
    ["not-a-dict"],
    {"status": "maybe", "checks": []},
    {"status": "verified"},
    {"status": "verified", "checks": {}},
    {"status": "verified", "checks": [{"satisfied": True}]},
    {"status": "verified",
     "checks": [{"check_id": "K", "satisfied": "yes"}]},
    {"status": "verified",
     "checks": [{"check_id": "K", "satisfied": True, "detail": 5}]},
])
def test_judge_contract_rejects_malformed_output(registry, raw):
    register_contract("t", lambda s, g, e: raw, _stages)
    with pytest.raises(ContractError):
        judge_contract("t", {}, [], {})


def test_judge_contract_aggregate_semantics(registry):
    def judge(snapshot, stages, expected):
        del snapshot, stages
        return {"status": "verified", "checks": expected["checks"]}

    register_contract("t", judge, _stages)

    def run(checks):
        return judge_contract("t", {}, [], {"checks": checks})
    assert run([{"check_id": "a", "satisfied": True},
                {"check_id": "b", "satisfied": True}]).all_satisfied \
        is True
    assert run([{"check_id": "a", "satisfied": True},
                {"check_id": "b", "satisfied": False}]).all_satisfied \
        is False
    assert run([]).all_satisfied is None  # verified nothing
    assert run([{"check_id": "a", "satisfied": True},
                {"check_id": "b", "satisfied": None}]).all_satisfied \
        is None  # undecided is not success
    partial = run([{"check_id": "a", "satisfied": True},
                   {"check_id": "b", "satisfied": False},
                   {"check_id": "c", "satisfied": None}])
    assert partial.summary() == {"satisfied": 1, "failed": 1,
                                 "inconclusive": 1}


def test_result_round_trips_and_rejects_versions():
    result = VerificationResult(
        contract="t", contract_version=CONTRACT_VERSION,
        status="verified", all_satisfied=True,
        checks=(CheckResult(check_id="K1", satisfied=True,
                            detail="d", evidence_reference="ref"),),
        snapshot_ref="s.json")
    assert VerificationResult.from_dict(result.to_dict()) == result
    bad = result.to_dict()
    bad["contract_version"] = CONTRACT_VERSION + 99
    with pytest.raises(ContractError):
        VerificationResult.from_dict(bad)
    with pytest.raises(ContractError):
        VerificationResult.from_dict({"contract": "t"})


@pytest.mark.parametrize("mutate", [
    lambda raw: raw.update(contract_version=True),
    lambda raw: raw.update(all_satisfied=False),
])
def test_result_rejects_bool_version_and_inconsistent_aggregate(mutate):
    result = VerificationResult(
        contract="t", contract_version=CONTRACT_VERSION,
        status="verified", all_satisfied=True,
        checks=(CheckResult(check_id="K1", satisfied=True),))
    raw = result.to_dict()
    mutate(raw)
    with pytest.raises(ContractError):
        VerificationResult.from_dict(raw)


def test_result_rejects_aggregate_that_ignores_a_failed_check():
    with pytest.raises(ContractError):
        VerificationResult.from_dict({
            "contract": "t", "contract_version": CONTRACT_VERSION,
            "status": "verified", "all_satisfied": True,
            "checks": [{"check_id": "K1", "satisfied": False}],
        })
    with pytest.raises(ContractError):
        VerificationResult.from_dict({
            "contract": "t", "contract_version": CONTRACT_VERSION,
            "status": "unavailable", "all_satisfied": True,
            "checks": [],
        })


def test_replay_from_disk_unavailable_paths(tmp_path, registry):
    register_contract("t", _judge_ok, _stages)
    missing = replay_from_disk("t", tmp_path / "nope.json", [], {})
    assert missing.status == "unavailable"
    assert "unreadable" in missing.unavailable_reason
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    assert replay_from_disk("t", bad, [], {}).status == "unavailable"
    arr = tmp_path / "arr.json"
    arr.write_text("[1, 2]", encoding="utf-8")
    assert replay_from_disk("t", arr, [], {}).status == "unavailable"


def test_replay_bombs_are_unavailable_not_crashes(tmp_path, registry):
    """G06/M2: oversized and depth-bomb snapshots abstain (replay
    never raises, never OOMs: RecursionError is not a ValueError)."""
    register_contract("t", _judge_ok, _stages)
    big = tmp_path / "big.snapshot.json"
    big.write_text(json.dumps({"run_id": "r", "pad": "x" * (9 * 1024 * 1024)}))
    over = replay_from_disk("t", big, [], {})
    assert over.status == "unavailable"
    assert "exceeds" in over.unavailable_reason
    bomb = tmp_path / "deep.snapshot.json"
    bomb.write_text('{"run_id": "r", "nest": '
                    + '{"nest": ' * 2000 + '[]' + '}' * 2000 + '}')
    result = replay_from_disk("t", bomb, [], {})
    assert result.status == "unavailable"


def test_replay_never_raises(tmp_path, registry):
    """Every replay failure mode is unavailable, never an exception."""
    register_contract("t", _judge_ok, _stages)
    snap = tmp_path / "run-1.snapshot.json"
    snap.write_text('{"run_id": "run-1"}', encoding="utf-8")
    assert replay_from_disk(
        "nope", snap, [], {}).status == "unavailable"
    assert replay_from_disk(
        "t", None, [], {}).status == "unavailable"
    assert replay_from_disk(
        "t", snap, {"not": "a-list"}, {}).status == "unavailable"
    assert replay_from_disk(
        "t", snap, [], ["nope"]).status == "unavailable"

    def _crashing(snapshot, stages, expected):
        raise RuntimeError("judge bug")

    register_contract("boom", _crashing, _stages)
    crashed = replay_from_disk("boom", snap, [], {})
    assert crashed.status == "unavailable"
    assert "judge bug" in crashed.unavailable_reason
    # NUL paths and undecodable bytes are unavailable, not raised.
    assert replay_from_disk("t", "a\x00b", [], {}).status \
        == "unavailable"
    binary = tmp_path / "binary.snapshot.json"
    binary.write_bytes(b"\xff\xfe{\x00}\x00")
    assert replay_from_disk("t", binary, [], {}).status \
        == "unavailable"


def test_register_rejects_rebinding(registry):
    def _other(snapshot, stages, expected):
        return {"status": "verified", "checks": []}

    register_contract("t", _judge_ok, _stages)
    register_contract("t", _judge_ok, _stages)  # identical: no-op
    with pytest.raises(ContractError):
        register_contract("t", _other, _stages)


def test_studio_partial_run_is_inconclusive_not_failure(registry):
    """Sign-off (M4): a flow that stopped early is unverified work,
    not a verified failure. The old inline aggregate labeled it
    verified-failure; the contract aggregate says insufficient
    evidence instead — explicitly, here."""
    default_registry()
    steps = {"steps": [{"order": 1, "type": "click", "label": "a"},
                       {"order": 2, "type": "fill", "label": "b"}]}
    result = judge_contract(
        "studio", {"run_id": "r"},
        [{"order": 1, "type": "click", "status": "passed",
          "satisfied": True, "detail": "ok",
          "evidence": [
              {"kind": "action", "action": "click",
               "selector": "#go", "completed": True,
               "attempt": 1}]}],
        steps,
        run_id="r")
    assert result.status == "verified"
    assert [c.satisfied for c in result.checks] == [True, None]
    # A legacy record (flag, no structured evidence) abstains rather
    # than deciding: the judge never trusts the driver's verdict.
    legacy = judge_contract(
        "studio", {"run_id": "r"},
        [{"order": 1, "satisfied": True, "detail": "ok"}],
        steps,
        run_id="r")
    assert [c.satisfied for c in legacy.checks] == [None, None]
    assert result.all_satisfied is None


def test_replay_from_disk_runs_the_live_code_path(tmp_path, registry):
    """Replay feeds the stored snapshot to the real judge fn."""
    seen = {}

    def judge(snapshot, stages, expected):
        seen["snapshot"] = snapshot
        return {"status": "verified",
                "checks": [{"check_id": "K1", "satisfied": True,
                            "detail": ""}]}

    register_contract("t", judge, _stages)
    snap = tmp_path / "run-1.snapshot.json"
    snap.write_text(json.dumps({"run_id": "run-1", "x": 1}),
                    encoding="utf-8")
    result = replay_from_disk("t", snap, [], {}, run_id="run-1")
    assert result.status == "verified"
    assert result.all_satisfied is True
    assert seen["snapshot"] == {"run_id": "run-1", "x": 1}
    assert result.snapshot_ref == str(snap)
    stale = replay_from_disk("t", snap, [], {}, run_id="run-9")
    assert stale.status == "unavailable"  # run binding holds offline


def test_real_sauce_judge_through_contract(tmp_path, registry):
    """The registry dispatches a real adapter judge end to end."""
    default_registry()
    stages = [
        {"stage": "login", "state": {"logged_in": True}},
        {"stage": "cart", "state": {"reached": True,
                                   "items": [{"name": "A", "qty": "1"}],
                                   "badge": 1}},
        {"stage": "info", "state": {"accepted": True}},
        {"stage": "complete",
         "state": {"confirmation_visible": True,
                   "confirmation_text": "Thank you for your order!"}},
    ]
    expected = {"username": "standard_user", "items": ["A"],
                "sort": "none", "checkout_case": "ok"}
    result = judge_contract("sauce", {"run_id": "r"}, stages,
                            expected, run_id="r")
    assert result.status == "verified"
    assert result.contract_version == CONTRACT_VERSION
    assert [c.check_id for c in result.checks] == ["S1", "S3", "S4",
                                                   "S5"]
