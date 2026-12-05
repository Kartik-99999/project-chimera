"""Chronicle queries: graph, timeline, failure location, compare, export.

All views derive from the same store rows (executions, events,
actions, verification) plus on-disk artifacts (bundle, receipt),
so graph and timeline agree with the underlying event store by
construction — asserted by tests, not by convention. Pure functions
over store rows: no browser, no model, no network.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional


def _read_json_capped(path: Any, cap: int = 1024 * 1024) -> Any:
    if not path:
        return None
    try:
        with open(path, "rb") as fh:
            data = fh.read(cap + 1)
        if len(data) > cap:
            return None
        return json.loads(data.decode("utf-8"))
    except (OSError, ValueError):
        return None


def locate_failure(record: Mapping[str, Any],
                   checks: List[Mapping[str, Any]],
                   actions: List[Mapping[str, Any]]
                   ) -> Optional[Dict[str, Any]]:
    """Point at where a run failed (or None when nothing failed).

    Prefers decisive evidence: first failed check, else first
    errored action, else the run error type. Undecided checks yield
    an evidence-stage location, never a fabricated cause.
    """
    verdict = record.get("verdict")
    status = record.get("status")
    failed_checks = [c for c in checks
                     if isinstance(c, Mapping)
                     and c.get("satisfied") is False]
    if verdict == "verified-failure" and failed_checks:
        first = failed_checks[0]
        return {"stage": "verification",
                "check_id": first.get("check_id"),
                "detail": first.get("detail", ""),
                "reason": "check failed"}
    error_actions = [a for a in actions
                     if isinstance(a, Mapping)
                     and a.get("outcome") == "error"]
    if status in ("failed", "error") and error_actions:
        first = error_actions[0]
        return {"stage": "execution",
                "action_seq": first.get("seq"),
                "action_type": first.get("action_type"),
                "error_type": first.get("error_type"),
                "reason": "action errored"}
    if status in ("failed", "error"):
        return {"stage": "execution",
                "error_type": record.get("error_type"),
                "reason": "run failed"}
    if verdict == "insufficient-evidence":
        undecided = [c.get("check_id") for c in checks
                     if isinstance(c, Mapping)
                     and c.get("satisfied") is None]
        return {"stage": "evidence",
                "undecided": undecided,
                "reason": "no decisive evidence"}
    return None


def build_timeline(store: Any, exec_id: str, *,
                   kinds: Optional[List[str]] = None,
                   sources: Optional[List[str]] = None,
                   page: int = 1, page_size: int = 100
                   ) -> Dict[str, Any]:
    """Paginated event timeline for one execution."""
    return store.list_events(exec_id, kinds=kinds, sources=sources,
                             page=page, page_size=page_size)


def _replay_status(record: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Offline bundle replay vs the row verdict (best-effort)."""
    bundle_path = record.get("bundle_path")
    if not bundle_path:
        return None
    try:
        from benchmarks import bundles as bundles_module

        result = bundles_module.verify_bundle(bundle_path)
    except Exception:  # noqa: BLE001 — replay never breaks the view
        return {"status": "unavailable", "agree": None,
                "reason": "replay crashed"}
    checks = {c.check_id: c.satisfied for c in result.checks}
    row_checks = {}
    for check in record.get("checks", []) or []:
        if isinstance(check, Mapping) and "check_id" in check:
            satisfied = check.get("satisfied")
            row_checks[check["check_id"]] = (
                None if satisfied is None else bool(satisfied))
    shared = [c for c in checks if c in row_checks]
    agree = bool(shared) and all(
        checks[c] == row_checks[c] for c in shared)
    return {"status": result.status,
            "all_satisfied": result.all_satisfied,
            "agree": agree, "checks": checks}


