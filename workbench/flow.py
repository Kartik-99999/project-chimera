"""Forge flow control: validated DAG execution for Studio (G17).

Linear step lists keep working unchanged (no ``next``/``then``/
``body`` keys, no behavior change). Flow definitions add explicit
successors (``next``), single-step conditional branches
(``then``/``else``, chainable via ``next``), bounded count loops
(``body`` + ``count`` 1..10, nesting depth <= 3), approval gates,
and Veritas verification nodes — plus typed step outputs with
forward dataflow (``{{steps.<key>.<name>}}``).

Unboundedness is rejected statically, not discovered at runtime:
cycles are illegal except loop iteration itself (proved by
removing loop-entry edges and requiring the rest acyclic),
jumps into loop bodies are refused, every step must be reachable
from the first, and a 200-step execution budget backstops the
interpreter regardless.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

FLOW_TYPES = ("branch", "loop", "approval", "verify-contract")

MAX_LOOP_COUNT = 10
MAX_LOOP_DEPTH = 3
MAX_BODY_STEPS = 10
MAX_EXECUTED_STEPS = 200
MAX_OUTPUTS = 8

OUTPUT_TYPES = ("str", "int", "bool")
CONDITION_OPS = ("eq", "neq", "contains", "gt", "lt", "gte", "lte")

STEP_REF_RE = re.compile(
    r"\{\{\s*steps\.([A-Za-z_][A-Za-z0-9_]*)\."
    r"([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")

_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


class FlowError(ValueError):
    """A flow definition or flow state is invalid (loud)."""


def referenced_outputs(value: Any) -> List[Tuple[str, str]]:
    """All ``{{steps.<key>.<name>}}`` references in a value."""
    if not isinstance(value, str):
        return []
    return [(m.group(1), m.group(2))
            for m in STEP_REF_RE.finditer(value)]


def _keys(steps: List[Dict[str, Any]]) -> Dict[str, int]:
    return {str(s.get("key") or f"s{i + 1}"): i
            for i, s in enumerate(steps)}


def uses_flow(steps: List[Dict[str, Any]]) -> bool:
    for step in steps:
        if not isinstance(step, dict):
            continue
        if step.get("type") in FLOW_TYPES:
            return True
        if step.get("next") is not None:
            return True
    return False


def _err(where: str, code: str, message: str) -> Dict[str, str]:
    return {"step": where, "code": code, "message": message}


def validate_outputs(step: Dict[str, Any], where: str
                     ) -> List[Dict[str, str]]:
    errors = []
    outputs = step.get("outputs", {})
    if outputs is None:
        return errors
    if not isinstance(outputs, dict):
        return [_err(where, "bad-outputs",
                     "outputs must be an object")]
    if len(outputs) > MAX_OUTPUTS:
        errors.append(_err(
            where, "bad-outputs",
            f"at most {MAX_OUTPUTS} outputs per step"))
    harvestable = HARVESTABLE.get(step.get("type"), ())
    for name, kind in outputs.items():
        if not isinstance(name, str) or not _NAME_RE.match(name):
            errors.append(_err(
                where, "bad-outputs",
                f"invalid output name {name!r}"))
        elif name not in harvestable:
            errors.append(_err(
                where, "bad-outputs",
                f"{step.get('type')} publishes no output {name!r}"))
        if kind not in OUTPUT_TYPES:
            errors.append(_err(
                where, "bad-outputs",
                f"output {name!r} type must be one of "
                f"{list(OUTPUT_TYPES)}"))
    return errors


def _check_on_failure(step: Dict[str, Any], where: str
                      ) -> List[Dict[str, str]]:
    mode = step.get("on_failure", "abort")
    if mode not in ("abort", "continue"):
        return [_err(where, "bad-on-failure",
                     "on_failure must be abort|continue")]
    return []


def validate_condition(condition: Any, where: str,
                       var_names: Set[str],
                       outputs: Dict[str, Dict[str, str]],
                       order: int, key_of: Dict[str, int]
                       ) -> List[Dict[str, str]]:
    errors = []
    if not isinstance(condition, dict):
        return [_err(where, "bad-condition",
                     "condition must be an object")]
    op = condition.get("op")
    if op not in CONDITION_OPS:
        errors.append(_err(
            where, "bad-condition",
            f"condition op must be one of {list(CONDITION_OPS)}"))
    left = condition.get("left")
    if not isinstance(left, str) or not left:
        errors.append(_err(where, "bad-condition",
                           "condition left must be text"))
    else:
        for ref_key, ref_name in referenced_outputs(left):
            errors.extend(_check_output_ref(
                ref_key, ref_name, where, outputs, order, key_of))
        from workbench import studio as studio_module

        for ref in studio_module.referenced_variables(left):
            if ref not in var_names:
                errors.append(_err(
                    where, "unknown-variable",
                    f"unknown variable {{{{{ref}}}}}"))
    right = condition.get("right")
    if not isinstance(right, (str, int, bool)) \
            or isinstance(right, bool) and op not in ("eq", "neq"):
        if isinstance(right, bool) and op not in ("eq", "neq"):
            errors.append(_err(
                where, "bad-condition",
                "boolean right needs eq|neq"))
        elif not isinstance(right, (str, int, float, bool)):
            errors.append(_err(
                where, "bad-condition",
                "condition right must be a scalar"))
    return errors


def _check_output_ref(ref_key: str, ref_name: str, where: str,
                      outputs: Dict[str, Dict[str, str]],
                      order: int, key_of: Dict[str, int]
                      ) -> List[Dict[str, str]]:
    if ref_key not in outputs:
        return [_err(where, "unknown-output",
                     f"no step {ref_key!r} declares outputs")]
    if ref_name not in outputs[ref_key]:
        return [_err(where, "unknown-output",
                     f"step {ref_key!r} has no output {ref_name!r}")]
    # Forward dataflow in list order: the producer must precede the
    # consumer. Conservative under next-jumps (documented), but
    # never lets a step read a value that cannot exist yet.
    if key_of.get(ref_key, 0) >= order:
        return [_err(where, "backward-output",
                     f"output {ref_key}.{ref_name} is not upstream")]
    return []


def validate_flow(steps: List[Dict[str, Any]],
                  var_names: Set[str]) -> List[Dict[str, str]]:
    """Validate flow wiring, bounds, dataflow, and acyclicity."""
    errors: List[Dict[str, str]] = []
    keys = _keys(steps)
    outputs: Dict[str, Dict[str, str]] = {}
    for i, step in enumerate(steps):
        key = str(step.get("key") or f"s{i + 1}")
        declared = step.get("outputs") or {}
        if isinstance(declared, dict):
            outputs[key] = {k: v for k, v in declared.items()
                            if isinstance(k, str)}
    body_of: Dict[str, str] = {}
    loop_depth: Dict[str, int] = {}
    for i, step in enumerate(steps):
        order = i + 1
        key = str(step.get("key") or f"s{order}")
        where = f"step {order} ({key})"
        kind = step.get("type")
        errors.extend(validate_outputs(step, where))
        errors.extend(_check_on_failure(step, where))
        nxt = step.get("next")
        if nxt is not None and nxt not in keys:
            errors.append(_err(where, "dangling-next",
                               f"next step {nxt!r} does not exist"))
        # Step-output references in textish fields.
        for field in ("url", "selector", "value", "text"):
            for ref_key, ref_name in referenced_outputs(
                    step.get(field)):
                errors.extend(_check_output_ref(
                    ref_key, ref_name, where, outputs, i, keys))
        if kind == "branch":
            then, otherwise = step.get("then"), step.get("else")
            if then not in keys:
                errors.append(_err(
                    where, "dangling-branch",
                    f"then step {then!r} does not exist"))
            if otherwise not in keys:
                errors.append(_err(
                    where, "dangling-branch",
                    f"else step {otherwise!r} does not exist"))
            if isinstance(then, str) and isinstance(otherwise, str) \
                    and then == otherwise:
                errors.append(_err(
                    where, "ambiguous-branch",
                    "then and else name the same step"))
            errors.extend(validate_condition(
                step.get("condition"), where, var_names, outputs,
                i, keys))
        elif kind == "loop":
            body = step.get("body")
            if not isinstance(body, list) or not body \
                    or len(body) > MAX_BODY_STEPS:
                errors.append(_err(
                    where, "bad-body",
                    f"body must list 1..{MAX_BODY_STEPS} step keys"))
                body = []
            count = step.get("count")
            if isinstance(count, bool) or not isinstance(count, int) \
                    or not 1 <= count <= MAX_LOOP_COUNT:
                errors.append(_err(
                    where, "bad-loop-bound",
                    f"count must be 1..{MAX_LOOP_COUNT}"))
            index_var = step.get("index_var")
            if index_var is not None and (
                    not isinstance(index_var, str)
                    or index_var not in var_names):
                errors.append(_err(
                    where, "bad-loop-bound",
                    f"index_var {index_var!r} is not a variable"))
            for member in body:
                if member not in keys:
                    errors.append(_err(
                        where, "dangling-body",
                        f"body step {member!r} does not exist"))
                    continue
                if member == key:
                    errors.append(_err(
                        where, "bad-body",
                        "a loop may not list itself"))
                    continue
                if member in body_of:
                    errors.append(_err(
                        where, "ambiguous-body",
                        f"step {member!r} is already in loop "
                        f"{body_of[member]!r}"))
                    continue
                body_of[member] = key
        elif kind == "approval":
            if not isinstance(step.get("action"), str) \
                    or not step.get("action"):
                errors.append(_err(
                    where, "bad-approval",
                    "approval needs a text action"))
            if not isinstance(step.get("reason"), str) \
                    or not step.get("reason"):
                errors.append(_err(
                    where, "bad-approval",
                    "approval needs a text reason"))
        elif kind == "verify-contract":
            errors.extend(_validate_contract_step(step, where))
    # Nesting depth over loop-in-body chains.
    for member, loop in body_of.items():
        depth, cursor, seen = 1, loop, {member}
        while cursor in body_of:
            cursor = body_of[cursor]
            depth += 1
            if cursor in seen or depth > MAX_LOOP_DEPTH:
                break
            seen.add(cursor)
        loop_depth[member] = depth
        if depth > MAX_LOOP_DEPTH:
            errors.append(_err(
                f"step ({member})", "loop-too-deep",
                f"loop nesting exceeds {MAX_LOOP_DEPTH}"))
    errors.extend(_check_structure(steps, Structure(steps)))
    return errors


def _validate_contract_step(step: Dict[str, Any], where: str
                            ) -> List[Dict[str, str]]:
    from veritas import contracts as contracts_module

    spec = step.get("contract")
    if not isinstance(spec, dict):
        return [_err(where, "bad-contract",
                     "contract must be an object")]
    try:
        contracts_module.validate_contract(spec)
    except contracts_module.ContractError as exc:
        return [_err(where, "bad-contract", str(exc))]
    inputs = step.get("inputs", {})
    if not isinstance(inputs, dict):
        return [_err(where, "bad-contract",
                     "inputs must be an object")]
    errors = []
    for field, ref in inputs.items():
        refs = referenced_outputs(ref)
        if len(refs) != 1 or ref.strip() != \
                "{{steps.%s.%s}}" % refs[0]:
            errors.append(_err(
                where, "bad-contract",
                f"input {field!r} must be exactly one "
                f"{{{{steps.key.name}}}} reference"))
    return errors


class Structure:
    """Static flow graph: successors, predecessors, membership.

    Structural members (loop bodies, branch arms) execute only
    through their construct: bodies in listed order (branch jumps
    between fellows allowed), arms as single steps returning to
    the branch continuation. Default flow skips over them.
    """

    def __init__(self, steps: List[Dict[str, Any]]) -> None:
        self.steps = steps
        self.keys = _keys(steps)
        self.inv = {v: k for k, v in self.keys.items()}
        self.bodies: Dict[str, List[str]] = {}
        self.body_of: Dict[str, str] = {}
        self.arm_of: Dict[str, str] = {}
        for i, step in enumerate(steps):
            key = str(step.get("key") or f"s{i + 1}")
            if step.get("type") == "loop":
                members = [m for m in (step.get("body") or [])
                           if isinstance(m, str)]
                self.bodies[key] = members
                for member in members:
                    self.body_of.setdefault(member, key)
            if step.get("type") == "branch":
                for side in ("then", "else"):
                    target = step.get(side)
                    if isinstance(target, str):
                        self.arm_of.setdefault(target, key)

    def structural(self) -> Set[str]:
        return set(self.body_of) | set(self.arm_of)

    def default_after(self, index: int) -> Optional[str]:
        skip = self.structural()
        for j in range(index + 1, len(self.steps)):
            key = str(self.steps[j].get("key") or f"s{j + 1}")
            if key not in skip:
                return key
        return None

    def continuation(self, index: int) -> Optional[str]:
        step = self.steps[index]
        nxt = step.get("next")
        if isinstance(nxt, str):
            return nxt
        return self.default_after(index)

    def successors(self, index: int) -> List[str]:
        """Static outgoing edges (for validation, not execution)."""
        step = self.steps[index]
        key = str(step.get("key") or f"s{index + 1}")
        outs: List[str] = []
        if isinstance(step.get("next"), str):
            outs.append(step["next"])
        elif step.get("type") not in ("branch", "loop"):
            nxt = self.default_after(index)
            if nxt is not None:
                outs.append(nxt)
        if step.get("type") == "branch":
            for side in ("then", "else"):
                if isinstance(step.get(side), str):
                    outs.append(step[side])
        if step.get("type") == "loop":
            body = self.bodies.get(key, [])
            if body:
                outs.append(body[0])
            cont = self.continuation(index)
            if cont is not None:
                outs.append(cont)
        if key in self.body_of:
            members = self.bodies.get(self.body_of[key], [])
            if key in members:
                j = members.index(key)
                if j + 1 < len(members):
                    outs.append(members[j + 1])
                else:
                    # End of body returns to the loop header for
                    # the next iteration (bounded by count).
                    outs.append(self.body_of[key])
        return [o for o in outs if o in self.keys]

    def predecessors(self) -> Dict[str, List[str]]:
        preds: Dict[str, List[str]] = {k: [] for k in self.keys}
        for i in range(len(self.steps)):
            key = str(self.steps[i].get("key") or f"s{i + 1}")
            for nxt in self.successors(i):
                preds[nxt].append(key)
        return preds


def _check_structure(steps: List[Dict[str, Any]],
                     struct: Structure) -> List[Dict[str, str]]:
    errors = []
    preds = struct.predecessors()
    for i, step in enumerate(steps):
        key = str(step.get("key") or f"s{i + 1}")
        where = f"step {i + 1} ({key})"
        if key in struct.body_of or key in struct.arm_of:
            if isinstance(step.get("next"), str):
                errors.append(_err(
                    where, "structural-next",
                    "body members and branch arms run structurally;"
                    " next is ignored there, so it is refused"))
        if key in struct.body_of:
            header = struct.body_of[key]
            fellows = set(struct.bodies.get(header, [])) | {header}
            for pred in preds[key]:
                if pred not in fellows:
                    errors.append(_err(
                        where, "jump-into-body",
                        f"reached from outside loop {header!r} via "
                        f"{pred!r}: enter via the header"))
        if key in struct.arm_of:
            if preds[key] != [struct.arm_of[key]]:
                errors.append(_err(
                    where, "shared-arm",
                    f"branch arm reached from {preds[key]}: arms "
                    f"must be dedicated to one branch"))
    # Acyclicity past loop iteration: drop header-entry edges and
    # require a DAG. Anything cyclic beyond that iterates without
    # a bound and is refused.
    edges: Dict[str, List[str]] = {}
    for i in range(len(steps)):
        key = str(steps[i].get("key") or f"s{i + 1}")
        outs = struct.successors(i)
        if steps[i].get("type") == "loop":
            outs = [o for o in outs
                    if not (o in struct.body_of
                            and struct.body_of[o] == key)]
        edges[key] = outs
    color: Dict[str, int] = {}
    stack: List[str] = []

    def visit(node: str) -> Optional[List[str]]:
        color[node] = 1
        stack.append(node)
        for nxt in edges.get(node, []):
            if color.get(nxt) == 1:
                return stack[stack.index(nxt):] + [nxt]
            if color.get(nxt) is None:
                found = visit(nxt)
                if found:
                    return found
        stack.pop()
        color[node] = 2
        return None

    for key in struct.keys:
        if color.get(key) is None:
            cycle = visit(key)
            if cycle:
                errors.append(_err(
                    f"step ({cycle[0]})", "cycle",
                    "unbounded cycle: " + " -> ".join(cycle)))
                break
    # Reachability from the first step over the full static
    # graph (loop-entry edges kept: bodies count as reached).
    # Skipped when keys collide (duplicate-key is reported
    # separately; there is no coherent graph to walk).
    if steps and 0 in struct.inv and len(struct.keys) == len(steps):
        first = struct.inv[0]
        seen = {first}
        frontier = [first]
        while frontier:
            current = frontier.pop()
            for nxt in struct.successors(struct.keys[current]):
                if nxt not in seen:
                    seen.add(nxt)
                    frontier.append(nxt)
        for key in struct.keys:
            if key not in seen:
                errors.append(_err(
                    f"step ({key})", "unreachable-step",
                    "no flow path reaches this step"))
    return errors


# -- runtime ---------------------------------------------------------------


def evaluate_condition(condition: Mapping[str, Any],
                       resolve: Any) -> bool:
    """Evaluate a validated branch condition (pure, total)."""
    op = condition.get("op")
    left = resolve(condition.get("left"))
    right = condition.get("right")
    left_s, right_s = str(left), str(right)
    if op == "eq":
        return left_s == right_s
    if op == "neq":
        return left_s != right_s
    if op == "contains":
        return right_s in left_s
    try:
        left_n, right_n = float(left_s), float(right_s)
    except ValueError:
        raise FlowError(
            f"condition {op} needs numeric sides, "
            f"got {left_s!r} and {right_s!r}")
    if op == "gt":
        return left_n > right_n
    if op == "lt":
        return left_n < right_n
    if op == "gte":
        return left_n >= right_n
    if op == "lte":
        return left_n <= right_n
    raise FlowError(f"unknown condition op {op!r}")


class Walk:
    """Flow interpreter: yields ("exec", key) and ("loop_done", ...).

    ``decide(step)`` evaluates branch conditions (driver-supplied,
    over live values/outputs). verify-state stops the walk when
    reached. A 200-step execution budget backstops the walk
    regardless of static validation.
    """

    def __init__(self, steps: List[Dict[str, Any]]) -> None:
        self.steps = steps
        self.struct = Structure(steps)
        self.by_key = {str(s.get("key") or f"s{i + 1}"): s
                       for i, s in enumerate(steps)}

    def _after(self, key: str, loops: list) -> Optional[str]:
        """Key to execute after ``key`` completes normally."""
        idx = self.struct.keys[key]
        step = self.steps[idx]
        nxt = step.get("next")
        if isinstance(nxt, str):
            return nxt
        if key in self.struct.arm_of:
            # Arms return to their branch continuation: resolve the
            # BRANCH's after (the stack is unchanged by the arm).
            return self._after_branch(
                self.struct.arm_of[key], loops)
        for frame in reversed(loops):
            if key in frame["body"]:
                members = frame["body"]
                j = members.index(key)
                if j + 1 < len(members):
                    return members[j + 1]
                return ("__loop_end__", frame["loop"])
        return self.struct.default_after(idx)

    def _after_branch(self, branch: str, loops: list) -> Optional[str]:
        idx = self.struct.keys[branch]
        step = self.steps[idx]
        nxt = step.get("next")
        if isinstance(nxt, str):
            return nxt
        # Inside a body: next fellow (or loop-end through it).
        for frame in reversed(loops):
            if branch in frame["body"]:
                members = frame["body"]
                j = members.index(branch)
                if j + 1 < len(members):
                    return members[j + 1]
                return ("__loop_end__", frame["loop"])
        return self.struct.default_after(idx)

    def walk(self, decide: Any) -> Any:
        if not self.steps:
            return
        current: Optional[str] = self.struct.inv[0]
        loops: list = []
        conts: list = []
        executed = 0
        while current is not None:
            executed += 1
            if executed > MAX_EXECUTED_STEPS:
                raise FlowError(
                    "flow execution budget exceeded "
                    f"({MAX_EXECUTED_STEPS} steps)")
            if isinstance(current, tuple):
                # Loop-end marker: iterate or exit with a record.
                _, loop_key = current
                frame = loops[-1]
                assert frame["loop"] == loop_key
                frame["remaining"] -= 1
                if frame["remaining"] > 0:
                    frame["index"] = 0
                    yield ("loop_iter", loop_key,
                           frame["total"] - frame["remaining"])
                    current = frame["body"][0]
                    continue
                loops.pop()
                yield ("loop_done", loop_key, frame["total"])
                current = self._after_loop(loop_key, loops)
                continue
            idx = self.struct.keys[current]
            step = self.steps[idx]
            kind = step.get("type")
            if kind == "loop":
                body = list(self.struct.bodies.get(current, []))
                count = int(step.get("count", 1))
                loops.append({"loop": current, "remaining": count,
                              "total": count, "body": body,
                              "index": 0})
                yield ("loop_iter", current, 0)
                current = body[0] if body else \
                    self._after(current, loops)
                continue
            yield ("exec", current)
            if kind == "verify-state":
                return
            if kind == "branch":
                taken = decide(step)
                if taken not in (step.get("then"), step.get("else")):
                    raise FlowError(
                        f"branch {current} decided "
                        f"untaken side {taken!r}")
                conts.append(self._after_branch(current, loops))
                current = taken
                continue
            nxt = self._after(current, loops)
            if current in self.struct.arm_of:
                # Arms pop their branch continuation instead.
                nxt = conts.pop()
            current = nxt

    def _after_loop(self, loop_key: str, loops: list
                    ) -> Optional[str]:
        idx = self.struct.keys[loop_key]
        step = self.steps[idx]
        nxt = step.get("next")
        if isinstance(nxt, str):
            return nxt
        for frame in reversed(loops):
            if loop_key in frame["body"]:
                members = frame["body"]
                j = members.index(loop_key)
                if j + 1 < len(members):
                    return members[j + 1]
                return ("__loop_end__", frame["loop"])
        return self.struct.default_after(idx)


def render_refs(text: Any, values: Mapping[str, str],
                outputs: Mapping[str, Mapping[str, Any]]) -> Any:
    """Substitute ``{{var}}`` and ``{{steps.key.name}}`` references.

    Unknown variables pass through untouched (existing behavior);
    unknown step outputs FAIL CLOSED — validation guarantees they
    resolve, so a miss at runtime means the producer was skipped.
    """
    if not isinstance(text, str):
        return text

    def replace(match: Any) -> str:
        key, name = match.group(1), match.group(2)
        if key not in outputs or name not in outputs[key]:
            raise FlowError(
                f"output {key}.{name} unavailable "
                f"(producer skipped or failed)")
        return str(outputs[key][name])

    text = STEP_REF_RE.sub(replace, text)
    from workbench import studio as studio_module

    return studio_module.substitute(text, values)


#: Outputs each step kind may publish. Control steps publish
#: their own (taken/iterations/approved/verdict); page steps
#: publish substituted inputs — valid ONLY when the step passed
#: (its postcondition verified equality), so failed steps publish
#: nothing and downstream references fail closed.
HARVESTABLE: Dict[str, tuple] = {
    "navigate": ("url",),
    "fill": ("value",),
    "select": ("value",),
    "verify-text": ("matched",),
    "verify-count": ("count",),
    "branch": ("taken",),
    "loop": ("iterations",),
    "approval": ("approved",),
    "verify-contract": ("verdict",),
}


def harvest(step: Mapping[str, Any], record: Mapping[str, Any],
            values: Mapping[str, str],
            outputs: Mapping[str, Mapping[str, Any]]
            ) -> Dict[str, Any]:
    """Publish a passed page step's outputs (failed → nothing)."""
    if record.get("satisfied") is not True:
        return {}
    kind = step.get("type")
    allowed = HARVESTABLE.get(kind, ())
    declared = step.get("outputs") or {}
    published: Dict[str, Any] = {}
    for name in declared:
        if name not in allowed:
            continue
        if kind == "navigate" and name == "url":
            published[name] = render_refs(
                step.get("url", ""), values, outputs)
        elif kind in ("fill", "select") and name == "value":
            published[name] = render_refs(
                step.get("value", ""), values, outputs)
        elif kind == "verify-text" and name == "matched":
            published[name] = True
        elif kind == "verify-count" and name == "count":
            raw = render_refs(step.get("count", 0), values, outputs)
            published[name] = int(raw) if isinstance(
                raw, int) or str(raw).isdigit() else 0
    # Declared types are checked: a mismatch fails the producer.
    for name, kind_name in declared.items():
        if name not in published:
            continue
        value = published[name]
        ok = (kind_name == "str" and isinstance(value, str)) \
            or (kind_name == "int" and type(value) is int) \
            or (kind_name == "bool" and type(value) is bool)
        if not ok:
            raise FlowError(
                f"output {name} is not {kind_name}")
    return published


