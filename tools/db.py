"""Read-only test-database queries: parameterized SELECT only.

The fixture opens ``mode=ro`` (unmodifiable even by a hostile
string), the statement must be a single SELECT, values travel as
bound parameters (never interpolation), and rows are capped. The
observation carries the row digest alongside the rows.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict
from urllib.parse import quote as _quote

from tools.tools import Tool, ToolContext, ToolDeniedError, ToolSpec, register

_MAX_ROWS = 1000


def _query(params: Dict[str, Any], ctx: ToolContext,
           budget: float) -> tuple:
    if not ctx.db_path:
        raise ToolDeniedError("db tools need ctx.db_path")
    sql = params["sql"]
    text = sql.strip()
    if not text.lower().startswith("select"):
        raise ToolDeniedError("only single SELECT statements")
    if ";" in text.rstrip(";") or text.count(";") > 1:
        raise ToolDeniedError("only single SELECT statements")
    values = params.get("params", {})
    if not isinstance(values, dict):
        raise ToolDeniedError("params must be an object")
    for key, value in values.items():
        if not isinstance(key, str) or not key.isidentifier():
            raise ToolDeniedError(f"bad param name {key!r}")
        if not isinstance(value, (str, int, float, bool, type(None))):
            raise ToolDeniedError(
                f"param {key!r} must be a scalar")
    path = Path(ctx.db_path)
    if not path.is_file():
        raise ToolDeniedError("database file missing")
    raw = str(path)
    if any(c in raw for c in ("?", "#", "\x00")):
        raise ToolDeniedError("database path must be plain")
    conn = sqlite3.connect(f"file:{_quote(raw, safe='/:')}?mode=ro",
                           uri=True)
    # Statement bound: the budget caps VM instructions via a
    # progress handler, so a runaway SELECT (cartesian join,
    # recursive CTE) aborts instead of hanging the tool call.
    deadline = time.monotonic() + max(1.0, min(float(budget), 30.0))

    def _bounded() -> int:
        return 1 if time.monotonic() >= deadline else 0

    conn.set_progress_handler(_bounded, 1000)
    try:
        cursor = conn.execute(text, values)
        columns = [d[0] for d in (cursor.description or [])]
        rows = [list(r) for r in cursor.fetchmany(_MAX_ROWS + 1)]
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc).lower():
            raise ToolDeniedError(
                "query exceeded its time budget") from None
        raise ToolDeniedError(f"query refused: {exc}") from None
    except sqlite3.Error as exc:
        raise ToolDeniedError(f"query refused: {exc}") from None
    finally:
        conn.close()
    truncated = len(rows) > _MAX_ROWS
    rows = rows[:_MAX_ROWS]
    digest = hashlib.sha256(
        json.dumps(rows, sort_keys=True).encode()).hexdigest()
    observation = {"columns": columns, "count": len(rows),
                   "sha256": digest, "truncated": truncated}
    return {"columns": columns, "rows": rows,
            "truncated": truncated}, observation


def register_all() -> None:
    register(Tool(ToolSpec(
        name="db_query", effects=("db.read",),
        params={"sql": str, "params": dict}, timeout_s=30.0,
        description="Parameterized read-only SELECT"), _query))
