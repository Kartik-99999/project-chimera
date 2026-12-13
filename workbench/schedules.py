"""Bounded preauthorized studio schedules (G17).

A schedule pins a workflow version + variables and fires runs
until max_runs, expiry, error, or an explicit stop — demo
environment only (no outside effects), no approval-gated
workflows (single-use tokens cannot preauthorize), explicit
operator confirmation at creation. Secrets never persist: a
schedule whose variables carry secret values is refused at
creation (secret workflows run manually, per-run), and reads
redact secret-declared values leftover in pre-fix rows. One
polling thread per runner; state lives in the database so
restarts neither lose nor duplicate schedules (firing is
idempotent per tick).
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional

MIN_INTERVAL_S = 5.0
MAX_RUNS = 100
MAX_LIFETIME_DAYS = 7


class ScheduleError(ValueError):
    pass


def _secret_names(definition: Mapping[str, Any]) -> List[str]:
    from workbench import studio as studio_module

    return [name for name, var in
            studio_module.variable_map(definition).items()
            if var.get("secret")]


def redact_schedule_for_read(store: Any,
                             record: Mapping[str, Any]) -> Dict[str, Any]:
    """Copy a schedule row with secret values redacted for reads.

    Creation refuses secret-carrying variables, so current rows
    hold none — this covers pre-fix rows still in the database:
    secret-declared variables read back as REDACTED, never
    verbatim. Corrupt or unresolvable rows redact everything
    rather than leak.
    """
    from workbench import studio as studio_module

    shown = dict(record)
    raw = record.get("variables_json") or "{}"
    try:
        variables = json.loads(raw)
    except ValueError:
        variables = None
    definition = None
    try:
        pinned = store.get_studio_workflow(
            record.get("workflow_id"), record.get("version"))
        if isinstance(pinned, Mapping):
            maybe = pinned.get("definition")
            if isinstance(maybe, dict):
                definition = maybe
    except Exception:  # noqa: BLE001 — redact, never leak
        definition = None
    if not isinstance(variables, dict) or definition is None:
        shown["variables_json"] = json.dumps(
            {k: studio_module.REDACTED for k in variables}
            if isinstance(variables, dict) else {})
        return shown
    secret = set(_secret_names(definition))
    shown["variables_json"] = json.dumps({
        k: (studio_module.REDACTED if k in secret else v)
        for k, v in variables.items()})
    return shown


def _parse_ts(value: Any) -> Optional[float]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(
            value.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(
        timespec="seconds")


class ScheduleRunner:
    def __init__(self, store: Any, executor: Any, *,
                 tick_s: float = 1.0,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time) -> None:
        self._store = store
        self._executor = executor
        self._tick_s = max(0.1, float(tick_s))
        self._sleep = sleep
        self._clock = clock
        self._wall = wall
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    # -- creation ----------------------------------------------------

    def create(self, raw: Mapping[str, Any]) -> str:
        """Create a schedule (explicit confirmation required)."""
        from workbench import studio as studio_module

        if not isinstance(raw, Mapping):
            raise ScheduleError("schedule must be an object")
        if raw.get("confirm") is not True:
            raise ScheduleError(
                "schedules need explicit confirmation "
                "(confirm=true)")
        workflow_id = raw.get("workflow_id")
        record = self._store.get_studio_workflow(workflow_id) \
            if isinstance(workflow_id, str) else None
        if record is None:
            raise ScheduleError(
                f"unknown studio workflow {workflow_id!r}")
        if record.get("environment") != "demo":
            raise ScheduleError(
                "schedules run demo workflows only "
                "(no outside effects)")
        version = raw.get("version", record.get("current_version"))
        if type(version) is not int:
            raise ScheduleError("version must be a whole number")
        pinned = self._store.get_studio_workflow(
            workflow_id, version)
        if pinned is None or pinned.get("definition") is None:
            raise ScheduleError(
                f"version {version} has no saved definition")
        definition = pinned["definition"]
        problems = studio_module.validate_definition(
            {**definition, "environment": "demo"})
        if problems:
            raise ScheduleError(
                f"definition invalid: {problems[0]['message']}")
        from workbench import flow as flow_module

        gates = flow_module.collect_approvals(
            definition.get("steps", []))
        if gates:
            raise ScheduleError(
                "approval-gated workflows cannot be scheduled "
                "(single-use tokens cannot preauthorize)")
        variables = raw.get("variables", {})
        if not isinstance(variables, dict):
            raise ScheduleError("variables must be an object")
        try:
            resolved = studio_module.resolve_variables(
                definition, variables)
        except studio_module.StudioError as exc:
            raise ScheduleError(str(exc)) from None
        secreted = sorted(
            name for name in _secret_names(definition)
            if resolved.get(name))
        if secreted:
            # Schedules persist variables to the database; secret
            # values must never reach the disk. Secret workflows
            # run manually with per-run credentials instead.
            raise ScheduleError(
                "schedules must not carry secret variables "
                f"({', '.join(secreted)}); run secret workflows "
                "manually with per-run credentials")
        driver = raw.get("driver", "chimera")
        if driver not in ("chimera", "baseline-a"):
            raise ScheduleError(f"bad driver {driver!r}")
        max_runs = raw.get("max_runs", 1)
        if type(max_runs) is not int \
                or not 1 <= max_runs <= MAX_RUNS:
            raise ScheduleError(
                f"max_runs must be 1..{MAX_RUNS}")
        interval_s = raw.get("interval_s")
        if interval_s is not None:
            try:
                interval_s = float(interval_s)
            except (TypeError, ValueError):
                raise ScheduleError(
                    "interval_s must be a number") from None
            if interval_s < MIN_INTERVAL_S:
                raise ScheduleError(
                    f"interval_s must be >= {MIN_INTERVAL_S}")
        now = self._wall()
        first_in = raw.get("first_run_in_s", 0)
        try:
            first_in = float(first_in)
        except (TypeError, ValueError):
            raise ScheduleError(
                "first_run_in_s must be a number") from None
        if first_in < 0:
            raise ScheduleError("first_run_in_s must be >= 0")
        expires_in = raw.get("expires_in_s")
        if expires_in is None:
            raise ScheduleError(
                "expires_in_s is required (bounded lifetime)")
        try:
            expires_in = float(expires_in)
        except (TypeError, ValueError):
            raise ScheduleError(
                "expires_in_s must be a number") from None
        if not 0 < expires_in <= MAX_LIFETIME_DAYS * 86400:
            raise ScheduleError(
                f"expires_in_s must be within 1.."
                f"{MAX_LIFETIME_DAYS * 86400}s")
        return self._store.create_studio_schedule({
            "workflow_id": workflow_id, "version": version,
            "variables_json": json.dumps(variables),
            "driver": driver, "status": "active",
            "max_runs": max_runs,
            "interval_s": interval_s,
            "next_run_at": _iso(now + first_in),
            "expires_at": _iso(now + expires_in),
        })

    def stop(self, schedule_id: str) -> Dict[str, Any]:
        record = self._store.get_studio_schedule(schedule_id)
        if record is None:
            raise ScheduleError(
                f"unknown schedule {schedule_id!r}")
        if record["status"] == "active":
            self._store.update_studio_schedule(
                schedule_id, {"status": "stopped"})
            record["status"] = "stopped"
        return record

    # -- firing ------------------------------------------------------

    def tick(self) -> List[str]:
        """Fire due schedules once. Returns fired schedule ids."""
        from workbench.executor import ExecutorBusyError

        fired = []
        now = self._wall()
        for record in self._store.list_studio_schedules():
            if record["status"] != "active":
                continue
            expires = _parse_ts(record.get("expires_at")) or 0
            if now >= expires:
                self._store.update_studio_schedule(
                    record["id"], {"status": "expired"})
                continue
            if record.get("runs_fired", 0) >= record["max_runs"]:
                self._store.update_studio_schedule(
                    record["id"], {"status": "done"})
                continue
            due = _parse_ts(record.get("next_run_at")) or 0
            if now < due:
                continue
            try:
                variables = json.loads(
                    record.get("variables_json") or "{}")
            except ValueError:
                self._store.update_studio_schedule(
                    record["id"],
                    {"status": "error",
                     "last_error": "stored variables corrupt"})
                continue
            try:
                self._executor.submit(
                    f"studio:{record['workflow_id']}",
                    record.get("driver") or "chimera",
                    {"variables": variables,
                     "version": record["version"]})
            except ExecutorBusyError:
                continue  # full now; retry next tick
            except Exception as exc:  # noqa: BLE001 — recorded
                self._store.update_studio_schedule(
                    record["id"],
                    {"status": "error",
                     "last_error": f"{type(exc).__name__}: {exc}"})
                continue
            runs = record.get("runs_fired", 0) + 1
            interval = record.get("interval_s")
            patch: Dict[str, Any] = {"runs_fired": runs}
            if runs >= record["max_runs"] or interval is None:
                patch["status"] = "done"
            else:
                patch["next_run_at"] = _iso(now + float(interval))
            self._store.update_studio_schedule(record["id"], patch)
            fired.append(record["id"])
        return fired

    # -- background --------------------------------------------------

    def ensure_running(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop, name="studio-scheduler",
                daemon=True)
            self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=10)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001 — scheduler persists
                pass
            self._sleep(self._tick_s)