def build_graph(store: Any, exec_id: str,
                include_replay: bool = True) -> Dict[str, Any]:
    """Evidence graph: run node, events, actions, checks, artifacts.

    Nodes carry stable ids (``event:<id>``, ``action:<seq>``,
    ``check:<id>``, ``run``, ``artifact:<kind>``); edges link
    parents (event chain), refs (events to records), and flow
    (run -> events -> verdict -> receipt). ``failure`` locates the
    failure; ``replay`` reports offline bundle agreement.
    """
    record = store.get_execution(exec_id)
    if record is None:
        raise KeyError(f"unknown execution {exec_id!r}")
    events = store.list_events(exec_id, page_size=500).get("rows", [])
    actions = [a for a in (record.get("actions") or [])
               if isinstance(a, dict)]
    checks = [c for c in (record.get("checks") or [])
              if isinstance(c, dict)]
    nodes: List[Dict[str, Any]] = [{
        "id": "run", "kind": "run",
        "label": (f"{record.get('workflow_id')} "
                  f"({record.get('driver')})"),
        "status": record.get("status"),
        "verdict": record.get("verdict"),
    }]
    edges: List[Dict[str, str]] = []
    for event in events:
        node_id = f"event:{event['id']}"
        nodes.append({
            "id": node_id, "kind": "event",
            "event_kind": event.get("kind"),
            "source": event.get("source"),
            "label": event.get("summary", ""),
            "ts": event.get("ts_wall"),
        })
        if event.get("parent_id") is not None:
            edges.append({"from": f"event:{event['parent_id']}",
                          "to": node_id, "rel": "parent"})
        else:
            edges.append({"from": "run", "to": node_id,
                          "rel": "starts"})
        ref_kind, ref_id = event.get("ref_kind"), event.get("ref_id")
        if ref_kind == "check" and ref_id:
            edges.append({"from": node_id, "to": f"check:{ref_id}",
                          "rel": "about"})
        elif ref_kind == "run":
            edges.append({"from": node_id, "to": "run",
                          "rel": "about"})
        elif ref_kind in ("snapshot", "receipt") and ref_id:
            edges.append({"from": node_id,
                          "to": f"artifact:{ref_kind}",
                          "rel": "about"})
    for action in actions:
        node_id = f"action:{action.get('seq')}"
        nodes.append({
            "id": node_id, "kind": "action",
            "label": (f"{action.get('action_type')}: "
                      f"{action.get('target_summary', '')}"),
            "outcome": action.get("outcome"),
        })
        edges.append({"from": "run", "to": node_id, "rel": "ran"})
    for check in checks:
        satisfied = check.get("satisfied")
        nodes.append({
            "id": f"check:{check.get('check_id')}",
            "kind": "check",
            "label": str(check.get("check_id")),
            "satisfied": satisfied,
        })
    for kind in ("bundle", "receipt", "seal"):
        column = {"bundle": "bundle_path", "receipt": "receipt_path",
                  "seal": "seal_path"}[kind]
        if record.get(column):
            nodes.append({"id": f"artifact:{kind}", "kind": "artifact",
                          "label": kind})
            edges.append({"from": "run", "to": f"artifact:{kind}",
                          "rel": "produced"})
    failure = locate_failure(record, checks, actions)
    replay = _replay_status(record) if include_replay else None
    return {"run": exec_id, "nodes": nodes, "edges": edges,
            "failure": failure, "replay": replay,
            "counts": {"events": len(events),
                       "actions": len(actions),
                       "checks": len(checks)}}


def _norm_check(value: Any) -> Any:
    if value == "<absent>" or value is None:
        return value
    return bool(value)


def compare_runs(store: Any, exec_id: str,
                 base_id: str) -> Dict[str, Any]:
    """Before/after: verdicts, per-check diffs, action counts."""
    current = store.get_execution(exec_id)
    base = store.get_execution(base_id)
    if current is None or base is None:
        raise KeyError("unknown execution")
    current_checks = {c["check_id"]: c.get("satisfied")
                      for c in (current.get("checks") or [])
                      if isinstance(c, dict) and "check_id" in c}
    base_checks = {c["check_id"]: c.get("satisfied")
                   for c in (base.get("checks") or [])
                   if isinstance(c, dict) and "check_id" in c}
    diff = {}
    for check_id in sorted(set(current_checks) | set(base_checks)):
        base_value = _norm_check(base_checks.get(check_id, "<absent>"))
        current_value = _norm_check(
            current_checks.get(check_id, "<absent>"))
        diff[check_id] = {"base": base_value, "current": current_value,
                          "changed": base_value != current_value}
    return {
        "base": {"id": base_id, "status": base.get("status"),
                 "verdict": base.get("verdict"),
                 "actions": len(base.get("actions") or []),
                 "duration_ms": base.get("duration_ms")},
        "current": {"id": exec_id, "status": current.get("status"),
                    "verdict": current.get("verdict"),
                    "actions": len(current.get("actions") or []),
                    "duration_ms": current.get("duration_ms")},
        "checks": diff,
        "verdict_changed": base.get("verdict")
        != current.get("verdict"),
    }


def export_run(store: Any, exec_id: str) -> Dict[str, Any]:
    """Offline-verifiable export: receipt + inline bundle.

    Materialize ``bundle`` back into files and ``verify_bundle``
    recomputes the verdict with zero live dependencies (proven by
    test, not just claimed here).
    """
    record = store.get_execution(exec_id)
    if record is None:
        raise KeyError(f"unknown execution {exec_id!r}")
    receipt = _read_json_capped(record.get("receipt_path"))
    bundle: Optional[Dict[str, Any]] = None
    bundle_path = record.get("bundle_path")
    if bundle_path:
        manifest = _read_json_capped(
            str(Path(bundle_path) / "manifest.json"))
        if isinstance(manifest, dict):
            files: Dict[str, Any] = {}
            ok = True
            for ref in manifest.get("artifacts", []):
                if not isinstance(ref, dict):
                    ok = False
                    break
                rel = ref.get("path", "")
                if not isinstance(rel, str) or not rel \
                        or rel.startswith("/") or ".." in rel.split("/"):
                    ok = False
                    break
                content = _read_json_capped(
                    str(Path(bundle_path) / rel))
                if content is None:
                    ok = False
                    break
                files[rel] = content
            if ok:
                bundle = {"manifest": manifest, "files": files}
    return {"format": "chimera-export/1", "run_id": exec_id,
            "receipt": receipt, "bundle": bundle}
