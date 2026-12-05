"""Rehearsal modes: dry-run inspection vs isolated execution.

``dry_run`` plans without touching a browser (pure). ``rehearse``
executes a studio definition inside one disposable context, then
compares what actually ran against the plan and judges the step
records against contract expectations. Cleanup is proven (the
browser reports disconnected afterwards), never assumed.

A rehearsal exercises the workflow against fixtures; it predicts
nothing about production consequences. No authenticated state is
ever copied in: every rehearsal starts from the proven-clean
initial state.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping

from sandbox.contexts import DisposableContext


def proposed_effects(definition: Mapping[str, Any]) -> List[Dict[str, str]]:
    """Static effect forecast: one entry per step (pure)."""
    from workbench import flow as flow_module

    effects = []
    for i, step in enumerate(definition.get("steps", [])):
        if not isinstance(step, dict):
            continue
        key = str(step.get("key") or f"s{i + 1}")
        kind = str(step.get("type", "?"))
        target = ""
        if kind in ("navigate",):
            target = str(step.get("url", ""))
        elif kind in ("click", "fill", "select", "wait",
                      "verify-text", "verify-count"):
            target = str(step.get("selector", ""))
        elif kind == "branch":
            target = f"{step.get('then')} / {step.get('else')}"
        elif kind == "loop":
            target = f"x{step.get('count')} " + ",".join(
                step.get("body") or [])
        elif kind == "approval":
            target = str(step.get("action", ""))
        elif kind == "verify-contract":
            target = "contract"
        effects.append({"key": key, "type": kind, "target": target})
    flow_module.plan_order(
        [s for s in definition.get("steps", [])
         if isinstance(s, dict)])
    return effects


def dry_run(definition: Mapping[str, Any],
            variables: Mapping[str, Any]) -> Dict[str, Any]:
    """Inspect a plan with zero execution (pure, no browser)."""
    from workbench import studio as studio_module

    environment = definition.get("environment", "demo")
    report = studio_module.dry_run(
        {**definition, "environment": environment}, dict(variables))
    report["proposed"] = proposed_effects(definition)
    report["executed"] = False
    return report


def rehearse(definition: Mapping[str, Any],
             variables: Mapping[str, Any], *,
             playwright: Any, trace_dir: Any,
             approvals: Any = None,
             ) -> Dict[str, Any]:
    """Execute in one disposable context; compare actual vs plan."""
    from workbench import flow as flow_module
    from workbench import studio as studio_module

    environment = definition.get("environment", "demo")
    problems = studio_module.validate_definition(
        {**definition, "environment": environment})
    if problems:
        raise ValueError(
            f"cannot rehearse invalid definition: "
            f"{problems[0]['message']}")
    if flow_module.collect_approvals(
            definition.get("steps", [])) and not approvals:
        raise ValueError(
            "rehearsal needs approvals presented up front")
    proposed = proposed_effects(definition)
    with DisposableContext(playwright) as disposable:
        initial = disposable.reset()
        before = disposable.storage_snapshot()

        def factory(_pw: Any) -> tuple:
            return (disposable.browser, disposable.context,
                    disposable.page)

        result = studio_module.run_studio_chimera(
            definition={**definition, "environment": environment},
            variables=dict(variables), trace_dir=Path(trace_dir),
            browser_factory=factory, approvals=approvals,
            playwright=playwright)
        browser = disposable.browser
    cleaned = True
    try:
        cleaned = not browser.is_connected()
    except Exception:  # noqa: BLE001 — evidence best-effort
        cleaned = False
    import json as _json

    steps_path = studio_module.steps_path_for(
        Path(trace_dir), result.get("run_id", ""))
    try:
        payload = _json.loads(steps_path.read_text(
            encoding="utf-8")) if steps_path.is_file() else {}
    except ValueError:
        payload = {}
    records = payload.get("steps", []) \
        if isinstance(payload, dict) else []
    actual = [{"key": r.get("key"), "type": r.get("type"),
               "status": r.get("status"),
               "satisfied": r.get("satisfied")}
              for r in records if isinstance(r, dict)]
    executed = [a["key"] for a in actual
                if a["status"] not in ("skipped", "not-run")]
    from benchmarks import contracts as contracts_module

    giudizio = studio_module.verify_studio_run(
        None, records,
        {"steps": [{"key": s.get("key"), "order": i + 1,
                    "type": s.get("type"), "label": s.get("label")}
                   for i, s in enumerate(
                       definition.get("steps", []))]})
    checks = giudizio.get("checks", [])
    satisfied = [c.get("satisfied") for c in checks]
    if any(v is False for v in satisfied):
        verdict: Any = "verified-failure"
    elif satisfied and all(v is True for v in satisfied):
        verdict = "verified-success"
    else:
        verdict = contracts_module.derive_verdict(
            result.get("status", "failed"), None)
    return {"initial": initial, "storage_before": before,
            "proposed": proposed, "actual": actual,
            "executed": executed,
            "checks": checks,
            "verdict": verdict,
            "run_success": result.get("success"),
            "cleanup": {"browser_disconnected": cleaned},
            "executed_flag": True}
