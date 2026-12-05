"""Deterministic adapters: captured state -> observations (pure).

Each adapter turns ALREADY-CAPTURED state into observation envelopes
(see :mod:`veritas.observations`). Adapters never fetch, browse, or
spend: filesystem/git/SQLite adapters read local state with fixed
read-only operations; browser/HTTP adapters pure-map captured dicts
(typically replayed from a G05 evidence bundle). Same input always
yields the same observation.
"""

from __future__ import annotations

import hashlib
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

PRODUCER = "veritas-adapters/1"


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _envelope(kind: str, target: str, task: str, run_id: str,
              payload: Dict[str, Any], *,
              observed: bool = True,
              derived_from: Optional[List[str]] = None,
              captured_at: Optional[str] = None,
              obs_id: Optional[str] = None) -> Dict[str, Any]:
    return {
        "id": obs_id or f"{kind}-{target}",
        "kind": kind,
        "target": target,
        "task": task,
        "run_id": run_id,
        "captured_at": captured_at or _utcnow(),
        "producer": PRODUCER,
        "observed": observed,
        "derived_from": derived_from or [],
        "payload": payload,
    }


# -- browser (pure over a captured page-state dict) ------------------------


def browser_capture(state: Mapping[str, Any], *, task: str,
                    run_id: str, target: str = "page",
                    ) -> Dict[str, Any]:
    """Adapt captured page state (e.g. a bundle snapshot) to one observation."""
    if not isinstance(state, Mapping):
        raise ValueError("browser state must be a mapping")
    payload = dict(state)
    payload.setdefault("url", "")
    return _envelope("browser", target, task, run_id, payload)


# -- http (pure over a captured response dict) -----------------------------


def http_capture(response: Mapping[str, Any], *, task: str,
                 run_id: str, target: str) -> Dict[str, Any]:
    """Adapt a captured HTTP response ({status, headers, body})."""
    if not isinstance(response, Mapping):
        raise ValueError("http response must be a mapping")
    body = response.get("body", "")
    if isinstance(body, str):
        raw = body.encode("utf-8")
    elif isinstance(body, (bytes, bytearray)):
        raw = bytes(body)
    else:
        raise ValueError("http body must be text or bytes")
    payload = {
        "status": response.get("status"),
        "headers": dict(response.get("headers") or {}),
        "body": body if isinstance(body, str) else None,
        "body_sha256": hashlib.sha256(raw).hexdigest(),
        "body_bytes": len(raw),
    }
    return _envelope("http", target, task, run_id, payload)


# -- filesystem ------------------------------------------------------------


def fs_scan(root: Any, *, task: str, run_id: str,
            max_files: int = 10000) -> Dict[str, Any]:
    """Snapshot a directory tree: relative paths + sizes + hashes."""
    base = Path(root)
    if not base.is_dir():
        raise ValueError(f"not a directory: {root!r}")
    files: Dict[str, Dict[str, Any]] = {}
    for path in sorted(base.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(base).as_posix()
        data = path.read_bytes()
        files[rel] = {"bytes": len(data),
                      "sha256": hashlib.sha256(data).hexdigest()}
        if len(files) > max_files:
            raise ValueError("directory exceeds max_files")
    return _envelope("fs", str(base), task, run_id,
                     {"files": files, "names": sorted(files),
                      "count": len(files)})


def fs_diff(before: Mapping[str, Any], after: Mapping[str, Any], *,
            task: str, run_id: str) -> Dict[str, Any]:
    """Derive a before/after transition observation from two scans."""
    for obs in (before, after):
        if not isinstance(obs, Mapping) or obs.get("kind") != "fs":
            raise ValueError("fs_diff needs two fs observations")
        if not isinstance(obs.get("id"), str) or not obs.get("id"):
            raise ValueError("fs_diff needs identified observations")
    payload = {"before": before.get("payload"),
               "after": after.get("payload"),
               "count": {"before": (before.get("payload") or {}).get(
                   "count"),
                         "after": (after.get("payload") or {}).get(
                   "count")},
               "names": {"before": (before.get("payload") or {}).get(
                   "names", []),
                         "after": (after.get("payload") or {}).get(
                   "names", [])}}
    return _envelope("fs-diff", str(after.get("target")), task,
                     run_id, payload, observed=False,
                     derived_from=[before.get("id"), after.get("id")])


# -- git (fixed read-only argv, no shell) -----------------------------------


def _git(repo: str, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", repo, *args], capture_output=True, text=True,
        timeout=30, check=False)
    if completed.returncode != 0:
        raise ValueError(
            f"git {' '.join(args)} failed: "
            f"{completed.stderr.strip()[:200]}")
    return completed.stdout.strip()


def git_describe(repo: Any, rev: str = "HEAD", *, task: str,
                 run_id: str) -> Dict[str, Any]:
    """Describe one commit: sha, author, subject, file list."""
    if not isinstance(rev, str) or not rev or rev.startswith("-"):
        raise ValueError(f"refusing rev {rev!r}")
    repo_path = str(repo)
    sha = _git(repo_path, "rev-parse", "--verify", rev + "^{commit}")
    show = _git(repo_path, "show", "-s", "--format=%an%x00%s", sha)
    author, _, subject = show.partition("\x00")
    files = _git(repo_path, "ls-tree", "-r", "--name-only", sha)
    return _envelope("git", f"{repo_path}@{sha[:12]}", task, run_id,
                     {"sha": sha, "author": author,
                      "subject": subject,
                      "files": files.splitlines()})


# -- sqlite (read-only, SELECT-only) ---------------------------------------


def db_query(db_path: Any, query: str, *, task: str, run_id: str,
             target: Optional[str] = None,
             max_rows: int = 10000) -> Dict[str, Any]:
    """Run one read-only SELECT against a SQLite file.

    The connection opens ``mode=ro`` (the file cannot be modified
    even by a hostile query string), and only single SELECT
    statements are accepted — anything else is refused before any
    database call.
    """
    if not isinstance(query, str):
        raise ValueError("query must be a string")
    text = query.strip()
    if not text.lower().startswith("select"):
        raise ValueError("only single SELECT statements are allowed")
    if ";" in text.rstrip(";") or text.count(";") > 1:
        raise ValueError("only single SELECT statements are allowed")
    path = Path(db_path)
    if not path.is_file():
        raise ValueError(f"not a file: {db_path!r}")
    uri = f"file:{path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        cursor = conn.execute(text)
        columns = [d[0] for d in (cursor.description or [])]
        rows = cursor.fetchmany(max_rows + 1)
    finally:
        conn.close()
    truncated = len(rows) > max_rows
    rows = rows[:max_rows]
    payload = {"query": text, "columns": columns,
               "rows": [list(r) for r in rows],
               "count": len(rows), "truncated": truncated}
    return _envelope("db", target or str(path), task, run_id,
                     payload)
