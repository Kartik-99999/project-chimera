"""Disposable-root filesystem tools: contained reads and writes.

One explicit write root per context; every path is resolved and
must stay under it (symlink escapes refused), writes are byte-
capped, and writes are re-read afterwards as the independent
observation. Nothing outside the root is addressable, approvable,
or reachable.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict

from tools.tools import Tool, ToolContext, ToolDeniedError, ToolSpec, register

_WRITE_CAP = 1024 * 1024
_READ_CAP = 4 * 1024 * 1024


def _contained(root: Path, rel: str) -> Path:
    if not isinstance(rel, str) or not rel or rel.startswith("/"):
        raise ToolDeniedError(f"path must be root-relative: {rel!r}")
    candidate = (root / rel).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        raise ToolDeniedError(
            f"path escapes the root: {rel!r}") from None
    return candidate


def _need_root(ctx: ToolContext) -> Path:
    if not ctx.fs_root:
        raise ToolDeniedError("fs tools need ctx.fs_root")
    root = Path(ctx.fs_root)
    if not root.is_dir():
        raise ToolDeniedError("fs root is not a directory")
    return root


def _read(params: Dict[str, Any], ctx: ToolContext,
          budget: float) -> tuple:
    root = _need_root(ctx)
    target = _contained(root, params["path"])
    if not target.is_file() or target.is_symlink():
        raise ToolDeniedError(f"not a readable file: {params['path']!r}")
    data = target.read_bytes()
    if len(data) > _READ_CAP:
        raise ToolDeniedError("file exceeds read cap")
    digest = hashlib.sha256(data).hexdigest()
    try:
        text = data.decode("utf-8")
    except ValueError:
        text = ""
    observation = {"path": params["path"], "bytes": len(data),
                   "sha256": digest}
    return {"text": text[:8000], "bytes": len(data)}, observation


def _write(params: Dict[str, Any], ctx: ToolContext,
           budget: float) -> tuple:
    root = _need_root(ctx)
    target = _contained(root, params["path"])
    data = params["content"].encode("utf-8")
    if len(data) > _WRITE_CAP:
        raise ToolDeniedError("content exceeds 1 MB write cap")
    if target.is_symlink():
        raise ToolDeniedError("refusing to write through a symlink")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / (target.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)
    # Independent re-read from disk.
    back = target.read_bytes()
    observation = {"path": params["path"], "bytes": len(back),
                   "sha256": hashlib.sha256(back).hexdigest(),
                   "matches": back == data}
    return {"written": True, "bytes": len(back)}, observation


def register_all() -> None:
    register(Tool(ToolSpec(
        name="fs_read", effects=("fs.read",),
        params={"path": str}, timeout_s=30.0,
        description="Read a file under the root"), _read))
    register(Tool(ToolSpec(
        name="fs_write", effects=("fs.write",),
        params={"path": str, "content": str}, timeout_s=30.0,
        description="Write a file under the root (re-read)"),
        _write))