def collect_approvals(steps: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Approval gates in list order (dry-run + submit binding)."""
    return [{"key": str(s.get("key") or f"s{i + 1}"),
             "action": str(s.get("action", "")),
             "reason": str(s.get("reason", ""))}
            for i, s in enumerate(steps)
            if isinstance(s, dict) and s.get("type") == "approval"]


def execute_control_step(step: Mapping[str, Any], order: int, *,
                         values: Mapping[str, str],
                         secrets: List[str],
                         outputs: Dict[str, Dict[str, Any]],
                         approvals: Mapping[str, bool],
                         run_id: str = "") -> Dict[str, Any]:
    """Execute one branch/approval/verify-contract step.

    Page-free: control evaluation only. Returns the step record
    (with judged evidence entries) and updates ``outputs``.
    Loop headers are recorded by the driver at loop exit.
    """
    from workbench import studio as studio_module

    kind = step.get("type")
    key = str(step.get("key") or f"s{order}")
    label = str(step.get("label") or "")
    evidence: List[Dict[str, Any]] = []
    record: Dict[str, Any] = {
        "key": key, "order": order, "type": kind, "label": label,
        "idempotent": True, "attempts": [], "evidence": evidence,
    }

    def _done(status: str, satisfied: Any, detail: str) -> Dict[str, Any]:
        record.update(status=status, satisfied=satisfied,
                      detail=studio_module.redact(detail, secrets))
        return record

    if kind == "branch":
        try:
            result = evaluate_condition(
                step.get("condition") or {},
                lambda text: render_refs(text, values, outputs))
        except FlowError as exc:
            return _done("failed", False, str(exc))
        taken = step.get("then") if result else step.get("else")
        side = "then" if result else "else"
        studio_module._record_evidence(evidence, {
            "kind": "branch", "condition": bool(result),
            "side": side, "taken": taken}, 1)
        outputs.setdefault(key, {})["taken"] = taken
        return _done("passed", True, f"branch took {taken}")
    if kind == "approval":
        approved = approvals.get(key, False) is True
        studio_module._record_evidence(evidence, {
            "kind": "approval", "action": str(step.get("action")),
            "approved": approved}, 1)
        outputs.setdefault(key, {})["approved"] = approved
        if not approved:
            return _done("failed", False,
                         f"approval {key} was not presented")
        return _done("passed", True,
                     f"approved: {step.get('action')}")
    if kind == "verify-contract":
        return _execute_contract(
            step, order, record, evidence, outputs, values,
            secrets, run_id)
    raise FlowError(f"{kind} is not a control step")


def _execute_contract(step: Mapping[str, Any], order: int,
                      record: Dict[str, Any],
                      evidence: List[Dict[str, Any]],
                      outputs: Dict[str, Dict[str, Any]],
                      values: Mapping[str, str], secrets: List[str],
                      run_id: str) -> Dict[str, Any]:
    from veritas import contracts as contracts_module
    from workbench.store import utcnow

    key = record["key"]
    task_input: Dict[str, Any] = {}
    try:
        for field, ref in (step.get("inputs") or {}).items():
            refs = referenced_outputs(ref)
            if len(refs) != 1:
                raise FlowError(
                    f"input {field!r} must be one output ref")
            ref_key, ref_name = refs[0]
            if ref_key not in outputs \
                    or ref_name not in outputs[ref_key]:
                raise FlowError(
                    f"input {field!r}: {ref_key}.{ref_name} "
                    f"unavailable")
            task_input[field] = outputs[ref_key][ref_name]
        observations = [{
            "id": f"{key}-outputs", "kind": "studio-outputs",
            "target": key, "task": f"studio:{key}",
            "run_id": run_id or "studio",
            "captured_at": utcnow(),
            "producer": "chimera-studio/1", "observed": True,
            "derived_from": [], "payload": task_input}]
        verdict = contracts_module.judge(
            step.get("contract") or {}, observations,
            task_input, run_id=run_id or "studio",
            task=f"studio:{key}")
    except FlowError as exc:
        return _contract_record(
            record, evidence, outputs, key, None,
            f"unavailable: {exc}", secrets)
    except Exception as exc:  # noqa: BLE001 — judge bugs abstain
        return _contract_record(
            record, evidence, outputs, key, None,
            f"judge error: {type(exc).__name__}: {exc}", secrets)
    if verdict.status == "verified-success":
        satisfied: Any = True
    elif verdict.status == "verified-failure":
        satisfied = False
    else:
        satisfied = None
    detail = "; ".join(
        f"{c.check_id}={'pass' if c.satisfied is True else 'fail' if c.satisfied is False else '?'}"
        for c in verdict.checks) or verdict.status
    return _contract_record(
        record, evidence, outputs, key, satisfied, detail,
        secrets, verdict=verdict.status)


def _contract_record(record: Dict[str, Any],
                     evidence: List[Dict[str, Any]],
                     outputs: Dict[str, Dict[str, Any]],
                     key: str, satisfied: Any, detail: str,
                     secrets: List[str],
                     verdict: str = "unavailable") -> Dict[str, Any]:
    from workbench import studio as studio_module

    studio_module._record_evidence(evidence, {
        "kind": "contract", "verdict": verdict}, 1)
    outputs.setdefault(key, {})["verdict"] = verdict
    status = "passed" if satisfied is True \
        else "failed" if satisfied is False else "undecided"
    record.update(status=status, satisfied=satisfied,
                  detail=studio_module.redact(detail, secrets))
    return record


def loop_done_record(key: str, order: int, iterations: int,
                     label: str = "") -> Dict[str, Any]:
    """Post-body summary record for a loop header step."""
    from workbench import studio as studio_module

    evidence: List[Dict[str, Any]] = []
    studio_module._record_evidence(evidence, {
        "kind": "loop", "iterations": iterations}, 1)
    return {"key": key, "order": order, "type": "loop",
            "label": label, "idempotent": True, "attempts": [],
            "evidence": evidence, "status": "passed",
            "satisfied": True,
            "detail": f"looped {iterations} iterations"}


def plan_order(steps: List[Dict[str, Any]]) -> List[str]:
    """Static execution preview for dry-run: first-pass key order.

    Branches preview via ``then``; loops preview one full body
    pass in listed order. Pure preview — the interpreter decides
    real control flow.
    """
    if not steps:
        return []
    struct = Structure(steps)
    order: List[str] = []
    current: Optional[str] = struct.inv[0]
    seen = set()
    guard = 0
    while current is not None and current not in seen \
            and guard < MAX_EXECUTED_STEPS:
        guard += 1
        seen.add(current)
        order.append(current)
        step = steps[struct.keys[current]]
        if step.get("type") == "branch":
            current = step.get("then")
        elif step.get("type") == "loop":
            for member in struct.bodies.get(current, []):
                if member not in seen:
                    seen.add(member)
                    order.append(member)
            current = struct.continuation(struct.keys[current])
        else:
            current = struct.continuation(struct.keys[current])
    return order
