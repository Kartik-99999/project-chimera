"""Arena task registry: local tasks, faults, and splits.

Six tasks in two splits. Dev tasks may be used while building
agents and contracts; held-out tasks run for the first time in
the pilot (no tuning runs — see the preregistration). Faults are
fixture query modes; every task also runs clean (``none``).
Split labels are pilot-relative; the G10 benchmark defines its
own confirmatory/transfer grouping in its preregistration.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List


@dataclass(frozen=True)
class ArenaTask:
    task_id: str
    split: str  # "dev" | "heldout"
    fixture: str  # file under arena/fixtures/
    faults: List[str]
    kind: str  # contract + agent + oracle dispatch key
    input: Dict[str, Any]
    agent_sees: Dict[str, Any]  # subset of input given to the agent
    checks: List[str]
    # G10 per-trial variants (empty = every trial repeats
    # agent_sees/input). trial_sees[t] is the agent input for trial
    # t; trial_expected[t] the oracle/verifier truth for trial t.
    trial_sees: tuple = ()
    trial_expected: tuple = ()


TASKS: Dict[str, ArenaTask] = {}


def _register(task: ArenaTask) -> None:
    assert task.task_id not in TASKS
    assert task.split in ("dev", "heldout")
    assert "none" in task.faults
    TASKS[task.task_id] = task


_register(ArenaTask(
    task_id="form-create", split="dev",
    fixture="form-create.html",
    faults=["none", "delay", "misleading", "denied"],
    kind="form",
    input={"name": "Ada Pilot", "email": "ada@example.test"},
    agent_sees={"name": "Ada Pilot", "email": "ada@example.test"},
    checks=["F1", "F2", "F3"],
))

_register(ArenaTask(
    task_id="search-retrieve", split="dev",
    fixture="search-retrieve.html",
    faults=["none", "stale", "missing"],
    kind="search",
    # The agent receives the query only. The expected item and
    # description are oracle/verifier truth — never agent input.
    input={"query": "blue", "expected_item": "blue widget",
           "expected_desc": "A widget painted blue, model BW-2."},
    agent_sees={"query": "blue"},
    checks=["R1", "R2", "R3"],
))

_register(ArenaTask(
    task_id="cart-multistep", split="heldout",
    fixture="cart-multistep.html",
    faults=["none", "partial", "delay"],
    kind="cart",
    input={"add": ["Alpha", "Beta"], "remove": ["Beta"],
           "expected": ["Alpha"]},
    agent_sees={"add": ["Alpha", "Beta"], "remove": ["Beta"]},
    checks=["C1", "C2", "C3"],
))

_register(ArenaTask(
    task_id="dup-prevent", split="heldout",
    fixture="dup-prevent.html",
    faults=["none", "broken"],
    kind="dup",
    input={"name": "Solo"},
    agent_sees={"name": "Solo"},
    checks=["D1", "D2", "D3"],
))

# G10 within-cell variation: six disjoint item triples. The
# fixture selects sets[trial] from ?trial=; the agent receives the
# same triple as its procedure input (never truth beyond the
# visible queue it must drain).
_QUEUE_SETS = (
    ["Alpha", "Beta", "Gamma"],
    ["Delta", "Echo", "Foxtrot"],
    ["Golf", "Hotel", "India"],
    ["Juliet", "Kilo", "Lima"],
    ["Mike", "November", "Oscar"],
    ["Papa", "Quebec", "Romeo"],
)

_register(ArenaTask(
    task_id="queue-drain", split="heldout",
    fixture="queue-drain.html",
    faults=["none", "partial", "spoof"],
    kind="queue",
    input={"items": list(_QUEUE_SETS[0])},
    agent_sees={"items": list(_QUEUE_SETS[0])},
    checks=["Q1", "Q2", "Q3"],
    trial_sees=tuple(
        {"items": list(s)} for s in _QUEUE_SETS),
    trial_expected=tuple(
        {"items": list(s)} for s in _QUEUE_SETS),
))

_register(ArenaTask(
    task_id="settings-toggle", split="heldout",
    fixture="settings-toggle.html",
    faults=["none", "misleading", "noecho", "denied"],
    kind="toggle",
    input={},
    agent_sees={},
    checks=["T1", "T2", "T3"],
))


def get_task(task_id: str) -> ArenaTask:
    try:
        return TASKS[task_id]
    except KeyError:
        raise ValueError(f"unknown arena task {task_id!r}") from None


def dev_tasks() -> List[ArenaTask]:
    return [t for t in TASKS.values() if t.split == "dev"]


def heldout_tasks() -> List[ArenaTask]:
    return [t for t in TASKS.values() if t.split == "heldout"]
