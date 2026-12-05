"""Declarative predicate vocabulary (data, never code).

A predicate is a plain JSON-able mapping describing one check over
named witness observations and validated task input. The evaluator
is total over well-formed predicates: every evaluation yields
``(True | False | None, explanation)`` where None means the evidence
cannot decide it (missing witness, missing path, mistyped value).
Malformed predicates are rejected at COMPILE time
(:func:`validate_predicate`), never evaluated.

No expression language, no attribute access, no ``eval``: paths are
dot-separated dict keys (lists addressable by index), values are
JSON scalars, and input references name validated input fields.
"""

from __future__ import annotations

import hashlib
from typing import Any, Mapping, Optional, Tuple

#: Predicate ops. all/any compose; the rest are leaves over one
#: witness observation (or its input reference).
OPS = ("eq", "count", "member", "range", "transition", "hash",
       "provenance", "all", "any")

_MAX_PREDICATE_DEPTH = 20
_MAX_PREDICATE_NODES = 500


class PredicateError(ValueError):
    """A predicate spec is malformed (rejected at compile time)."""


def _strict_eq(left: Any, right: Any) -> bool:
    # bool is not int here either: True == 1 must not verify.
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(
            right, (int, float)):
        return left == right
    return type(left) is type(right) and left == right


def navigate_path(payload: Any, path: str) -> Tuple[bool, Any]:
    """(found, value) for a dot path over dicts/lists. Never raises.

    Public so reviewed plugin extensions can reuse it."""
    if not isinstance(path, str) or not path:
        return False, None
    node = payload
    for part in path.split("."):
        if isinstance(node, Mapping):
            if part not in node:
                return False, None
            node = node[part]
        elif isinstance(node, list):
            try:
                index = int(part)
            except (TypeError, ValueError):
                return False, None
            if not 0 <= index < len(node):
                return False, None
            node = node[index]
        else:
            return False, None
    return True, node


def _count_nodes(pred: Any) -> int:
    total = 0
    stack = [pred]
    while stack:
        node = stack.pop()
        total += 1
        if isinstance(node, dict):
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return total


def validate_predicate(pred: Any, _depth: int = 0) -> None:
    """Reject malformed predicate specs (structure, ops, params).

    Raises PredicateError naming the defect. Depth- and node-capped
    so hostile specs cannot exhaust the compiler.
    """
    if _count_nodes(pred) > _MAX_PREDICATE_NODES:
        raise PredicateError("predicate spec too large")
    if _depth > _MAX_PREDICATE_DEPTH:
        raise PredicateError("predicate spec nests too deep")
    if not isinstance(pred, dict):
        raise PredicateError(
            f"predicate must be an object, got {type(pred).__name__}")
    op = pred.get("op")
    if op not in OPS:
        raise PredicateError(f"unknown predicate op {op!r}")
    if op in ("all", "any"):
        checks = pred.get("checks")
        if not isinstance(checks, list) or not checks:
            raise PredicateError(f"{op} needs a non-empty checks list")
        for sub in checks:
            validate_predicate(sub, _depth + 1)
        return
    if op == "provenance":
        producers = pred.get("producers")
        if (not isinstance(producers, list) or not producers
                or not all(isinstance(p, str) and p
                           for p in producers)):
            raise PredicateError(
                "provenance needs a non-empty producers string list")
        if not isinstance(pred.get("witness"), str):
            raise PredicateError("provenance needs a witness key")
        return
    if not isinstance(pred.get("witness"), str) \
            or not pred.get("witness"):
        raise PredicateError(f"{op} needs a witness key")
    if op in ("eq", "count", "member", "range", "transition", "hash"):
        if not isinstance(pred.get("path"), str) \
                or not pred.get("path"):
            raise PredicateError(f"{op} needs a path")
    if op == "eq" and "value" not in pred:
        raise PredicateError("eq needs a value")
    if op == "count" and not _is_int_param(pred.get("equals")):
        raise PredicateError(
            "count needs an integer equals (or input ref)")
    if op == "member" and "value" not in pred:
        raise PredicateError("member needs a value")
    if op == "range" and not (
            _is_num_param(pred.get("min"))
            and _is_num_param(pred.get("max"))):
        raise PredicateError(
            "range needs numeric min/max (or input refs)")
    if op == "transition" and (
            "from" not in pred or "to" not in pred):
        raise PredicateError("transition needs from/to")
    if op == "hash":
        want = pred.get("sha256")
        if _is_input_ref(want):
            return
        if not isinstance(want, str) or len(want) != 64 or any(
                c not in "0123456789abcdef" for c in want):
            raise PredicateError(
                "hash needs a sha256 hex digest (or input ref)")


_MISSING = object()


def _is_input_ref(value: Any) -> bool:
    return (isinstance(value, dict) and set(value) == {"input"}
            and isinstance(value["input"], str)
            and bool(value["input"]))


def _is_int_param(value: Any) -> bool:
    return type(value) is int or _is_input_ref(value)


