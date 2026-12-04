"""Hostile-evidence fuzz over every registered judge (no browser).

Judges consume page-derived stage data the harness does not control.
Every combination below must end in a verdict, ``unavailable``, or
``ContractError`` — never an unhandled traceback. Runs in under a
second; the corpus is deliberately nasty, not realistic.
"""

import pytest

from benchmarks import contracts as contracts_module
from benchmarks.contracts import ContractError


HOSTILE_STAGES = [
    None, "nope", 42, [None], ["x"], [{}],
    [{"stage": "login"}],
    [{"state": "notadict"}],
    [{"stage": None, "state": None}],
    [{"stage": "login", "state": {"logged_in": "yes"}}],
    [{"stage": ["nested", ["list"]]},
     {"state": {"deep": {"deeper": [1, {"x": object()}]}}}],
    [{"stage": "cart", "state": {"items": "notalist"}}],
    [{"stage": "cart", "state": {"items": [None, 42, "s"]}}],
    [{"stage": "cart", "state": {"items": [{"name": None, "qty": []}]}}],
    [{"stage": "x", "state": {}}] * 5000,
]

HOSTILE_EXPECTED = [
    None, [], "x", {},
    {"pick": "NaN"}, {"pick": -3}, {"pick": 10 ** 9}, {"pick": None},
    {"items": "nope"}, {"items": None},
    {"sort": object()}, {"crate": 12345},
    {"query": {"nested": ["q"]}},
]

HOSTILE_SNAPSHOTS = [
    None, {}, {"run_id": "cond-1"}, {"run_id": 123}, [], "s",
    {"items": [{"x": object()}]},
]


@pytest.fixture(scope="module", autouse=True)
def _registry():
    contracts_module.default_registry()


def _snapshot(raw):
    if isinstance(raw, dict):
        snap = dict(raw)
        snap.setdefault("run_id", "cond-1")
        return snap
    return raw


def test_no_judge_tracebacks_on_hostile_evidence():
    contracts = contracts_module.registered_contracts()
    assert len(contracts) == 16
    for name in contracts:
        for stages in HOSTILE_STAGES:
            for expected in HOSTILE_EXPECTED:
                for raw_snap in HOSTILE_SNAPSHOTS:
                    try:
                        contracts_module.judge_contract(
                            name, _snapshot(raw_snap), stages,
                            expected, run_id="cond-1")
                    except ContractError:
                        pass  # explicit refusal: the fail-closed path
                    except Exception as exc:  # noqa: BLE001 — probing
                        raise AssertionError(
                            f"{name} traceback on hostile input: "
                            f"{type(exc).__name__}: {exc}") from exc


def test_crashing_judge_becomes_contract_error():
    def _boom(snapshot, stages, expected):
        raise RuntimeError("judge bug")

    contracts_module.register_contract("boom-probe", _boom,
                                       lambda trace: [])
    try:
        with pytest.raises(ContractError, match="judge crashed"):
            contracts_module.judge_contract(
                "boom-probe", {"run_id": "cond-1"}, [], {},
                run_id="cond-1")
    finally:
        contracts_module._REGISTRY.pop("boom-probe", None)
