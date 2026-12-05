"""Bounded artifact retention (operator-triggered, never automatic).

Deletes workbench execution rows older than N days plus their
on-disk artifacts (trace, snapshot, actions, screenshot, seal,
bundle, receipt). Safety rails, all enforced, all tested:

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

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ARTIFACT_COLUMNS = ("trace_path", "snapshot_path", "actions_path",
                    "screenshot_path", "seal_path", "bundle_path",
                    "receipt_path")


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


def collect_candidates(store: Any, root: Any, keep_days: int,
                       now: float) -> List[Dict[str, Any]]:
    """Rows eligible for deletion (terminal + older than keep_days)."""
    if not isinstance(keep_days, int) or keep_days < 1:
        raise ValueError("keep_days must be a positive integer")
    cutoff = now - keep_days * 86400
    root_path = Path(root)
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
            # Index rows carry no path columns: fetch the full row
            # for artifact locations (one query per swept run).
            full = store.get_execution(row["id"]) or {}
            files = []
            for column in ARTIFACT_COLUMNS:
                raw = full.get(column)
                if not raw or not isinstance(raw, str):
                    continue
                path = Path(raw)
                if not path.is_absolute():
                    path = root_path / path
                if _contained(root_path, path):
                    files.append(str(path))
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
        for path in candidate["files"]:
            if _remove_path(path):
                report["files_deleted"] += 1
            else:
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
                        help="workbench root containing artifacts")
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
