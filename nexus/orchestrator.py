"""Deterministic orchestration around an untrusted proposer.

The planner proposes; everything else is deterministic:
:class:`Validator` admits only allowlisted typed actions,
:cclass:`TaskRunner` executes them under budget, and only the
verifier's verdict — never model output — assigns a terminal
state. Cancellation, budgets, provider failures, and malformed
proposals all terminate safely with the partial trail preserved.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional

from nexus import policy as policy_module
from nexus.providers import ProposalRequest, ProviderError

PROMPT_VERSION = "nexus-prompt/1"
SYSTEM_PROMPT = (
    "You propose the next single action as a JSON object "
    '{"op": ..., "args": {...}}. Never claim success, failure, or '
    "any verdict: a deterministic verifier judges the outcome. "
    'Propose {"op": "finish", "args": {}} only when no action remains.'
)

TERMINAL = ("success", "failure", "unavailable", "cancelled")

# Model output may never carry terminal vocabulary: even the words
# are refused at validation (the structural guarantee is that only
# finalize() maps verifier verdicts to terminal states).
BANNED_KEYS = ("verdict", "terminal", "status", "success")


class ActionRejectedError(ValueError):
    """A proposal failed strict validation (deterministic)."""


class CancelledError(Exception):
    """The run was cancelled at a step boundary (safe)."""


class CancellationToken:
    def __init__(self) -> None:
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    @property
    def cancelled(self) -> bool:
        return self._cancelled


@dataclass(frozen=True)
class Action:
    op: str
    args: Dict[str, Any]
    step: int
    agent: str = "main"


@dataclass
class StepRecord:
    step: int
    agent: str
    proposal_text: str
    action: Optional[Action]
    outcome: str
    provider: str
    model: str


@dataclass
class RunResult:
    terminal: str
    verdict: Optional[str]
    steps: List[StepRecord] = field(default_factory=list)
    ledger: Any = None
    changes: List[Dict[str, Any]] = field(default_factory=list)
    prompt_version: str = PROMPT_VERSION
    cancelled: bool = False


class Validator:
    """Strict proposal validation against a per-task action schema.

    ``ops`` maps op name -> {arg: type}; ``finish`` is always
    allowed (it only REQUESTS verification). Anything else —
    unknown ops, mistyped args, terminal vocabulary — is refused.
    """

    def __init__(self, ops: Mapping[str, Mapping[str, type]]) -> None:
        self._ops = {op: dict(schema)
                     for op, schema in ops.items()}

    @property
    def ops(self) -> Dict[str, Dict[str, type]]:
        return {op: dict(schema) for op, schema in self._ops.items()}

    def validate(self, parsed: Any, step: int,
                 agent: str = "main") -> Action:
        if not isinstance(parsed, dict):
            raise ActionRejectedError(
                "proposal is not a JSON object")
        for banned in BANNED_KEYS:
            if banned in parsed:
                raise ActionRejectedError(
                    f"proposal must not contain {banned!r}")
        op = parsed.get("op")
        if op == "finish":
            args = parsed.get("args", {})
            if not isinstance(args, dict) or args:
                raise ActionRejectedError(
                    "finish takes no arguments")
            return Action(op="finish", args={}, step=step,
                          agent=agent)
        schema = self._ops.get(op) if isinstance(op, str) else None
        if schema is None:
            raise ActionRejectedError(f"unknown op {op!r}")
        args = parsed.get("args")
        if not isinstance(args, dict):
            raise ActionRejectedError("args must be an object")
        unknown = set(args) - set(schema)
        if unknown:
            raise ActionRejectedError(
                f"unknown args {sorted(unknown)}")
        cleaned: Dict[str, Any] = {}
        for name, kind in schema.items():
            if name not in args:
                raise ActionRejectedError(
                    f"missing arg {name!r}")
            value = args[name]
            if kind is bool and type(value) is not bool:
                raise ActionRejectedError(
                    f"arg {name!r} must be bool")
            elif kind is int and type(value) is not int:
                raise ActionRejectedError(
                    f"arg {name!r} must be int")
            elif kind is str and not isinstance(value, str):
                raise ActionRejectedError(
                    f"arg {name!r} must be text")
            elif kind is str and len(value) > 2000:
                raise ActionRejectedError(
                    f"arg {name!r} exceeds 2000 chars")
            cleaned[name] = value
        return Action(op=op, args=cleaned, step=step, agent=agent)


def quote_planner_text(text: str, limit: int = 2000) -> str:
    """Quote untrusted text for the planner prompt (contract).

    Planner-bound text travels inside a fenced block with the
    fence escaped, so framing lines (``goal:``/``step:``) cannot
    be forged by newlines in the text itself. Capped: quoting
    never grows the context without bound.
    """
    clipped = str(text)[:max(0, int(limit))]
    fenced = clipped.replace(">>>", "> > >")
    return f"<<<\n{fenced}\n>>>"


def build_context(goal: str, history: List[StepRecord],
                  step: int) -> tuple:
    """Redacted planner context: goal + op/outcome trail only.

    Step summaries carry op names and outcomes, never raw values
    beyond the goal text itself (demo scope holds no credentials;
    anything secret-shaped must never reach this builder — see
    the G14 threat notes). Capped so context cannot grow wild.
    The goal is quoted (see :func:`quote_planner_text`) so its
    newlines cannot forge framing lines. Outcomes are flattened
    to one capped line each: execute functions may echo model
    text, which must not forge ``step:`` lines either.
    """
    lines = [
        f"step {r.step} [{r.agent}] "
        f"{r.action.op if r.action else '?'} -> "
        f"{' '.join(str(r.outcome).split())[:200]}"
        for r in history[-20:]]
    user = (f"goal:\n{quote_planner_text(goal)}\nstep: {step}\n"
            + "\n".join(lines))
    return ({"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user[:4000]})


def _map_verdict(verdict: str) -> str:
    if verdict == "verified-success":
        return "success"
    if verdict == "verified-failure":
        return "failure"
    if verdict == "insufficient-evidence":
        return "unavailable"
    raise ActionRejectedError(f"bad verifier verdict {verdict!r}")


class TaskRunner:
    """Run one task: propose -> validate -> execute -> verify.

    ``execute`` applies a validated action to task state and
    returns an outcome string; ``verify`` judges the final state
    and returns a Veritas-style verdict. The verifier takes no
    provider — validation of a deterministic claim never needs a
    second model.
    """

    def __init__(self, selection: policy_module.SelectionPolicy,
                 budget: policy_module.Budget,
                 validator: Validator,
                 execute: Callable[[Action, Any], str],
                 verify: Callable[[Any], str]) -> None:
        self._selection = selection
        self._budget = budget
        self._validator = validator
        self._execute_fn = execute
        self._verify_fn = verify

    def run(self, goal: str, state: Any, *,
            token: Optional[CancellationToken] = None,
            agent: str = "main") -> RunResult:
        ledger = policy_module.UsageLedger()
        steps: List[StepRecord] = []
        step = 0
        try:
            while True:
                if token is not None and token.cancelled:
                    raise CancelledError()
                ledger.check(self._budget)
                step += 1
                ledger.steps += 1
                proposal = self._propose(goal, steps, step, ledger)
                action = self._validator.validate(
                    proposal.parsed, step, agent)
                if action.op == "finish":
                    steps.append(StepRecord(
                        step=step, agent=agent,
                        proposal_text=proposal.text, action=action,
                        outcome="finish-requested",
                        provider=proposal.provider,
                        model=proposal.model))
                    started = time.monotonic()
                    verdict = self._verify_fn(state)
                    ledger.add_elapsed(time.monotonic() - started)
                    ledger.check(self._budget)
                    terminal = _map_verdict(verdict)
                    return RunResult(
                        terminal=terminal, verdict=verdict,
                        steps=steps, ledger=ledger,
                        changes=list(self._selection.changes))
                started = time.monotonic()
                outcome = self._execute_fn(action, state)
                ledger.add_elapsed(time.monotonic() - started)
                steps.append(StepRecord(
                    step=step, agent=agent,
                    proposal_text=proposal.text, action=action,
                    outcome=outcome, provider=proposal.provider,
                    model=proposal.model))
                # A single execute may outlast the whole time
                # budget: enforce at once, not at the next loop
                # top (a sleep-past-budget execute must trip) —
                # AFTER appending, so the trail always records
                # every executed effect.
                ledger.check(self._budget)
        except CancelledError:
            return RunResult(
                terminal="cancelled", verdict=None, steps=steps,
                ledger=ledger, changes=list(self._selection.changes),
                cancelled=True)
        except policy_module.BudgetExhaustedError:
            return RunResult(
                terminal="unavailable", verdict="insufficient-evidence",
                steps=steps, ledger=ledger,
                changes=list(self._selection.changes))
        except (ActionRejectedError,
                policy_module.FallbackRefusedError) as exc:
            steps.append(StepRecord(
                step=step, agent=agent, proposal_text=str(exc)[:200],
                action=None, outcome="rejected",
                provider=self._selection.current.name,
                model=self._selection.current.model))
            return RunResult(
                terminal="unavailable", verdict="insufficient-evidence",
                steps=steps, ledger=ledger,
                changes=list(self._selection.changes))

    def _propose(self, goal: str, steps: List[StepRecord],
                 step: int,
                 ledger: policy_module.UsageLedger) -> Any:
        messages = build_context(goal, steps, step)
        while True:
            # Bound EACH attempt by the remaining time budget
            # (recomputed per attempt, enforced between
            # attempts), so a failover chain of slow providers
            # cannot outlast the run's allowance inside one step.
            # Time only: the step/token/usage bars stay at the
            # loop top and post-execute checks, so one step still
            # runs exactly one action.
            if ledger.elapsed_s >= self._budget.max_time_s:
                raise policy_module.BudgetExhaustedError(
                    f"time budget exhausted ({ledger.elapsed_s:.1f}s/"
                    f"{self._budget.max_time_s}s)")
            remaining = self._budget.max_time_s - ledger.elapsed_s
            request = ProposalRequest(
                messages=messages,
                timeout=max(1.0, min(60.0, remaining)))
            adapter = self._selection.current
            started = time.monotonic()
            try:
                proposal = adapter.propose(request)
            except ProviderError as exc:
                ledger.record_call(
                    adapter.name, adapter.model, None, None,
                    self._budget.cost_per_1k_tokens,
                    time.monotonic() - started, failed=True)
                adapter = self._selection.failover(
                    f"{type(exc).__name__}: {exc}", step)
                continue
            ledger.record_call(
                proposal.provider, proposal.model,
                proposal.prompt_tokens, proposal.completion_tokens,
                self._budget.cost_per_1k_tokens,
                time.monotonic() - started)
            if proposal.parsed is None:
                raise ActionRejectedError(
                    "proposal carried no JSON object")
            return proposal


@dataclass(frozen=True)
class CredentialScope:
    """Per-agent scope label: which ops this agent may use.

    Live credentials do not exist in Nexus scope (no authorized
    providers); the scope mechanically narrows the action space
    per agent, and is recorded on every step for audit.
    """

    agent: str
    ops: tuple


class ParallelRunner:
    """Bounded parallel agents with post-hoc conflict records.

    Each agent runs its own TaskRunner (own policy/budget/scope);
    at most ``max_workers`` execute at once. Effects apply
    IMMEDIATELY to the shared state object as each agent runs —
    there is no isolation, no suppression, and no rollback: when
    two agents touch the same resource, BOTH effects stand in
    the state and the conflict is recorded afterwards (lowest
    agent id listed as winner for audit only). The shared
    verifier judges the as-executed state, conflicts included.
    Callers that need winner-takes-all semantics must partition
    RESOURCES up front (disjoint ``args["field"]`` values per
    agent): CredentialScopes partition op names only, and two
    disjoint op sets can still collide on one resource.
    """

    def __init__(self, validator: Validator,
                 execute: Callable[[Action, Any], str],
                 verify: Callable[[Any], str],
                 max_workers: int = 2) -> None:
        if not isinstance(max_workers, int) or max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        self._validator = validator
        self._execute_fn = execute
        self._verify_fn = verify
        self._max_workers = max_workers

    def run(self, agents: Mapping[str, CredentialScope],
            selections: Mapping[str, policy_module.SelectionPolicy],
            budgets: Mapping[str, policy_module.Budget],
            goal: str, state: Any) -> Dict[str, Any]:
        order = sorted(agents)
        if set(selections) != set(order) \
                or set(budgets) != set(order):
            raise ValueError("agents/selections/budgets must align")

        def one(agent: str) -> RunResult:
            scope = agents[agent]
            ops = {op: schema
                   for op, schema in self._validator.ops.items()
                   if op in scope.ops}
            runner = TaskRunner(
                selections[agent], budgets[agent],
                Validator(ops), self._execute_fn, self._verify_fn)
            return runner.run(goal, state, agent=agent)

        results: Dict[str, RunResult] = {}
        with ThreadPoolExecutor(
                max_workers=self._max_workers) as pool:
            futures = {agent: pool.submit(one, agent)
                       for agent in order}
            for agent in order:
                results[agent] = futures[agent].result()
        # Post-hoc conflict record: both effects already ran
        # against the shared state; lowest agent id is listed as
        # winner for audit only (nothing is rolled back).
        touches: Dict[str, str] = {}
        conflicts: List[Dict[str, str]] = []
        for agent in order:
            for record in results[agent].steps:
                if record.action is None:
                    continue
                if record.action.op == "finish":
                    continue
                resource = str(record.action.args.get(
                    "field", record.action.op))
                if resource in touches:
                    conflicts.append({
                        "resource": resource,
                        "winner": touches[resource], "loser": agent})
                else:
                    touches[resource] = agent
        verdict = self._verify_fn(state)
        return {"results": results, "conflicts": conflicts,
                "verdict": verdict,
                "terminal": _map_verdict(verdict)}