def _is_num_param(value: Any) -> bool:
    return ((isinstance(value, (int, float))
             and not isinstance(value, bool))
            or _is_input_ref(value))


def _resolve(value: Any, task_input: Mapping[str, Any]) -> Any:
    """Resolve an input ref ({"input": name}) or return the literal."""
    if _is_input_ref(value):
        return task_input.get(value["input"], _MISSING)
    return value


def _describe_param(value: Any) -> str:
    if _is_input_ref(value):
        return f"input {value['input']!r}"
    return "expected value"


def evaluate(pred: Mapping[str, Any],
             witnesses: Mapping[str, Mapping[str, Any]],
             task_input: Mapping[str, Any],
             ) -> Tuple[Optional[bool], str]:
    """Evaluate a validated predicate. Returns (verdict, explanation).

    Assumes :func:`validate_predicate` passed; defensive guards
    return None (never raise) on any residual shape surprise.
    """
    try:
        return _evaluate(pred, witnesses, task_input, 0)
    except Exception as exc:  # noqa: BLE001 — total evaluator
        return None, f"evaluation failed: {exc}"


def _witness(witnesses: Mapping[str, Any], key: Any
             ) -> Optional[Mapping[str, Any]]:
    obs = witnesses.get(key) if isinstance(key, str) else None
    return obs if isinstance(obs, Mapping) else None


def _evaluate(pred: Mapping[str, Any],
              witnesses: Mapping[str, Mapping[str, Any]],
              task_input: Mapping[str, Any],
              depth: int) -> Tuple[Optional[bool], str]:
    if depth > _MAX_PREDICATE_DEPTH:
        return None, "predicate nests too deep"
    op = pred.get("op")
    if op == "all":
        return _combine(pred, witnesses, task_input, depth, True)
    if op == "any":
        return _combine(pred, witnesses, task_input, depth, False)
    if op == "provenance":
        return _eval_provenance(pred, witnesses)
    if op == "eq":
        return _eval_eq(pred, witnesses, task_input)
    if op == "count":
        return _eval_count(pred, witnesses, task_input)
    if op == "member":
        return _eval_member(pred, witnesses, task_input)
    if op == "range":
        return _eval_range(pred, witnesses, task_input)
    if op == "transition":
        return _eval_transition(pred, witnesses, task_input)
    if op == "hash":
        return _eval_hash(pred, witnesses, task_input)
    return None, f"unknown op {op!r}"


def _combine(pred: Mapping[str, Any],
             witnesses: Mapping[str, Mapping[str, Any]],
             task_input: Mapping[str, Any], depth: int,
             require_all: bool) -> Tuple[Optional[bool], str]:
    subs = pred.get("checks")
    if not isinstance(subs, list) or not subs:
        return None, "empty combination"
    results = [_evaluate(s, witnesses, task_input, depth + 1)
               if isinstance(s, dict) else (None, "malformed branch")
               for s in subs]
    trues = sum(1 for v, _ in results if v is True)
    falses = sum(1 for v, _ in results if v is False)
    if require_all:
        if falses:
            return False, f"{falses}/{len(results)} branches failed"
        if trues == len(results):
            return True, f"all {len(results)} branches hold"
        return None, (f"{trues}/{len(results)} hold, rest undecided")
    if trues:
        return True, f"{trues}/{len(results)} branches hold"
    if falses == len(results):
        return False, f"all {len(results)} branches failed"
    return None, (f"{falses}/{len(results)} failed, rest undecided")


def _eval_provenance(pred: Mapping[str, Any],
                     witnesses: Mapping[str, Any]
                     ) -> Tuple[Optional[bool], str]:
    obs = _witness(witnesses, pred.get("witness"))
    if obs is None:
        return None, f"witness {pred.get('witness')!r} not observed"
    producers = pred.get("producers")
    if not isinstance(producers, list):
        return None, "malformed producers"
    producer = obs.get("producer")
    if producer in producers:
        return True, f"producer {producer!r} authorized"
    # Missing or foreign producers fail closed: untrusted evidence
    # must not verify.
    return False, f"producer {producer!r} not authorized"


def _eval_eq(pred: Mapping[str, Any], witnesses: Mapping[str, Any],
             task_input: Mapping[str, Any]
             ) -> Tuple[Optional[bool], str]:
    obs = _witness(witnesses, pred.get("witness"))
    if obs is None:
        return None, f"witness {pred.get('witness')!r} not observed"
    found, seen = navigate_path(obs.get("payload"), pred.get("path"))
    if not found:
        return None, f"{pred.get('path')!r} not captured"
    want = _resolve(pred.get("value"), task_input)
    label = _describe_param(pred.get("value"))
    if want is _MISSING:
        return None, f"{label} not provided"
    if _strict_eq(seen, want):
        return True, f"{pred.get('path')!r} equals {label}"
    return False, (f"{pred.get('path')!r} is {seen!r}, {label} is "
                   f"{want!r}")


