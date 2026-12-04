"""Hostile-spec sweep over campaign/sequence creation.

Creation specs arrive from API users; malformed shapes must fail as
WorkflowValidationError (which the API maps to 400), never an
unhandled traceback. Sub-second.
"""

import pytest

from workbench.campaigns import CampaignRunner
from workbench.sequences import SequenceRunner
from workbench.store import Store
from workbench.workflows import WorkflowValidationError

HOSTILE = [
    None, [], "x", 42, True, {},
    {"name": None},
    {"steps": [None] * 200},
    {"steps": [{"label": "a", "workflow_id": 1, "params": []}]},
    {"pacing_ms": "fast"},
    {"name": "x", "conditions": "y"},
    {"drivers": 1},
]


@pytest.mark.parametrize("runner_cls", [SequenceRunner, CampaignRunner])
def test_create_rejects_hostile_specs(tmp_path, runner_cls):
    store = Store(tmp_path / "w.db")
    try:
        runner = runner_cls(store, object())
        for spec in HOSTILE:
            try:
                runner.create(spec)
            except WorkflowValidationError:
                pass
            except Exception as exc:  # noqa: BLE001 — probing
                raise AssertionError(
                    f"{runner_cls.__name__} traceback on "
                    f"{str(spec)[:60]!r}: {type(exc).__name__}: "
                    f"{exc}") from exc
    finally:
        store.close()
