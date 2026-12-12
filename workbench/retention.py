"""Bounded artifact retention (operator-triggered, never automatic).

Deletes workbench execution rows older than N days plus their
on-disk artifacts (trace, snapshot, actions, screenshot, seal,
bundle, receipt) and per-run sidecars (``{id}.png``,
``{id}_sNN.png`` / ``{id}_failNN.png`` captures,
``{id}.teardown.json`` notes). Safety rails, all enforced, all
tested:

- Only terminal runs (never queued/running — a live run's evidence
  is untouchable).
- Only files under the workbench root that the ROW points at, after
  resolving symlinks and verifying containment (a hostile
  ``trace_path`` cannot escape the root).
- Frozen research evidence (``experiments/``, ``artifacts/``,
  ``research/``) is NEVER in scope: retention only sees database
  rows and their workbench-rooted artifacts.
- Dry-run by default: ``--apply`` actually deletes.
- Refuses to run when ``keep_days`` is absurd (< 1) or the database
  is unreachable.

Usage::

    python -m workbench.retention --db workbench.db --days 90
    python -m workbench.retention --db workbench.db --days 90 --apply
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ARTIFACT_COLUMNS = ("trace_path", "snapshot_path", "actions_path",
                    "screenshot_path", "seal_path", "bundle_path",
                    "receipt_path")

SIDECAR_DIRS = ("traces", "screenshots")

_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")


def _parse_ts(value: Any) -> float:
    if not isinstance(value, str) or not value.strip():
        return 0.0
    try:
        return datetime.fromisoformat(
            value.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _contained(root: Path, candidate: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def files_for_run(store: Any, root: Any,
                  exec_id: str) -> List[str]:
    """Contained artifact files for one run: row paths + sidecars.

    Row paths come from the artifact columns (resolved +
    containment-checked). Sidecars are the per-run files the row
    never points at: ``{id}.png``, ``{id}_sNN.png`` /
    ``{id}_failNN.png`` captures, ``{id}.teardown.json`` notes.
    The id charset is validated and directories are listed (no
    globs), so a hostile id cannot escape the sidecar dirs; only
    files/symlinks are returned, never subdirectories.
    """
    root_path = Path(root)
    if not isinstance(exec_id, str) or not _ID_RE.match(exec_id):
        return []
    full = store.get_execution(exec_id) or {}
    files = []
    for column in ARTIFACT_COLUMNS:
        raw = full.get(column)
        if not raw or not isinstance(raw, str):
            continue
        path = Path(raw)
        if not path.is_absolute():
            path = root_path / path
        if not _contained(root_path, path):
            continue
        try:
            # Row paths name files: a directory here is corrupt
            # or hostile, never a legitimate artifact — skip it
            # (symlinks-to-dirs still unlink as links, safely).
            if path.is_dir() and not path.is_symlink():
                continue
        except OSError:
            continue
        files.append(str(path))
    prefixes = (f"{exec_id}.", f"{exec_id}_")
    for dirname in SIDECAR_DIRS:
        try:
            entries = list((root_path / dirname).iterdir())
        except OSError:
            continue
        for entry in entries:
            if not entry.name.startswith(prefixes):
                continue
            try:
                if entry.is_symlink() or entry.is_file():
                    files.append(str(entry))
            except OSError:
                continue
    return sorted(set(files))


def collect_candidates(store: Any, root: Any, keep_days: int,
                       now: float) -> List[Dict[str, Any]]:
    """Rows eligible for deletion (terminal + older than keep_days)."""
    if not isinstance(keep_days, int) or keep_days < 1:
        raise ValueError("keep_days must be a positive integer")
    cutoff = now - keep_days * 86400
    candidates = []
    page = 1
    while True:
        index = store.list_executions(page=page, page_size=200)
        rows = index.get("rows", [])
        if not rows:
            break
        for row in rows:
            if row.get("status") in ("queued", "running", "paused"):
                continue
            completed = _parse_ts(row.get("completed_at"))
            created = _parse_ts(row.get("created_at"))
            stamp = completed or created
            if not stamp or stamp >= cutoff:
                continue
            files = files_for_run(store, root, row["id"])
            candidates.append({"id": row["id"], "files": files,
                               "completed_at": row.get("completed_at")})
        if len(rows) < 200:
            break
        page += 1
    return candidates


def _remove_path(path: str) -> bool:
    target = Path(path)
    try:
        if target.is_symlink() or target.is_file():
            target.unlink()
            return True
        if target.is_dir():
            import shutil

            shutil.rmtree(target)
            return True
    except OSError:
        return False
    return False


def remove_collected(paths: List[str]) -> int:
    """Best-effort removal of collected paths; returns count."""
    removed = 0
    for path in paths:
        if _remove_path(path):
            removed += 1
    return removed


def delete_run_artifacts(store: Any, root: Any,
                         exec_id: str) -> int:
    """Remove one run's contained artifacts; returns files removed.

    Shared by retention sweeps and single-run DELETE: row paths
    plus sidecars, containment-checked, best-effort per file.
    """
    return remove_collected(files_for_run(store, root, exec_id))


def sweep(store: Any, root: Any, keep_days: int, *,
          apply: bool = False,
          now: float = 0.0) -> Dict[str, Any]:
    """Dry-run (default) or apply retention. Returns a full report."""
    candidates = collect_candidates(
        store, root, keep_days,
        now or datetime.now(timezone.utc).timestamp())
    report: Dict[str, Any] = {
        "keep_days": keep_days, "applied": bool(apply),
        "candidates": len(candidates),
        "rows_deleted": 0, "files_deleted": 0,
        "errors": [], "runs": [c["id"] for c in candidates],
    }
    if not apply:
        report["files"] = sum(len(c["files"]) for c in candidates)
        return report
    for candidate in candidates:
        # Remove exactly the collected list (no re-collection).
        # Only survivors count as errors: a file that vanished
        # mid-sweep is already gone, not a sweep failure.
        removed = remove_collected(candidate["files"])
        report["files_deleted"] += removed
        survivors = [p for p in candidate["files"]
                     if os.path.lexists(p)]
        if survivors:
            report["errors"].append(f"unremovable file for "
                                    f"{candidate['id']}")
        try:
            if store.delete_execution(candidate["id"]):
                report["rows_deleted"] += 1
            else:
                report["errors"].append(
                    f"row already gone: {candidate['id']}")
        except Exception as exc:  # noqa: BLE001 — per-row errors
            report["errors"].append(
                f"row {candidate['id']}: {type(exc).__name__}")
    return report


def main(argv: Any = None) -> int:
    import argparse

    from workbench.store import Store

    parser = argparse.ArgumentParser(
        description="Delete old workbench runs + artifacts "
                    "(dry-run unless --apply).")
    parser.add_argument("--db", required=True)
    parser.add_argument("--root", default=".",
                        help="executor artifact root (the directory "
                             "holding traces/ and screenshots/)")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--apply", action="store_true",
                        help="actually delete (default: report only)")
    args = parser.parse_args(argv)
    import json

    try:
        store = Store(args.db)
    except Exception as exc:  # noqa: BLE001 — CLI errors exit 3
        print(f"retention: error: cannot open db: {exc}")
        return 3
    try:
        report = sweep(store, args.root, args.days,
                       apply=args.apply)
    except ValueError as exc:
        print(f"retention: error: {exc}")
        return 3
    finally:
        store.close()
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