def _eval_count(pred: Mapping[str, Any], witnesses: Mapping[str, Any],
                  task_input: Mapping[str, Any]
                ) -> Tuple[Optional[bool], str]:
    obs = _witness(witnesses, pred.get("witness"))
    if obs is None:
        return None, f"witness {pred.get('witness')!r} not observed"
    found, seen = navigate_path(obs.get("payload"), pred.get("path"))
    if not found:
        return None, f"{pred.get('path')!r} not captured"
    if not isinstance(seen, list):
        return None, f"{pred.get('path')!r} is not a list"
    want = _resolve(pred.get("equals"), task_input)
    if want is _MISSING:
        return None, f"{_describe_param(pred.get('equals'))} missing"
    if type(want) is not int:
        return None, "count equals is not an integer"
    if len(seen) == want:
        return True, f"{pred.get('path')!r} has {want} items"
    return False, (f"{pred.get('path')!r} has {len(seen)} items, "
                   f"wanted {want}")


def _eval_member(pred: Mapping[str, Any], witnesses: Mapping[str, Any],
                   task_input: Mapping[str, Any]
                 ) -> Tuple[Optional[bool], str]:
    obs = _witness(witnesses, pred.get("witness"))
    if obs is None:
        return None, f"witness {pred.get('witness')!r} not observed"
    found, seen = navigate_path(obs.get("payload"), pred.get("path"))
    if not found:
        return None, f"{pred.get('path')!r} not captured"
    if not isinstance(seen, list):
        return None, f"{pred.get('path')!r} is not a list"
    value = _resolve(pred.get("value"), task_input)
    if value is _MISSING:
        return None, f"{_describe_param(pred.get('value'))} missing"
    if any(_strict_eq(item, value) for item in seen):
        return True, f"{value!r} is a member of {pred.get('path')!r}"
    return False, f"{value!r} not in {pred.get('path')!r}"


def _eval_range(pred: Mapping[str, Any], witnesses: Mapping[str, Any],
                  task_input: Mapping[str, Any]
                ) -> Tuple[Optional[bool], str]:
    obs = _witness(witnesses, pred.get("witness"))
    if obs is None:
        return None, f"witness {pred.get('witness')!r} not observed"
    found, seen = navigate_path(obs.get("payload"), pred.get("path"))
    if not found:
        return None, f"{pred.get('path')!r} not captured"
    if isinstance(seen, bool) or not isinstance(seen, (int, float)):
        return None, f"{pred.get('path')!r} is not numeric"
    lo = _resolve(pred.get("min"), task_input)
    hi = _resolve(pred.get("max"), task_input)
    for bound in (lo, hi):
        if bound is _MISSING or isinstance(bound, bool) \
                or not isinstance(bound, (int, float)):
            return None, "range bound missing or non-numeric"
    if lo <= seen <= hi:
        return True, f"{pred.get('path')!r} {seen} in [{lo}, {hi}]"
    return False, f"{pred.get('path')!r} {seen} outside [{lo}, {hi}]"


def _eval_transition(pred: Mapping[str, Any],
                     witnesses: Mapping[str, Any],
                     task_input: Mapping[str, Any]
                     ) -> Tuple[Optional[bool], str]:
    obs = _witness(witnesses, pred.get("witness"))
    if obs is None:
        return None, f"witness {pred.get('witness')!r} not observed"
    found, seen = navigate_path(obs.get("payload"), pred.get("path"))
    if not found:
        return None, f"{pred.get('path')!r} not captured"
    if not isinstance(seen, Mapping):
        return None, f"{pred.get('path')!r} is not a transition"
    before, after = seen.get("before"), seen.get("after")
    want_from = _resolve(pred.get("from"), task_input)
    want_to = _resolve(pred.get("to"), task_input)
    if want_from is _MISSING or want_to is _MISSING:
        return None, "transition endpoint input missing"
    if _strict_eq(before, want_from) and _strict_eq(after, want_to):
        return True, (f"{pred.get('path')!r} moved "
                      f"{want_from!r} -> {want_to!r}")
    return False, (f"{pred.get('path')!r} moved {before!r} -> "
                   f"{after!r}, wanted {want_from!r} -> "
                   f"{want_to!r}")


def _eval_hash(pred: Mapping[str, Any], witnesses: Mapping[str, Any],
                 task_input: Mapping[str, Any]
               ) -> Tuple[Optional[bool], str]:
    obs = _witness(witnesses, pred.get("witness"))
    if obs is None:
        return None, f"witness {pred.get('witness')!r} not observed"
    found, seen = navigate_path(obs.get("payload"), pred.get("path"))
    if not found:
        return None, f"{pred.get('path')!r} not captured"
    if isinstance(seen, str):
        digest = hashlib.sha256(seen.encode("utf-8")).hexdigest()
    elif isinstance(seen, bytes):
        digest = hashlib.sha256(seen).hexdigest()
    else:
        return None, f"{pred.get('path')!r} is not content"
    want = _resolve(pred.get("sha256"), task_input)
    if want is _MISSING or not isinstance(want, str):
        return None, "hash digest input missing"
    if digest == want:
        return True, f"{pred.get('path')!r} content hash matches"
    return False, f"{pred.get('path')!r} content hash differs"
