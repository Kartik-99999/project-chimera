"""Contract specs, registry, and the judge (no model, no browser).

A contract is DATA::

    {
      "name": "quiz-grade",
      "version": 1,
      "input": {                       # typed task input (validated)
        "student": {"type": "str", "required": True},
        "pass_mark": {"type": "int", "required": False,
                      "default": 60},
      },
      "witnesses": [                   # required observations
        {"key": "scores", "kind": "db", "target": "quiz.db"},
      ],
      "predicates": [                  # one check each
        {"id": "passed",
         "op": "range", "witness": "scores", "path": "total",
         "min": {"input": "pass_mark"}, "max": 100},
      ],
      "evidence": {"max_age_s": 3600},  # optional requirements
    }

:func:`judge` validates the spec, the input, and the observations,
binds every used observation to the (task, run), evaluates each
predicate to True/False/None with an explanation, and aggregates
tri-state: any False → failure; else any None → unavailable; else
success. Unknown spec fields are rejected; unknown observation
fields are ignored (captures may carry adapter extras).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

from veritas import VERITAS_VERSION
from veritas import observations as observations_module
from veritas import predicates as predicates_module

INPUT_TYPES = ("str", "int", "float", "bool", "list", "dict")


class ContractError(ValueError):
    """A contract spec, input, or witness binding is invalid."""


@dataclass(frozen=True)
class Check:
    check_id: str
    satisfied: Optional[bool]
    detail: str = ""


@dataclass(frozen=True)
class Verdict:
    contract: str
    contract_version: int
    status: str  # verified-success | verified-failure | unavailable
    all_satisfied: Optional[bool]
    checks: Tuple[Check, ...] = ()
    unavailable_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "contract": self.contract,
            "contract_version": self.contract_version,
            "status": self.status,
            "all_satisfied": self.all_satisfied,
            "checks": [{"check_id": c.check_id,
                        "satisfied": c.satisfied,
                        "detail": c.detail} for c in self.checks],
            "unavailable_reason": self.unavailable_reason,
        }


def _validate_input_schema(spec: Any) -> Dict[str, Dict[str, Any]]:
    if not isinstance(spec, Mapping):
        raise ContractError("contract input must be an object")
    fields = {}
    for name, decl in spec.items():
        if not isinstance(name, str) or not name:
            raise ContractError("input field names must be strings")
        if not isinstance(decl, Mapping):
            raise ContractError(f"input {name!r} must be an object")
        unknown = set(decl) - {"type", "required", "default",
                               "allowed", "min", "max"}
        if unknown:
            raise ContractError(
                f"input {name!r} has unknown keys {sorted(unknown)}")
        kind = decl.get("type")
        if kind not in INPUT_TYPES:
            raise ContractError(
                f"input {name!r} has unknown type {kind!r}")
        required = decl.get("required", True)
        if type(required) is not bool:
            raise ContractError(
                f"input {name!r} required must be a bool")
        fields[name] = dict(decl)
    return fields


def _validate_input(fields: Mapping[str, Mapping[str, Any]],
                    task_input: Any) -> Dict[str, Any]:
    if not isinstance(task_input, Mapping):
        raise ContractError("task input must be an object")
    unknown = set(task_input) - set(fields)
    if unknown:
        raise ContractError(
            f"task input has unknown fields {sorted(unknown)}")
    cleaned: Dict[str, Any] = {}
    for name, decl in fields.items():
        if name not in task_input:
            if decl.get("required", True):
                raise ContractError(
                    f"task input missing required field {name!r}")
            if "default" in decl:
                cleaned[name] = decl["default"]
            continue
        value = task_input[name]
        kind = decl["type"]
        ok = (
            (kind == "str" and isinstance(value, str))
            or (kind == "int" and type(value) is int)
            or (kind == "float" and isinstance(value, (int, float))
                and not isinstance(value, bool))
            or (kind == "bool" and type(value) is bool)
            or (kind == "list" and isinstance(value, list))
            or (kind == "dict" and isinstance(value, dict)))
        if not ok:
            raise ContractError(
                f"task input {name!r} must be {kind}, got "
                f"{type(value).__name__}")
        if "allowed" in decl and value not in decl["allowed"]:
            raise ContractError(
                f"task input {name!r} is not an allowed value")
        if kind in ("int", "float"):
            if "min" in decl and value < decl["min"]:
                raise ContractError(
                    f"task input {name!r} below minimum")
            if "max" in decl and value > decl["max"]:
                raise ContractError(
                    f"task input {name!r} above maximum")
        cleaned[name] = value
    return cleaned


def validate_contract(spec: Any) -> Dict[str, Any]:
    """Strictly validate a contract spec; return it normalized."""
    if not isinstance(spec, Mapping):
        raise ContractError("contract must be an object")
    unknown = set(spec) - {"name", "version", "input", "witnesses",
                            "predicates", "evidence"}
    if unknown:
        raise ContractError(
            f"contract has unknown keys {sorted(unknown)}")
    name = spec.get("name")
    if not isinstance(name, str) or not name:
        raise ContractError("contract needs a non-empty name")
    version = spec.get("version")
    if type(version) is not int or version != VERITAS_VERSION:
        raise ContractError(
            f"unsupported contract version {version!r} "
            f"(this SDK: {VERITAS_VERSION})")
    fields = _validate_input_schema(spec.get("input", {}))
    witnesses = spec.get("witnesses", [])
    if not isinstance(witnesses, list) or not witnesses:
        raise ContractError(
            "contract needs a non-empty witnesses list")
    seen_keys = set()
    for wit in witnesses:
        if not isinstance(wit, Mapping):
            raise ContractError("witnesses must be objects")
        if set(wit) - {"key", "kind", "target"}:
            raise ContractError(
                f"witness has unknown keys {sorted(set(wit))}")
        key = wit.get("key")
        if not isinstance(key, str) or not key or key in seen_keys:
            raise ContractError(
                f"witness keys must be unique strings, got {key!r}")
        seen_keys.add(key)
        for attr in ("kind", "target"):
            if not isinstance(wit.get(attr), str) \
                    or not wit.get(attr):
                raise ContractError(
                    f"witness {key!r} needs a {attr}")
    predicates = spec.get("predicates", [])
    if not isinstance(predicates, list) or not predicates:
        raise ContractError(
            "contract needs a non-empty predicates list")
    seen_ids = set()
    for pred in predicates:
        try:
            predicates_module.validate_predicate(pred)
        except predicates_module.PredicateError as exc:
            raise ContractError(f"bad predicate: {exc}") from exc
        check_id = pred.get("id")
        if not isinstance(check_id, str) or not check_id \
                or check_id in seen_ids:
            raise ContractError(
                "predicates need unique string ids")
        seen_ids.add(check_id)
    evidence = spec.get("evidence", {})
    if not isinstance(evidence, Mapping):
        raise ContractError("contract evidence must be an object")
    if set(evidence) - {"max_age_s"}:
        raise ContractError("contract evidence allows only max_age_s")
    max_age = evidence.get("max_age_s")
    if max_age is not None and (
            type(max_age) is not int or max_age < 0):
        raise ContractError("max_age_s must be a non-negative int")
    return {"name": name, "version": version, "input": fields,
            "witnesses": [dict(w) for w in witnesses],
            "predicates": [dict(p) for p in predicates],
            "evidence": dict(evidence)}


_REGISTRY: Dict[str, Dict[str, Any]] = {}


def register_contract(spec: Mapping[str, Any]) -> str:
    """Validate + register a declarative contract. Returns its name.

    Re-registering an identical spec is a no-op; rebinding a name
    to a different spec raises. DATA ONLY — no code, so untrusted
    callers may register freely; strictness is the defense.
    """
    validated = validate_contract(spec)
    prior = _REGISTRY.get(validated["name"])
    if prior is not None and prior != validated:
        raise ContractError(
            f"contract {validated['name']!r} is already registered "
            "to a different spec")
    _REGISTRY[validated["name"]] = validated
    return validated["name"]


def registered_contracts() -> Tuple[str, ...]:
    return tuple(_REGISTRY)


def get_contract(name: Any) -> Optional[Dict[str, Any]]:
    return _REGISTRY.get(name) if isinstance(name, str) else None


def _bind_witnesses(spec: Mapping[str, Any],
                    observations: List[Mapping[str, Any]],
                    run_id: str, task: str, max_age_s: Optional[int],
                    now: float,
                    ) -> Tuple[Dict[str, Mapping[str, Any]], List[str]]:
    """Match required witnesses to bound observations.

    Returns (matched-by-key, problems). An observation matches when
    (kind, target) agree AND run/task bind AND it is fresh enough.
    Later duplicates overwrite earlier ones (latest capture wins,
    same rule as stage states).
    """
    matched: Dict[str, Mapping[str, Any]] = {}
    problems: List[str] = []
    for obs in observations:
        if not isinstance(obs, Mapping):
            problems.append("observation is not an object")
            continue
        try:
            valid = observations_module.validate_observation(obs)
        except observations_module.ObservationError as exc:
            problems.append(f"malformed observation: {exc}")
            continue
        if valid["run_id"] != run_id or valid["task"] != task:
            problems.append(
                f"observation {valid['id']!r} belongs to "
                f"{valid['task']}/{valid['run_id']}, not "
                f"{task}/{run_id}")
            continue
        if max_age_s is not None:
            captured = observations_module.parse_ts(
                valid["captured_at"])
            if captured is not None and now - captured > max_age_s:
                problems.append(
                    f"observation {valid['id']!r} is stale")
                continue
        for wit in spec["witnesses"]:
            if wit["kind"] == valid["kind"] \
                    and wit["target"] == valid["target"]:
                matched[wit["key"]] = valid
    return matched, problems


def judge(spec: Mapping[str, Any],
          observations: List[Mapping[str, Any]],
          task_input: Mapping[str, Any],
          *,
          run_id: str,
          task: str,
          now: Optional[float] = None,
          ) -> Verdict:
    """Judge a contract from observations. Never misjudges silently.

    Raises ContractError for malformed specs/inputs (harness bugs,
    loud). Missing, mismatched, stale, or malformed observations
    yield inconclusive checks (None), never success.
    """
    validated = validate_contract(spec)
    cleaned = _validate_input(validated["input"], task_input)
    if not isinstance(observations, list):
        raise ContractError("observations must be a list")
    if not isinstance(run_id, str) or not run_id:
        raise ContractError("judge needs the run id")
    if not isinstance(task, str) or not task:
        raise ContractError("judge needs the task")
    matched, problems = _bind_witnesses(
        validated, observations, run_id, task,
        validated["evidence"].get("max_age_s"),
        time.time() if now is None else now)
    checks: List[Check] = []
    for pred in validated["predicates"]:
        verdict, detail = predicates_module.evaluate(
            pred, matched, cleaned)
        wit_key = pred.get("witness")
        if verdict is None and isinstance(wit_key, str) \
                and wit_key not in matched:
            detail = (f"witness {wit_key!r} has no bound "
                      f"observation ({detail})")
        checks.append(Check(check_id=pred["id"], satisfied=verdict,
                            detail=detail[:500]))
    if any(c.satisfied is False for c in checks):
        return Verdict(validated["name"], validated["version"],
                       "verified-failure", False, tuple(checks))
    if any(c.satisfied is None for c in checks):
        reason = "; ".join(
            [f"{c.check_id}: {c.detail}" for c in checks
             if c.satisfied is None][:3])
        if problems:
            reason += f" (evidence problems: {problems[0]})"
        return Verdict(validated["name"], validated["version"],
                       "unavailable", None, tuple(checks), reason)
    return Verdict(validated["name"], validated["version"],
                   "verified-success", True, tuple(checks))
