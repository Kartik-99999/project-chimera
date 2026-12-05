"""Isolated shell commands: reviewed argv allowlists only.

Model-generated shell strings NEVER execute: the call names a
registered command id plus strictly typed slot values, and the
argv is assembled from the template (no shell, `--` before any
path slot). Execution reuses the shared sandbox core (own process
group + kill, scrubbed env, OS sandbox, timeouts, capped logs).
"""

from __future__ import annotations

from typing import Any, Dict

from tools import sandbox as sandbox_module
from tools.tools import Tool, ToolContext, ToolDeniedError, ToolSpec, register


def _run(params: Dict[str, Any], ctx: ToolContext,
         budget: float) -> tuple:
    registry = ctx.shell or {}
    template = registry.get(params["command"])
    if template is None or not isinstance(template, tuple):
        raise ToolDeniedError(
            f"unapproved command {params['command']!r}")
    slots = params.get("slots", {})
    argv: list = []
    for part in template:
        if not isinstance(part, str):
            raise ToolDeniedError("allowlist must be strings")
        if part.startswith("{") and part.endswith("}"):
            name = part[1:-1]
            if name not in slots:
                raise ToolDeniedError(f"missing slot {name!r}")
            value = slots[name]
            if not isinstance(value, str) or not value \
                    or len(value) > 2000 or "\x00" in value:
                raise ToolDeniedError(f"bad slot value {name!r}")
            argv.append(value)
        else:
            argv.append(part)
    if not ctx.workdir:
        raise ToolDeniedError("shell tools need ctx.workdir")
    try:
        record = sandbox_module.run_isolated(
            argv, ctx.workdir, timeout=budget)
    except sandbox_module.SandboxError as exc:
        raise ToolDeniedError(str(exc)) from None
    observation = {
        "command": params["command"],
        "exit_code": record.get("exit_code"),
        "timed_out": record.get("timed_out"),
        "sandbox": record.get("sandbox"),
        "log_sha256": record.get("log_sha256"),
    }
    return {"exit_code": record.get("exit_code"),
            "timed_out": record.get("timed_out"),
            "log_tail": record.get("log_tail", "")}, observation


def register_all() -> None:
    register(Tool(ToolSpec(
        name="shell_run", effects=("shell.exec",),
        params={"command": str, "slots": dict}, timeout_s=300.0,
        description="Run an allowlisted argv template"), _run))
