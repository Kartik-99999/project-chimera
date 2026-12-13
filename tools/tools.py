"""Common typed tool interface with Guard mediation.

A tool is a fixed, reviewed capability: strict params in, a result
plus an INDEPENDENT observation out. :func:`invoke` is the only
entry point: it validates params, binds the exact call to a Guard
capability (``tool.<name>`` + ``{tool, ...raw params}``), executes
under the tool's timeout, and records wall time. Denied effects
raise before anything runs; approved consequential calls carry
their token.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Mapping, Optional

from guard import authz as authz_module

ACTION_PREFIX = "tool."


class ToolError(ValueError):
    """Params invalid, effect denied, or execution failed (typed)."""


class ToolDeniedError(ToolError):
    """Guard or the tool itself refused the effect (nothing ran)."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    effects: tuple
    params: Dict[str, type]
    timeout_s: float = 60.0
    description: str = ""
    required: Optional[tuple] = None  # None means all params


@dataclass(frozen=True)
class ToolResult:
    tool: str
    result: Dict[str, Any]
    observation: Dict[str, Any]
    elapsed_ms: int


@dataclass
class ToolContext:
    """Handles a tool may use. Everything optional except authz.

    ``page``: a (netguard-protected) Playwright page for browser
    tools. ``origins``: approved http(s) origins for fetch tools.
    ``file_roots``: approved local roots for ``file://``
    navigation (empty denies every file URL). ``fs_root``: the
    one disposable root for fs tools. ``db_path``: the read-only
    fixture database. ``shell``: the approved argv registry for
    shell tools. ``workdir``: disposable cwd.
    """

    authz: Any
    page: Any = None
    origins: tuple = ()
    file_roots: tuple = ()
    fs_root: Optional[str] = None
    db_path: Optional[str] = None
    shell: Optional[Mapping[str, tuple]] = None
    workdir: Optional[str] = None
    approval: Optional[str] = None


def _validate_params(spec: ToolSpec, params: Any) -> Dict[str, Any]:
    if not isinstance(params, Mapping):
        raise ToolError(f"{spec.name}: params must be an object")
    unknown = set(params) - set(spec.params)
    if unknown:
        raise ToolDeniedError(
            f"{spec.name}: unknown params {sorted(unknown)}")
    cleaned: Dict[str, Any] = {}
    required = set(spec.params) if spec.required is None \
        else set(spec.required)
    for name, kind in spec.params.items():
        if name not in params:
            if name in required:
                raise ToolError(f"{spec.name}: missing param {name!r}")
            continue
        value = params[name]
        if kind is bool and type(value) is not bool:
            raise ToolError(f"{spec.name}: {name} must be bool")
        if kind is int and type(value) is not int:
            raise ToolError(f"{spec.name}: {name} must be int")
        if kind is str and not isinstance(value, str):
            raise ToolError(f"{spec.name}: {name} must be text")
        if kind is str and len(value) > 8000:
            raise ToolDeniedError(
                f"{spec.name}: {name} exceeds 8000 chars")
        if kind is dict and not isinstance(value, dict):
            raise ToolError(f"{spec.name}: {name} must be an object")
        cleaned[name] = value
    return cleaned


def _authorize(authz: Any, spec: ToolSpec, raw: Mapping[str, Any],
               approval: Optional[str]) -> Dict[str, Any]:
    action = ACTION_PREFIX + spec.name
    scope = {"tool": spec.name}
    bound = {"tool": spec.name, **dict(raw)}
    decision = authz.decide(action, scope)
    if decision.effect == "allow":
        return {"action": action, "decision": "allow"}
    if decision.effect == "deny":
        raise ToolDeniedError(
            f"policy denies {action}: {decision.reason}")
    if not approval:
        raise ToolDeniedError(
            f"{action} needs operator approval "
            f"({decision.reason})")
    try:
        authz.authorize(approval, action, scope, bound)
    except authz_module.AuthzError as exc:
        raise ToolDeniedError(f"approval rejected: {exc}") from None
    return {"action": action, "decision": "approved"}


class Tool:
    """A fixed capability: spec + implementation.

    The implementation receives the effective budget (caller cap,
    at most the spec timeout) and enforces it with its own
    primitives (socket/playwright/subprocess timeouts) — timeouts
    are enforced, never estimated after the fact.
    """

    def __init__(self, spec: ToolSpec,
                 run: Callable[[Dict[str, Any], ToolContext, float],
                               tuple]) -> None:
        self.spec = spec
        self._run = run

    def execute(self, params: Dict[str, Any], ctx: ToolContext,
                budget: float) -> tuple:
        return self._run(params, ctx, budget)


_REGISTRY: Dict[str, Tool] = {}


def register(tool: Tool) -> Tool:
    prior = _REGISTRY.get(tool.spec.name)
    if prior is not None:
        if prior.spec == tool.spec:
            return prior
        raise ToolError(f"tool {tool.spec.name!r} already registered "
                        f"to a different spec")
    _REGISTRY[tool.spec.name] = tool
    return tool


def get_tool(name: Any) -> Tool:
    tool = _REGISTRY.get(name) if isinstance(name, str) else None
    if tool is None:
        raise ToolDeniedError(f"unknown tool {name!r}")
    return tool


def registered_tools() -> tuple:
    return tuple(sorted(_REGISTRY))


def invoke(name: str, params: Any, ctx: ToolContext,
           timeout_s: Optional[float] = None) -> ToolResult:
    """Validate, authorize, and execute one tool call."""
    tool = get_tool(name)
    if not isinstance(params, Mapping):
        raise ToolError(f"{name}: params must be an object")
    raw = dict(params)
    cleaned = _validate_params(tool.spec, params)
    _authorize(ctx.authz, tool.spec, raw, ctx.approval)
    if timeout_s is not None:
        try:
            budget = min(float(timeout_s), tool.spec.timeout_s)
        except (TypeError, ValueError):
            raise ToolError(f"{name}: bad timeout") from None
        budget = max(budget, 1.0)
    else:
        budget = tool.spec.timeout_s
    started = time.monotonic()
    try:
        result, observation = tool.execute(cleaned, ctx, budget)
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001 — typed at the boundary
        raise ToolError(
            f"{name} failed: {type(exc).__name__}: {exc}") from exc
    if not isinstance(result, dict) or not isinstance(observation,
                                                      dict):
        raise ToolError(f"{name}: tool returned malformed result")
    elapsed_ms = int((time.monotonic() - started) * 1000)
    return ToolResult(tool=name, result=result,
                      observation=observation, elapsed_ms=elapsed_ms)
