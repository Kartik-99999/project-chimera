"""SQLite storage for workbench executions and imported history.

Raw evidence (traces, snapshots, screenshots, action logs) stays as
files; this database holds the searchable index plus the per-action
and per-check rows that analytics aggregates without opening files.

Verdicts: ``verified-success`` (all P1–P3 satisfied),
``verified-failure`` (checks ran, at least one failed),
``insufficient-evidence`` (checks unavailable — never a success),
``pending`` (not finished). Missing numerics stay NULL, never zero.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

SCHEMA = """
CREATE TABLE IF NOT EXISTS executions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    source TEXT NOT NULL,            -- 'workbench' | 'benchmark'
    source_ref TEXT,                 -- benchmark run id / file
    origin TEXT NOT NULL DEFAULT 'local', -- 'local' | 'external'
    session TEXT NOT NULL DEFAULT 'clean', -- 'clean' | 'user:<profile>'
    workflow_id TEXT NOT NULL,
    driver TEXT NOT NULL,            -- 'chimera' | 'baseline-a' | replay-* arms
    scenario_id TEXT NOT NULL,
    trial_kind TEXT NOT NULL,        -- 'measured' | 'warmup' | 'adhoc' | 'campaign'
    campaign_id TEXT,               -- campaign membership (NULL = standalone)
    trial_seq INTEGER,              -- 1-based trial order within a campaign
    sequence_id TEXT,               -- sequence membership (NULL = standalone)
    step_seq INTEGER,               -- 1-based step order within a sequence
    stage_timings_json TEXT,        -- per-stage durations (JSON, nullable)
    input_id TEXT,
    project_name TEXT,
    status TEXT NOT NULL,            -- queued|running|succeeded|failed|cancelled|error
    verdict TEXT NOT NULL,           -- verified-success|verified-failure|insufficient-evidence|pending
    duration_ms INTEGER,
    error TEXT,
    error_type TEXT,
    failure_category TEXT,
    retries INTEGER,
    actions_count INTEGER,
    trace_path TEXT,
    snapshot_path TEXT,
    screenshot_path TEXT,
    actions_path TEXT,
    seal_path TEXT,                 -- tamper-evident seal sidecar (nullable)
    artifact_bytes INTEGER,         -- sealed artifact total (nullable)
    verifier_error TEXT,            -- judge failure (verdict abstains)
    bundle_path TEXT,               -- offline evidence bundle (nullable)
    receipt_path TEXT,              -- portable receipt (nullable)
    submit_params_json TEXT,        -- validated submit input (nullable)
    progress_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_exec_source ON executions(source);
CREATE INDEX IF NOT EXISTS idx_exec_driver ON executions(driver);
CREATE INDEX IF NOT EXISTS idx_exec_scenario ON executions(scenario_id);
CREATE INDEX IF NOT EXISTS idx_exec_verdict ON executions(verdict);
CREATE INDEX IF NOT EXISTS idx_exec_created ON executions(created_at);
CREATE INDEX IF NOT EXISTS idx_exec_status ON executions(status);

CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    workflow_id TEXT NOT NULL,
    config_json TEXT NOT NULL,      -- validated campaign spec
    versions_json TEXT,             -- app + implementation versions
    status TEXT NOT NULL,           -- draft|running|paused|cancelled|completed|failed
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT,
    total_trials INTEGER NOT NULL,
    finished_trials INTEGER NOT NULL DEFAULT 0,
    consecutive_errors INTEGER NOT NULL DEFAULT 0,
    current_exec_id TEXT,           -- live trial under execution
    stop_reason TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS sequences (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    spec_json TEXT NOT NULL,        -- validated sequence spec
    versions_json TEXT,             -- app + implementation versions
    status TEXT NOT NULL,           -- draft|running|paused|cancelled|completed|failed
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT,
    total_steps INTEGER NOT NULL,
    finished_steps INTEGER NOT NULL DEFAULT 0,
    current_exec_id TEXT,           -- live step under execution
    stop_reason TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS actions (
    exec_id TEXT NOT NULL REFERENCES executions(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    ts TEXT,
    action_type TEXT NOT NULL,
    target_summary TEXT,
    outcome TEXT NOT NULL,           -- ok|error|skipped
    elapsed_ms INTEGER,
    error_type TEXT,
    PRIMARY KEY (exec_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_actions_exec ON actions(exec_id);

CREATE TABLE IF NOT EXISTS verification (
    exec_id TEXT NOT NULL REFERENCES executions(id) ON DELETE CASCADE,
    check_id TEXT NOT NULL,          -- P1|P2|P3|S1..S5
    satisfied INTEGER,               -- 1|0|NULL (NULL = unavailable)
    detail TEXT,
    PRIMARY KEY (exec_id, check_id)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exec_id TEXT NOT NULL REFERENCES executions(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,            -- per-exec monotonic order
    ts_wall TEXT NOT NULL,           -- ISO wall clock
    ts_mono REAL NOT NULL,           -- monotonic seconds (ordering)
    kind TEXT NOT NULL,              -- goal|policy|execution|observation|
                                     -- condition|verdict|receipt|lifecycle
    source TEXT NOT NULL,            -- executor|worker|monitor|judge|
                                     -- operator|system
    correlation_id TEXT,             -- causal group within the run
    parent_id INTEGER,               -- causal parent event id (nullable)
    summary TEXT NOT NULL,           -- short, secret-free by contract
    ref_kind TEXT,                   -- linked record kind or null
    ref_id TEXT,                     -- linked record id or null
    redacted INTEGER NOT NULL DEFAULT 0,
    UNIQUE(exec_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_events_exec ON events(exec_id);
CREATE INDEX IF NOT EXISTS idx_events_kind ON events(exec_id, kind);

CREATE TABLE IF NOT EXISTS studio_workflows (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    environment TEXT NOT NULL,       -- 'demo' | 'saucedemo'
    env_params_json TEXT NOT NULL DEFAULT '{}',
    current_version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS studio_versions (
    workflow_id TEXT NOT NULL REFERENCES studio_workflows(id),
    version INTEGER NOT NULL,
    definition_json TEXT NOT NULL,   -- validated step/variable definition
    created_at TEXT NOT NULL,
    PRIMARY KEY (workflow_id, version)
);
CREATE TABLE IF NOT EXISTS recovery_keys (
    key TEXT PRIMARY KEY,            -- idempotency key (unique)
    exec_id TEXT NOT NULL,           -- run that owns the effect
    effect TEXT NOT NULL,            -- stable effect fingerprint
    status TEXT NOT NULL,            -- reserved|applied|skipped
    result_json TEXT,                -- outcome of the first applier
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    owner TEXT                      -- fencing token (M5-G01 lease)
);
CREATE TABLE IF NOT EXISTS recovery_attempts (
    id TEXT PRIMARY KEY,
    exec_id TEXT NOT NULL,           -- the failed run (never edited)
    strategy TEXT NOT NULL,          -- retry|compensate|manual
    new_exec_id TEXT,                -- recovery run, if any
    status TEXT NOT NULL,            -- proposed|running|done|refused|error
    detail TEXT NOT NULL DEFAULT '',
    checkpoint_json TEXT,            -- frozen completed-prefix audit
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,              -- denial|error|busy|schedule|policy
    severity TEXT NOT NULL,          -- info|warn|critical
    summary TEXT NOT NULL,           -- redacted, <= 280 chars
    ref_kind TEXT,                   -- run|schedule|none
    ref_id TEXT
);
CREATE TABLE IF NOT EXISTS studio_schedules (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL REFERENCES studio_workflows(id),
    version INTEGER NOT NULL,        -- pinned definition version
    variables_json TEXT NOT NULL DEFAULT '{}',
    driver TEXT NOT NULL DEFAULT 'chimera',
    status TEXT NOT NULL,            -- active|done|expired|stopped|error
    max_runs INTEGER NOT NULL,
    runs_fired INTEGER NOT NULL DEFAULT 0,
    interval_s REAL,                 -- NULL = one-shot
    next_run_at TEXT NOT NULL,       -- ISO UTC
    expires_at TEXT NOT NULL,        -- ISO UTC, required bound
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

LIST_COLUMNS = {
    "created_at", "completed_at", "driver", "scenario_id", "verdict",
    "status", "duration_ms", "workflow_id", "source", "trial_kind",
    "origin", "session", "campaign_id", "trial_seq",
    "sequence_id", "step_seq",
}

FILTER_COLUMNS = {
    "source", "driver", "scenario_id", "verdict", "status",
    "workflow_id", "trial_kind", "input_id", "origin", "session",
    "campaign_id", "sequence_id",
}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


#: Recovery-key lease (M5-G01): a "reserved" key untouched for
#: this long is presumed abandoned (owner crashed) and may be
#: taken over. Legitimate holds last seconds (one synchronous
#: recovery call); 600 s is far beyond any honest hold and far
#: below any operator patience for a wedged plan.
RECOVERY_KEY_LEASE_S = 600


def _lease_cutoff(ttl_s: float = RECOVERY_KEY_LEASE_S) -> str:
    return (datetime.now(timezone.utc)
            - timedelta(seconds=ttl_s)).isoformat(
                timespec="milliseconds")


#: Closed chronicle vocabularies (typos fail loudly at record time).
EVENT_KINDS = frozenset({"goal", "policy", "execution", "observation",
                         "condition", "verdict", "receipt", "lifecycle"})
EVENT_SOURCES = frozenset({"executor", "worker", "monitor", "judge",
                           "operator", "system"})


def _locked(method):
    """Serialize Store access across server/worker/monitor threads."""
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    wrapper.__name__ = method.__name__
    return wrapper


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # One connection shared by server, worker, and monitor threads;
        # all access is serialized through _lock.
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path),
                                     check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)
            # Idempotent migration: matched-budget rows imported as
            # 'benchmark' before the three-origin split move to their
            # own label. Frozen run files are untouched.
            self._conn.execute(
                "UPDATE executions SET source='matched-budget' "
                "WHERE source='benchmark' AND "
                "(source_ref LIKE 'mb-v1:%' OR driver LIKE 'replay-%')")
            # Idempotent migration: pre-existing databases lack the
            # origin column; existing rows are local-application
            # history by construction.
            columns = [r[1] for r in self._conn.execute(
                "PRAGMA table_info(executions)").fetchall()]
            if "origin" not in columns:
                self._conn.execute(
                    "ALTER TABLE executions ADD COLUMN origin TEXT "
                    "NOT NULL DEFAULT 'local'")
                self._conn.execute(
                    "UPDATE executions SET origin='external' "
                    "WHERE workflow_id='saucedemo-order'")
            # Idempotent migration: campaign membership + stage
            # timings. Nullable: standalone history stays NULL.
            for column, ddl in (
                    ("campaign_id", "TEXT"),
                    ("trial_seq", "INTEGER"),
                    ("stage_timings_json", "TEXT"),
                    ("sequence_id", "TEXT"),
                    ("step_seq", "INTEGER")):
                if column not in columns:
                    self._conn.execute(
                        f"ALTER TABLE executions ADD COLUMN {column} {ddl}")
                    columns.append(column)
            # Idempotent migration: user sessions. Pre-existing rows
            # ran on clean sessions by construction (profiles did not
            # exist), so the backfilled default is exactly right.
            if "session" not in columns:
                self._conn.execute(
                    "ALTER TABLE executions ADD COLUMN session TEXT "
                    "NOT NULL DEFAULT 'clean'")
                columns.append("session")
            # Idempotent migration: tamper-evident seal sidecar.
            # Nullable: runs finished before this column existed stay
            # NULL and verify as "unsealed", never as sealed.
            if "seal_path" not in columns:
                self._conn.execute(
                    "ALTER TABLE executions ADD COLUMN seal_path TEXT")
                columns.append("seal_path")
            # Idempotent migration: per-run artifact accounting.
            # Nullable: history predating accounting stays NULL
            # (unknown), never zero.
            if "artifact_bytes" not in columns:
                self._conn.execute(
                    "ALTER TABLE executions ADD COLUMN "
                    "artifact_bytes INTEGER")
                columns.append("artifact_bytes")
            # Idempotent migration: verifier-failure marker. A judge
            # crash is distinct from a run failure; pre-existing rows
            # predate the distinction and stay NULL.
            if "verifier_error" not in columns:
                self._conn.execute(
                    "ALTER TABLE executions ADD COLUMN "
                    "verifier_error TEXT")
                columns.append("verifier_error")
            # Idempotent migration: offline evidence bundle pointer.
            if "bundle_path" not in columns:
                self._conn.execute(
                    "ALTER TABLE executions ADD COLUMN "
                    "bundle_path TEXT")
                columns.append("bundle_path")
            # Idempotent migration: portable receipt pointer.
            if "receipt_path" not in columns:
                self._conn.execute(
                    "ALTER TABLE executions ADD COLUMN "
                    "receipt_path TEXT")
                columns.append("receipt_path")
            # Idempotent migration: original submit params (G20).
            # Retries replay the exact validated input; rows that
            # predate it cannot retry (NULL, never guessed).
            if "submit_params_json" not in columns:
                self._conn.execute(
                    "ALTER TABLE executions ADD COLUMN "
                    "submit_params_json TEXT")
                columns.append("submit_params_json")
            # Idempotent migration: recovery-key owner (M5-G01).
            # Crash-fencing token for reservation takeover: rows
            # predating it stay NULL and are treated as ownerless
            # (stale reservations heal on next contact).
            key_columns = [r[1] for r in self._conn.execute(
                "PRAGMA table_info(recovery_keys)").fetchall()]
            if "owner" not in key_columns:
                self._conn.execute(
                    "ALTER TABLE recovery_keys ADD COLUMN "
                    "owner TEXT")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_exec_campaign "
                "ON executions(campaign_id)")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_exec_sequence "
                "ON executions(sequence_id)")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def backup_to(self, dest: Any) -> Path:
        """WAL-safe snapshot of the database (online backup API).

        Takes the store lock, so the snapshot is transactionally
        consistent even with live workers. Restoring = opening the
        snapshot with Store (plus copying the artifact tree beside
        it). Returns the destination path.
        """
        target = Path(dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            fresh = sqlite3.connect(str(target))
            try:
                self._conn.backup(fresh)
            finally:
                fresh.close()
        return target

    # -- writes --------------------------------------------------------

    @_locked
    def create_execution(self, record: Mapping[str, Any]) -> str:
        exec_id = str(record.get("id") or uuid.uuid4())
        row = {
            "id": exec_id,
            "created_at": record.get("created_at") or utcnow(),
            "completed_at": record.get("completed_at"),
            "source": record.get("source", "workbench"),
            "source_ref": record.get("source_ref"),
            "origin": record.get("origin", "local"),
            "session": record.get("session", "clean"),
            "workflow_id": record["workflow_id"],
            "driver": record["driver"],
            "scenario_id": record["scenario_id"],
            "trial_kind": record.get("trial_kind", "adhoc"),
            "campaign_id": record.get("campaign_id"),
            "trial_seq": record.get("trial_seq"),
            "sequence_id": record.get("sequence_id"),
            "step_seq": record.get("step_seq"),
            "stage_timings_json": record.get("stage_timings_json"),
            "input_id": record.get("input_id"),
            "project_name": record.get("project_name"),
            "status": record.get("status", "queued"),
            "verdict": record.get("verdict", "pending"),
            "duration_ms": record.get("duration_ms"),
            "error": record.get("error"),
            "error_type": record.get("error_type"),
            "failure_category": record.get("failure_category"),
            "retries": record.get("retries"),
            "actions_count": record.get("actions_count"),
            "trace_path": record.get("trace_path"),
            "snapshot_path": record.get("snapshot_path"),
            "screenshot_path": record.get("screenshot_path"),
            "actions_path": record.get("actions_path"),
            "submit_params_json": record.get("submit_params_json"),
            "progress_json": record.get("progress_json"),
        }
        cols = ", ".join(row)
        self._conn.execute(
            f"INSERT INTO executions ({cols}) "
            f"VALUES ({', '.join('?' for _ in row)})",
            list(row.values()),
        )
        self._conn.commit()
        return exec_id

    # Writable execution columns, shared by update_execution and
    # complete_execution_if_open (single source; do not fork).
    _EXECUTION_COLUMNS = frozenset({
        "completed_at", "status", "verdict", "duration_ms", "error",
        "error_type", "failure_category", "retries", "actions_count",
        "trace_path", "snapshot_path", "screenshot_path",
        "actions_path", "seal_path", "progress_json", "project_name",
        "stage_timings_json", "artifact_bytes", "verifier_error",
        "bundle_path", "receipt_path",
    })

    @_locked
    def update_execution(self, exec_id: str,
                         fields: Mapping[str, Any]) -> None:
        updates = {k: v for k, v in fields.items()
                   if k in self._EXECUTION_COLUMNS}
        if not updates:
            return
        self._conn.execute(
            f"UPDATE executions SET {', '.join(f'{k}=?' for k in updates)} "
            f"WHERE id=?",
            [*updates.values(), exec_id],
        )
        self._conn.commit()

    @_locked
    def count_open_executions(self) -> int:
        """Queued + running executions (admission control input)."""
        row = self._conn.execute(
            "SELECT COUNT(*) FROM executions "
            "WHERE status IN ('queued', 'running', 'paused')"
            ).fetchone()
        return int(row[0])

    @_locked
    def complete_execution_if_open(self, exec_id: str,
                                   fields: Mapping[str, Any]) -> bool:
        """Settle a run exactly once; False when already terminal.

        The worker, the timeout monitor, and the error path race to
        finish a run. A read-then-write here loses (a success can
        overwrite a timeout or vice versa), so the state transition
        is one conditional UPDATE: only ``queued``/``running`` rows
        move, and the winner is whoever commits first.
        """
        updates = {k: v for k, v in fields.items()
                   if k in self._EXECUTION_COLUMNS}
        if not updates:
            return False
        cursor = self._conn.execute(
            f"UPDATE executions SET {', '.join(f'{k}=?' for k in updates)} "
            f"WHERE id=? AND status IN ('queued', 'running', "
            f"'paused')",
            [*updates.values(), exec_id],
        )
        self._conn.commit()
        settled = cursor.rowcount > 0
        if settled:
            for hook in list(getattr(self, "_terminal_hooks", [])):
                try:
                    hook(exec_id, updates)
                except Exception:  # noqa: BLE001 — hooks never block
                    pass
        return settled

    def on_terminal(self, hook: Any) -> None:
        """Register a settle callback (telemetry, tests)."""
        with self._lock:
            hooks = getattr(self, "_terminal_hooks", None)
            if hooks is None:
                hooks = self._terminal_hooks = []
            hooks.append(hook)

    def _row_open(self, exec_id: str) -> bool:
        """Whether the row can still move (call under @_locked)."""
        row = self._conn.execute(
            "SELECT status FROM executions WHERE id=?",
            (exec_id,)).fetchone()
        return row is not None and row[0] in (
            "queued", "running", "paused")

    @_locked
    def replace_actions_if_open(
            self, exec_id: str,
            actions: Sequence[Mapping[str, Any]]) -> bool:
        """Fenced child write: False (no write) on terminal rows.

        The timeout monitor and the worker race at finish: the
        row settle is CAS-guarded, and this extends the fence to
        the child tables so a late worker cannot rewrite
        checks/actions after the settle. Worker paths must use
        the fenced variants; the unfenced primitives below are
        for imports and fixtures only.
        """
        if not self._row_open(exec_id):
            return False
        self.replace_actions(exec_id, actions)
        return True

    @_locked
    def replace_verification_if_open(
            self, exec_id: str,
            checks: Sequence[Mapping[str, Any]]) -> bool:
        """Fenced child write: False (no write) on terminal rows."""
        if not self._row_open(exec_id):
            return False
        self.replace_verification(exec_id, checks)
        return True

    @_locked
    def touch_progress_if_open(self, exec_id: str,
                               progress_json: str) -> bool:
        """Guarded progress write: False on terminal/missing rows."""
        cursor = self._conn.execute(
            "UPDATE executions SET progress_json=? "
            "WHERE id=? AND status IN ('queued', 'running', "
            "'paused')",
            [progress_json, exec_id],
        )
        self._conn.commit()
        return cursor.rowcount > 0

    @_locked
    def transition_execution(
            self, exec_id: str, from_statuses: Sequence[str],
            to_status: str) -> bool:
        """Atomic status step: False unless the row is IN from_*.

        Pause/resume/expiry race the timeout monitor: read-then-
        write would resurrect a just-settled terminal row (M4-G03
        review H1). The conditional UPDATE makes the loser fail
        instead of flipping a verdict back to open.
        """
        allowed = {"queued", "running", "paused",
                   "succeeded", "failed", "error", "cancelled"}
        if to_status not in allowed or not from_statuses:
            return False
        wanted = [s for s in from_statuses if s in allowed]
        if not wanted:
            return False
        placeholders = ",".join("?" for _ in wanted)
        cursor = self._conn.execute(
            f"UPDATE executions SET status=? WHERE id=? AND "
            f"status IN ({placeholders})",
            [to_status, exec_id, *wanted],
        )
        self._conn.commit()
        return cursor.rowcount > 0

    @_locked
    def replace_actions(self, exec_id: str,
                        actions: Sequence[Mapping[str, Any]]) -> None:
        self._conn.execute("DELETE FROM actions WHERE exec_id=?", (exec_id,))
        self._conn.executemany(
            "INSERT INTO actions (exec_id, seq, ts, action_type, "
            "target_summary, outcome, elapsed_ms, error_type) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(exec_id, a.get("seq", i), a.get("ts"),
              a.get("action_type", "?"), a.get("target_summary"),
              a.get("outcome", "ok"), a.get("elapsed_ms"),
              a.get("error_type"))
             for i, a in enumerate(actions)],
        )
        self._conn.commit()

    @_locked
    def replace_verification(
            self, exec_id: str,
            checks: Sequence[Mapping[str, Any]]) -> None:
        self._conn.execute(
            "DELETE FROM verification WHERE exec_id=?", (exec_id,))
        self._conn.executemany(
            "INSERT INTO verification (exec_id, check_id, satisfied, detail) "
            "VALUES (?, ?, ?, ?)",
            [(exec_id, c["check_id"],
              None if c.get("satisfied") is None else int(c["satisfied"]),
              c.get("detail"))
             for c in checks],
        )
        self._conn.commit()

    @_locked
    def delete_execution(self, exec_id: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM executions WHERE id=?", (exec_id,))
        self._conn.execute("DELETE FROM actions WHERE exec_id=?", (exec_id,))
        self._conn.execute(
            "DELETE FROM verification WHERE exec_id=?", (exec_id,))
        self._conn.execute("DELETE FROM events WHERE exec_id=?",
                           (exec_id,))
        self._conn.execute("DELETE FROM recovery_attempts WHERE exec_id=?",
                           (exec_id,))
        self._conn.execute("DELETE FROM recovery_keys WHERE exec_id=?",
                           (exec_id,))
        self._conn.commit()
        return cur.rowcount > 0

    # -- chronicle events ------------------------------------------------

    @_locked
    def record_event(self, exec_id: str, kind: str, source: str,
                     summary: str, *,
                     correlation_id: Optional[str] = None,
                     parent_id: Optional[int] = None,
                     ref_kind: Optional[str] = None,
                     ref_id: Optional[str] = None,
                     redacted: bool = False) -> int:
        """Append one chronicle event; returns its row id.

        Kind/source are closed vocabularies (typos fail loudly);
        summaries are capped at 280 chars and MUST be secret-free
        (callers pass types/counts/ids, never values).
        """
        if kind not in EVENT_KINDS:
            raise ValueError(f"unknown event kind {kind!r}")
        if source not in EVENT_SOURCES:
            raise ValueError(f"unknown event source {source!r}")
        if not isinstance(summary, str) or not summary:
            raise ValueError("event summary must be non-empty")
        row = self._conn.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM events WHERE exec_id=?",
            (exec_id,)).fetchone()
        if parent_id is None:
            # Causal chain by default: each event's parent is the
            # previous one (serialized by the store lock, so the
            # chain reflects true append order across threads).
            prev = self._conn.execute(
                "SELECT id FROM events WHERE exec_id=? "
                "ORDER BY seq DESC LIMIT 1", (exec_id,)).fetchone()
            parent_id = prev[0] if prev else None
        cur = self._conn.execute(
            "INSERT INTO events (exec_id, seq, ts_wall, ts_mono, kind, "
            "source, correlation_id, parent_id, summary, ref_kind, "
            "ref_id, redacted) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
            "?, ?)",
            (exec_id, int(row[0]) + 1, utcnow(), time.monotonic(),
             kind, source, correlation_id, parent_id,
             summary[:280],
             ref_kind if ref_kind is None or isinstance(ref_kind, str)
             else str(ref_kind),
             ref_id if ref_id is None or isinstance(ref_id, str)
             else str(ref_id),
             1 if redacted else 0))
        self._conn.commit()
        return int(cur.lastrowid)

    @_locked
    def list_events(self, exec_id: str, *,
                    kinds: Optional[List[str]] = None,
                    sources: Optional[List[str]] = None,
                    page: int = 1, page_size: int = 100
                    ) -> Dict[str, Any]:
        """Paginated, filterable event log for one execution."""
        clauses = ["exec_id=?"]
        args: List[Any] = [exec_id]
        if kinds:
            clauses.append("kind IN (%s)" % ",".join("?" * len(kinds)))
            args.extend(kinds)
        if sources:
            clauses.append(
                "source IN (%s)" % ",".join("?" * len(sources)))
            args.extend(sources)
        where = " AND ".join(clauses)
        total = self._conn.execute(
            f"SELECT COUNT(*) FROM events WHERE {where}",
            tuple(args)).fetchone()[0]
        page = max(1, int(page))
        page_size = min(500, max(1, int(page_size)))
        rows = self._conn.execute(
            f"SELECT id, exec_id, seq, ts_wall, ts_mono, kind, source,"
            f" correlation_id, parent_id, summary, ref_kind, ref_id,"
            f" redacted FROM events WHERE {where} ORDER BY seq "
            f"LIMIT ? OFFSET ?",
            tuple(args) + (page_size, (page - 1) * page_size))
        return {"rows": [dict(r) for r in rows], "page": page,
                "page_size": page_size, "total": total}

    # -- studio workflows ----------------------------------------------

    @_locked
    def create_studio_workflow(self, record: Mapping[str, Any]) -> str:
        workflow_id = str(record.get("id") or uuid.uuid4())
        now = utcnow()
        self._conn.execute(
            "INSERT INTO studio_workflows (id, name, description, "
            "environment, env_params_json, current_version, created_at, "
            "updated_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
            (workflow_id, record["name"],
             record.get("description", ""),
             record["environment"],
             json.dumps(record.get("env_params") or {}),
             now, now),
        )
        self._conn.commit()
        return workflow_id

    @_locked
    def save_studio_version(self, workflow_id: str,
                            definition: Mapping[str, Any]) -> int:
        row = self._conn.execute(
            "SELECT current_version FROM studio_workflows WHERE id=?",
            (workflow_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown studio workflow {workflow_id!r}")
        version = int(row["current_version"]) + 1
        self._conn.execute(
            "INSERT INTO studio_versions (workflow_id, version, "
            "definition_json, created_at) VALUES (?, ?, ?, ?)",
            (workflow_id, version, json.dumps(definition), utcnow()),
        )
        self._conn.execute(
            "UPDATE studio_workflows SET current_version=?, "
            "updated_at=? WHERE id=?",
            (version, utcnow(), workflow_id),
        )
        self._conn.commit()
        return version

    @_locked
    def get_studio_workflow(
            self, workflow_id: str,
            version: Optional[int] = None) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM studio_workflows WHERE id=?",
            (workflow_id,)).fetchone()
        if row is None:
            return None
        record = dict(row)
        record["env_params"] = json.loads(
            record.get("env_params_json") or "{}")
        want = version if version is not None else record[
            "current_version"]
        ver = self._conn.execute(
            "SELECT version, definition_json, created_at "
            "FROM studio_versions WHERE workflow_id=? AND version=?",
            (workflow_id, want)).fetchone()
        versions = [r["version"] for r in self._conn.execute(
            "SELECT version FROM studio_versions WHERE workflow_id=? "
            "ORDER BY version", (workflow_id,)).fetchall()]
        record["versions"] = versions
        if ver is None:
            record["version"] = None
            record["definition"] = None
        else:
            record["version"] = ver["version"]
            record["definition"] = json.loads(ver["definition_json"])
            record["version_created_at"] = ver["created_at"]
        return record

    @_locked
    def list_studio_workflows(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._conn.execute(
            "SELECT id, name, description, environment, current_version, "
            "created_at, updated_at FROM studio_workflows "
            "ORDER BY updated_at DESC").fetchall()]

    @_locked
    def clone_studio_workflow(self, workflow_id: str) -> str:
        source = self.get_studio_workflow(workflow_id)
        if source is None:
            raise KeyError(f"unknown studio workflow {workflow_id!r}")
        new_id = self.create_studio_workflow({
            "name": f"{source['name']} (copy)",
            "description": source.get("description", ""),
            "environment": source["environment"],
            "env_params": source.get("env_params") or {},
        })
        if source.get("definition") is not None:
            self.save_studio_version(new_id, source["definition"])
        return new_id

    # -- recovery ------------------------------------------------------

    @_locked
    def reserve_recovery_key(self, key: str, exec_id: str,
                             effect: str,
                             owner: Optional[str] = None,
                             ttl_s: float = RECOVERY_KEY_LEASE_S
                             ) -> Dict[str, Any]:
        """Reserve an idempotency key, or return the existing row.

        First caller wins (UNIQUE key): repeats get
        ``duplicate: True`` with the first applier's result and
        must NOT re-execute. Returns the row plus ``duplicate``.

        Crash recovery (M5-G01): a ``reserved`` row older than
        ``ttl_s`` is presumed abandoned (its owner crashed
        mid-recovery) and may be TAKEN OVER by a caller that
        passes ``owner``: the takeover is one conditional UPDATE,
        so concurrent takers single-win (the loser re-reads a
        duplicate). Takeover returns ``duplicate: False`` plus
        ``takeover: True`` and the ``prior`` row; the caller
        marks the orphaned attempt (outcome unknown) and
        re-drives only under a fresh operator decision — never
        an automatic repeat. Callers without ``owner`` keep the
        legacy behavior (stale rows read as duplicates).
        """
        row = self._conn.execute(
            "SELECT * FROM recovery_keys WHERE key=?",
            (key,)).fetchone()
        if row is not None:
            found = dict(row)
            if owner is not None and found.get("status") == \
                    "reserved" and str(
                        found.get("updated_at") or "") <= \
                    _lease_cutoff(ttl_s):
                now = utcnow()
                won = self._conn.execute(
                    "UPDATE recovery_keys SET exec_id=?, effect=?, "
                    "result_json=NULL, owner=?, created_at=?, "
                    "updated_at=? WHERE key=? AND status='reserved' "
                    "AND updated_at <= ?",
                    (exec_id, effect, owner, now, now, key,
                     _lease_cutoff(ttl_s)))
                self._conn.commit()
                if won.rowcount == 1:
                    return {"key": key, "exec_id": exec_id,
                            "effect": effect, "status": "reserved",
                            "result_json": None, "owner": owner,
                            "created_at": now, "updated_at": now,
                            "duplicate": False, "takeover": True,
                            "prior": found}
                row = self._conn.execute(
                    "SELECT * FROM recovery_keys WHERE key=?",
                    (key,)).fetchone()
                if row is None:
                    raise ValueError(
                        f"recovery key {key!r} vanished mid-takeover")
                found = dict(row)
            found["duplicate"] = True
            return found
        now = utcnow()
        try:
            self._conn.execute(
                "INSERT INTO recovery_keys (key, exec_id, effect, "
                "status, created_at, updated_at, owner) VALUES "
                "(?, ?, ?, 'reserved', ?, ?, ?)",
                (key, exec_id, effect, now, now, owner))
            self._conn.commit()
        except Exception:
            row = self._conn.execute(
                "SELECT * FROM recovery_keys WHERE key=?",
                (key,)).fetchone()
            if row is None:
                raise
            found = dict(row)
            found["duplicate"] = True
            return found
        return {"key": key, "exec_id": exec_id, "effect": effect,
                "status": "reserved", "result_json": None,
                "owner": owner,
                "created_at": now, "updated_at": now,
                "duplicate": False}

    @_locked
    def complete_recovery_key(self, key: str, status: str,
                              result: Any = None,
                              owner: Optional[str] = None,
                              fenced: bool = False) -> bool:
        """Mark a key applied/skipped. Returns True when this call
        owned the row.

        With ``fenced=True`` the update is conditional on the
        fencing token: a wedged owner's late completion after a
        takeover is a no-op (False), never an overwrite. Legacy
        callers (no ``fenced``) keep the unconditional update.
        """
        if status not in ("applied", "skipped"):
            raise ValueError(f"bad key status {status!r}")
        blob = json.dumps(result) if result is not None else None
        if not fenced:
            self._conn.execute(
                "UPDATE recovery_keys SET status=?, result_json=?, "
                "updated_at=? WHERE key=?",
                (status, blob, utcnow(), key))
            self._conn.commit()
            return True
        won = self._conn.execute(
            "UPDATE recovery_keys SET status=?, result_json=?, "
            "updated_at=? WHERE key=? AND status='reserved' AND "
            "owner IS ?",
            (status, blob, utcnow(), key, owner))
        self._conn.commit()
        return won.rowcount == 1

    @_locked
    def release_recovery_key(self, key: str,
                             owner: Optional[str] = None,
                             fenced: bool = False) -> bool:
        """Drop a key so a refused/errored plan may be retried.

        Refusals and errors are recorded on the attempt row (kept
        as audit); the key itself must not tombstone the plan, or
        an approved resubmission could never execute. With
        ``fenced=True`` the delete is conditional on the fencing
        token (a stale holder never releases a new owner's key);
        returns True when this call owned the row.
        """
        if not fenced:
            self._conn.execute(
                "DELETE FROM recovery_keys WHERE key=?", (key,))
            self._conn.commit()
            return True
        won = self._conn.execute(
            "DELETE FROM recovery_keys WHERE key=? AND "
            "status='reserved' AND owner IS ?",
            (key, owner))
        self._conn.commit()
        return won.rowcount == 1

    @_locked
    def list_stale_recovery_keys(
            self, ttl_s: float = RECOVERY_KEY_LEASE_S
            ) -> List[Dict[str, Any]]:
        """Reserved keys older than the lease (cleanup candidates)."""
        rows = self._conn.execute(
            "SELECT * FROM recovery_keys WHERE status='reserved' "
            "AND updated_at <= ? ORDER BY updated_at",
            (_lease_cutoff(ttl_s),)).fetchall()
        return [dict(row) for row in rows]

    @_locked
    def create_recovery_attempt(
            self, record: Mapping[str, Any]) -> str:
        attempt_id = str(record.get("id") or uuid.uuid4())
        row = {
            "id": attempt_id,
            "exec_id": record["exec_id"],
            "strategy": record["strategy"],
            "new_exec_id": record.get("new_exec_id"),
            "status": record.get("status", "proposed"),
            "detail": record.get("detail", ""),
            "checkpoint_json": record.get("checkpoint_json"),
            "created_at": record.get("created_at") or utcnow(),
            "updated_at": record.get("updated_at") or utcnow(),
        }
        cols = ", ".join(row)
        self._conn.execute(
            f"INSERT INTO recovery_attempts ({cols}) "
            f"VALUES ({', '.join('?' for _ in row)})",
            list(row.values()))
        self._conn.commit()
        return attempt_id

    @_locked
    def update_recovery_attempt(self, attempt_id: str,
                                fields: Mapping[str, Any]) -> None:
        allowed = {"status", "new_exec_id", "detail",
                   "checkpoint_json"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        updates["updated_at"] = utcnow()
        self._conn.execute(
            f"UPDATE recovery_attempts SET "
            f"{', '.join(f'{k}=?' for k in updates)} WHERE id=?",
            [*updates.values(), attempt_id])
        self._conn.commit()

    @_locked
    def list_recovery_attempts(
            self, exec_id: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._conn.execute(
            "SELECT * FROM recovery_attempts WHERE exec_id=? "
            "ORDER BY created_at", (exec_id,)).fetchall()]

    @_locked
    def count_recovery_retries(self, exec_id: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM recovery_attempts WHERE "
            "exec_id=? AND strategy='retry' AND status IN "
            "('running', 'done')", (exec_id,)).fetchone()
        return int(row[0])

    @_locked
    def claim_retry_slot(self, attempt_id: str, exec_id: str,
                         max_retries: int) -> bool:
        """Atomically claim one retry-budget slot (or refuse).

        Count-then-act across two calls races: two concurrent
        retries could both see 2/3 and both run. This claims
        under the store lock instead — the count check and the
        proposed->running transition are one atomic step, so at
        most ``max_retries`` retries ever leave 'proposed'.
        """
        row = self._conn.execute(
            "SELECT COUNT(*) FROM recovery_attempts WHERE "
            "exec_id=? AND strategy='retry' AND status IN "
            "('running', 'done')", (exec_id,)).fetchone()
        if int(row[0]) >= max_retries:
            return False
        cursor = self._conn.execute(
            "UPDATE recovery_attempts SET status='running', "
            "updated_at=? WHERE id=? AND status='proposed'",
            (utcnow(), attempt_id))
        self._conn.commit()
        return cursor.rowcount == 1

    # -- alerts ----------------------------------------------------------

    @_locked
    def record_alert(self, kind: str, severity: str, summary: str, *,
                     ref_kind: Optional[str] = None,
                     ref_id: Optional[str] = None) -> int:
        """Append one redacted alert; returns its row id.

        Summaries are capped at 280 chars. Callers pass
        types/counts/ids, never values (same rule as events).
        Oldest rows past 1000 are pruned on write.
        """
        if kind not in ("denial", "error", "busy", "schedule",
                        "policy"):
            raise ValueError(f"unknown alert kind {kind!r}")
        if severity not in ("info", "warn", "critical"):
            raise ValueError(f"bad severity {severity!r}")
        if not isinstance(summary, str) or not summary:
            raise ValueError("alert summary must be non-empty")
        cursor = self._conn.execute(
            "INSERT INTO alerts (created_at, kind, severity, summary,"
            " ref_kind, ref_id) VALUES (?, ?, ?, ?, ?, ?)",
            (utcnow(), kind, severity, summary[:280], ref_kind,
             ref_id))
        self._conn.execute(
            "DELETE FROM alerts WHERE id NOT IN (SELECT id FROM "
            "alerts ORDER BY id DESC LIMIT 1000)")
        self._conn.commit()
        return int(cursor.lastrowid or 0)

    @_locked
    def list_recent_events(self, limit: int = 200
                           ) -> List[Dict[str, Any]]:
        """Newest events across all runs (bounded, for streaming)."""
        limit = min(500, max(1, int(limit)))
        return [dict(r) for r in self._conn.execute(
            "SELECT id, exec_id, seq, kind, source, summary FROM "
            "events ORDER BY id DESC LIMIT ?",
            (limit,)).fetchall()]

    @_locked
    def list_alerts(self, *, page: int = 1,
                    page_size: int = 50) -> Dict[str, Any]:
        page = max(1, int(page))
        page_size = min(200, max(1, int(page_size)))
        total = self._conn.execute(
            "SELECT COUNT(*) FROM alerts").fetchone()[0]
        rows = self._conn.execute(
            "SELECT id, created_at, kind, severity, summary, "
            "ref_kind, ref_id FROM alerts ORDER BY id DESC "
            "LIMIT ? OFFSET ?",
            (page_size, (page - 1) * page_size)).fetchall()
        return {"rows": [dict(r) for r in rows], "page": page,
                "page_size": page_size, "total": total}

    # -- studio schedules ------------------------------------------------

    @_locked
    def create_studio_schedule(
            self, record: Mapping[str, Any]) -> str:
        schedule_id = str(record.get("id") or uuid.uuid4())
        row = {
            "id": schedule_id,
            "workflow_id": record["workflow_id"],
            "version": record["version"],
            "variables_json": record.get("variables_json", "{}"),
            "driver": record.get("driver", "chimera"),
            "status": record.get("status", "active"),
            "max_runs": record["max_runs"],
            "runs_fired": record.get("runs_fired", 0),
            "interval_s": record.get("interval_s"),
            "next_run_at": record["next_run_at"],
            "expires_at": record["expires_at"],
            "last_error": record.get("last_error"),
            "created_at": record.get("created_at") or utcnow(),
            "updated_at": record.get("updated_at") or utcnow(),
        }
        cols = ", ".join(row)
        self._conn.execute(
            f"INSERT INTO studio_schedules ({cols}) "
            f"VALUES ({', '.join('?' for _ in row)})",
            list(row.values()),
        )
        self._conn.commit()
        return schedule_id

    @_locked
    def get_studio_schedule(
            self, schedule_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM studio_schedules WHERE id=?",
            (schedule_id,)).fetchone()
        return dict(row) if row is not None else None

    @_locked
    def list_studio_schedules(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._conn.execute(
            "SELECT * FROM studio_schedules "
            "ORDER BY updated_at DESC").fetchall()]

    @_locked
    def update_studio_schedule(self, schedule_id: str,
                               fields: Mapping[str, Any]) -> None:
        allowed = {"status", "runs_fired", "interval_s",
                   "next_run_at", "expires_at", "last_error"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        updates["updated_at"] = utcnow()
        self._conn.execute(
            f"UPDATE studio_schedules SET "
            f"{', '.join(f'{k}=?' for k in updates)} WHERE id=?",
            [*updates.values(), schedule_id])
        self._conn.commit()

    # -- campaigns -----------------------------------------------------

    @_locked
    def create_campaign(self, record: Mapping[str, Any]) -> str:
        campaign_id = str(record.get("id") or uuid.uuid4())
        row = {
            "id": campaign_id,
            "name": record["name"],
            "workflow_id": record["workflow_id"],
            "config_json": record["config_json"],
            "versions_json": record.get("versions_json"),
            "status": record.get("status", "draft"),
            "created_at": record.get("created_at") or utcnow(),
            "started_at": record.get("started_at"),
            "completed_at": record.get("completed_at"),
            "total_trials": record["total_trials"],
            "finished_trials": record.get("finished_trials", 0),
            "consecutive_errors": record.get("consecutive_errors", 0),
            "current_exec_id": record.get("current_exec_id"),
            "stop_reason": record.get("stop_reason"),
            "error": record.get("error"),
        }
        cols = ", ".join(row)
        self._conn.execute(
            f"INSERT INTO campaigns ({cols}) "
            f"VALUES ({', '.join('?' for _ in row)})",
            list(row.values()),
        )
        self._conn.commit()
        return campaign_id

    @_locked
    def get_campaign(self, campaign_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if row is None:
            return None
        record = dict(row)
        for key in ("config_json", "versions_json"):
            if record.get(key):
                try:
                    record[key[0:-5]] = json.loads(record[key])
                except ValueError:
                    record[key[0:-5]] = None
            else:
                record[key[0:-5]] = None
        return record

    @_locked
    def list_campaigns(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._conn.execute(
            "SELECT * FROM campaigns ORDER BY created_at DESC").fetchall()]

    @_locked
    def update_campaign(self, campaign_id: str,
                        fields: Mapping[str, Any]) -> None:
        allowed = {
            "status", "started_at", "completed_at", "finished_trials",
            "consecutive_errors", "current_exec_id", "stop_reason",
            "error", "config_json", "versions_json",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        self._conn.execute(
            f"UPDATE campaigns SET {', '.join(f'{k}=?' for k in updates)} "
            f"WHERE id=?",
            [*updates.values(), campaign_id],
        )
        self._conn.commit()

    @_locked
    def campaign_trial_counts(self, campaign_id: str) -> Dict[str, int]:
        rows = self._conn.execute(
            "SELECT status, COUNT(*) AS n FROM executions "
            "WHERE campaign_id=? GROUP BY status",
            (campaign_id,)).fetchall()
        return {r["status"]: r["n"] for r in rows}

    # -- sequences -----------------------------------------------------

    @_locked
    def create_sequence(self, record: Mapping[str, Any]) -> str:
        sequence_id = str(record.get("id") or uuid.uuid4())
        row = {
            "id": sequence_id,
            "name": record["name"],
            "spec_json": record["spec_json"],
            "versions_json": record.get("versions_json"),
            "status": record.get("status", "draft"),
            "created_at": record.get("created_at") or utcnow(),
            "started_at": record.get("started_at"),
            "completed_at": record.get("completed_at"),
            "total_steps": record["total_steps"],
            "finished_steps": record.get("finished_steps", 0),
            "current_exec_id": record.get("current_exec_id"),
            "stop_reason": record.get("stop_reason"),
            "error": record.get("error"),
        }
        cols = ", ".join(row)
        self._conn.execute(
            f"INSERT INTO sequences ({cols}) "
            f"VALUES ({', '.join('?' for _ in row)})",
            list(row.values()),
        )
        self._conn.commit()
        return sequence_id

    @_locked
    def get_sequence(self, sequence_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM sequences WHERE id=?", (sequence_id,)).fetchone()
        if row is None:
            return None
        record = dict(row)
        for key in ("spec_json", "versions_json"):
            if record.get(key):
                try:
                    record[key[0:-5]] = json.loads(record[key])
                except ValueError:
                    record[key[0:-5]] = None
            else:
                record[key[0:-5]] = None
        return record

    @_locked
    def list_sequences(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._conn.execute(
            "SELECT * FROM sequences ORDER BY created_at DESC").fetchall()]

    @_locked
    def update_sequence(self, sequence_id: str,
                        fields: Mapping[str, Any]) -> None:
        allowed = {
            "status", "started_at", "completed_at", "finished_steps",
            "current_exec_id", "stop_reason", "error",
            "spec_json", "versions_json",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        self._conn.execute(
            f"UPDATE sequences SET {', '.join(f'{k}=?' for k in updates)} "
            f"WHERE id=?",
            [*updates.values(), sequence_id],
        )
        self._conn.commit()

    @_locked
    def sequence_step_counts(self, sequence_id: str) -> Dict[str, int]:
        rows = self._conn.execute(
            "SELECT status, COUNT(*) AS n FROM executions "
            "WHERE sequence_id=? GROUP BY status",
            (sequence_id,)).fetchall()
        return {r["status"]: r["n"] for r in rows}

    # -- reads ---------------------------------------------------------

    @_locked
    def get_execution(self, exec_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM executions WHERE id=?", (exec_id,)).fetchone()
        if row is None:
            return None
        record = dict(row)
        record["actions"] = [
            dict(r) for r in self._conn.execute(
                "SELECT seq, ts, action_type, target_summary, outcome, "
                "elapsed_ms, error_type FROM actions WHERE exec_id=? "
                "ORDER BY seq", (exec_id,))]
        record["checks"] = [
            dict(r) for r in self._conn.execute(
                "SELECT check_id, satisfied, detail FROM verification "
                "WHERE exec_id=? ORDER BY check_id", (exec_id,))]
        if record.get("progress_json"):
            try:
                record["progress"] = json.loads(record["progress_json"])
            except ValueError:
                record["progress"] = None
        else:
            record["progress"] = None
        return record

    @_locked
    def list_executions(
        self,
        *,
        filters: Optional[Mapping[str, Any]] = None,
        sort: str = "-created_at",
        page: int = 1,
        page_size: int = 50,
    ) -> Dict[str, Any]:
        """Paginated, filterable execution index (never full-table)."""
        where, params = self._where(filters or {})
        total = self._conn.execute(
            f"SELECT COUNT(*) FROM executions {where}", params).fetchone()[0]
        if not isinstance(sort, str) or not sort:
            raise ValueError(f"cannot sort by {sort!r}")
        column = sort.lstrip("+-")
        if column not in LIST_COLUMNS:
            raise ValueError(f"cannot sort by {column!r}")
        direction = "DESC" if sort.startswith("-") else "ASC"
        page = max(1, int(page))
        page_size = min(500, max(1, int(page_size)))
        offset = (page - 1) * page_size
        rows = self._conn.execute(
            f"SELECT id, created_at, completed_at, source, source_ref, "
            f"origin, session, workflow_id, driver, scenario_id, "
            f"trial_kind, campaign_id, trial_seq, "
            f"sequence_id, step_seq, "
            f"input_id, project_name, status, verdict, duration_ms, "
            f"error_type, failure_category, retries, actions_count "
            f"FROM executions {where} "
            f"ORDER BY {column} {direction} LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": (total + page_size - 1) // page_size,
            "rows": [dict(r) for r in rows],
        }

    @_locked
    def distinct(self, column: str,
               filters: Optional[Mapping[str, Any]] = None) -> List[Any]:
        if column not in FILTER_COLUMNS:
            raise ValueError(f"cannot facet by {column!r}")
        where, params = self._where(filters or {})
        return [r[0] for r in self._conn.execute(
            f"SELECT DISTINCT {column} FROM executions {where} "
            f"ORDER BY {column}", params).fetchall()]

    @_locked
    def exists(self, exec_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM executions WHERE id=?", (exec_id,)).fetchone()
        return row is not None

    @_locked
    def count(self, filters: Optional[Mapping[str, Any]] = None) -> int:
        where, params = self._where(filters or {})
        return self._conn.execute(
            f"SELECT COUNT(*) FROM executions {where}", params).fetchone()[0]

    def _where(self, filters: Mapping[str, Any]
               ) -> Tuple[str, List[Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        for key, value in filters.items():
            if key in ("created_from", "created_to", "q"):
                continue
            if key not in FILTER_COLUMNS:
                raise ValueError(f"cannot filter by {key!r}")
            if value is None:
                continue
            values = list(value) if isinstance(value, (list, tuple)) else [value]
            values = [v for v in values if v is not None]
            if not values:
                continue
            for item in values:
                if not isinstance(item, (str, int, float, bool)):
                    raise ValueError(
                        f"cannot filter by {key!r}: unsupported "
                        f"value {item!r}")
            clauses.append(
                f"{key} IN ({', '.join('?' for _ in values)})")
            params.extend(values)
        if "created_from" in filters and filters["created_from"]:
            clauses.append("created_at >= ?")
            params.append(filters["created_from"])
        if "created_to" in filters and filters["created_to"]:
            clauses.append("created_at <= ?")
            params.append(filters["created_to"])
        if "q" in filters and filters["q"]:
            clauses.append(
                "(project_name LIKE ? OR error LIKE ? OR id LIKE ?)")
            like = f"%{filters['q']}%"
            params.extend([like, like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where, params

    @_locked
    def query(self, sql: str, params: Sequence[Any] = ()) -> List[Dict]:
        """Read-only helper for the analytics layer."""
        return [dict(r) for r in
                self._conn.execute(sql, list(params)).fetchall()]
