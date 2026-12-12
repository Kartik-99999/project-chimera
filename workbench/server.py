"""Workbench server: one process serving the app, the API, and history.

``.venv/bin/python -m workbench.server`` serves the repository root
(so the Research Console, demo app, and frozen evidence keep their
URLs), the Workbench UI at ``/workbench/``, and a JSON API under
``/api/workbench/``. Standard library only: ``http.server`` +
``sqlite3``. On first start with an empty database, frozen benchmark
runs are imported as labelled history.
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

from workbench import analytics
from workbench import seal as seal_module
from guard import authz as authz_module
from workbench.executor import Executor, ExecutorBusyError
from workbench.import_history import default_run_files, import_paths
from workbench.store import Store
from workbench.workflows import (
    WorkflowValidationError,
    list_workflows,
)

ROOT = Path(__file__).resolve().parent.parent
API_PREFIX = "/api/workbench"

#: Static files: only these public prefixes (and _STATIC_EXACT) are
#: served. Everything else — .git, data/, workbench sources, the
#: orphaned chimera-website/ clone — is a 404.
_STATIC_PREFIXES = (
    "/site/", "/research/", "/workbench/web/", "/demo_app/",
    "/artifacts/", "/docs/", "/experiments/",
    "/benchmarks/manifests/", "/data/screenshots/",
    "/product/", "/demo/", "/evidence/", "/results/", "/workflows/",
)
_STATIC_EXACT = (
    "/", "/index.html", "/favicon.ico",
    "/product", "/demo", "/evidence", "/results", "/workflows",
    "/site", "/research", "/workbench/web", "/demo_app",
    "/artifacts", "/docs", "/experiments",
)

ANALYTICS: Dict[str, Callable] = {
    "overview": analytics.overview,
    "matrix": analytics.outcome_matrix,
    "latency": analytics.latency,
    "failures": analytics.failures,
    "trends": analytics.trends,
    "stages": analytics.stages,
    "drivers": analytics.drivers,
    "workflows": analytics.workflows,
    "verification": analytics.verification_coverage,
    "sauce": analytics.sauce,
    "sauce-stress": analytics.sauce_stress,
    "paired": analytics.paired_outcomes,
    "stage-durations": analytics.stage_durations,
    "campaign-trends": analytics.campaign_trends,
}

_FACET_COLUMNS = ("source", "origin", "driver", "scenario_id", "verdict",
                  "status", "workflow_id", "trial_kind", "input_id",
                  "campaign_id")


class WorkbenchState:
    def __init__(self, root: Path, store: Optional[Store] = None,
                 executor: Optional[Executor] = None,
                 campaigns: Optional[Any] = None,
                 sequences: Optional[Any] = None,
                 schedules: Optional[Any] = None):
        from workbench.campaigns import CampaignRunner
        from workbench.schedules import ScheduleRunner
        from workbench.sequences import SequenceRunner

        self.root = root
        self.store = store or Store(root / "data" / "workbench.db")
        self.executor = executor or Executor(
            self.store, root / "data" / "workbench")
        self.campaigns = campaigns or CampaignRunner(
            self.store, self.executor)
        self.campaigns.recover()
        self.sequences = sequences or SequenceRunner(
            self.store, self.executor)
        self.sequences.recover()
        self.schedules = schedules or ScheduleRunner(
            self.store, self.executor)
        self.alert_lock = threading.Lock()
        self._alert_seen: Dict[str, float] = {}
        self._ledger: Any = None
        self._ledger_lock = threading.Lock()

    @property
    def ledger(self) -> Any:
        """Claim ledger, seeded from the committed seed on first use."""
        from lab.ledger import Ledger

        with self._ledger_lock:
            if self._ledger is None:
                path = Path(self.root) / "lab" / "claims.json"
                ledger = Ledger(path)
                if not path.exists():

                    import lab as _lab

                    seed_path = Path(_lab.__file__).resolve(
                    ).parent / "seed_claims.json"
                    ledger.seed(json.loads(seed_path.read_text(
                        encoding="utf-8")))
                self._ledger = ledger
            return self._ledger

    def ensure_history(self) -> Dict[str, int]:
        if self.store.count() > 0:
            return {"imported": 0, "skipped": 0, "files": 0}
        return import_paths(self.store, default_run_files(self.root))


def _filters(query: Mapping[str, list]) -> Dict[str, Any]:
    filters: Dict[str, Any] = {}
    for key in _FACET_COLUMNS:
        values = [v for v in query.get(key, []) if v != ""]
        if values:
            filters[key] = values[0] if len(values) == 1 else values
    for key in ("created_from", "created_to", "q"):
        if query.get(key, [""])[0]:
            filters[key] = query[key][0]
    return filters


#: Single-artifact read cap (per-run quota is 25 MB; anything
#: bigger fails loudly instead of loading whole).
_ARTIFACT_READ_CAP = 32 * 1024 * 1024

#: CSV export row cap (streamed; the export refuses past this).
_EXPORT_ROW_CAP = 50_000


def _csv_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula injection in CSV exports.

    A cell whose first character is ``=``, ``+``, ``-`` or ``@``
    (after stripping leading spaces/tabs, which Excel ignores)
    would execute as a formula when the export is opened. Prefix
    such cells with a single quote so they render as text. Non
    strings pass through unchanged.
    """
    if not isinstance(value, str) or not value:
        return value
    stripped = value.lstrip(" \t")
    if stripped[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


class Handler(http.server.SimpleHTTPRequestHandler):
    state: WorkbenchState  # set by serve()

    # One request per connection: a parked keep-alive connection
    # otherwise holds a handler thread forever, and
    # ThreadingHTTPServer spawns a thread per connection. Single-shot
    # responses make this cheap.
    protocol_version = "HTTP/1.0"

    #: Per-request socket bound (seconds). Every API/static response
    #: is single-shot — except the streamed CSV export, which pages
    #: from the store and carries an X-Chimera-Row-Count header so a
    #: truncated body is detectable. Anything slower than the bound
    #: is a stuck or hostile client; without this a lying
    #: Content-Length parks a handler thread for the whole wait.
    REQUEST_TIMEOUT = 30.0

    #: How long a request waits for a handler slot before the
    #: server answers 503 (seconds). Smooths bursts; a sustained
    #: flood gets explicit rejections instead of a thread pile-up.
    SLOT_WAIT_S = 5.0

    def handle_one_request(self) -> None:  # noqa: N802 — stdlib naming
        slots = getattr(self.server, "handler_slots", None)
        acquired = slots is None or slots.acquire(
            blocking=True, timeout=self.SLOT_WAIT_S)
        if not acquired:
            self._send_busy()
            return
        try:
            try:
                self.connection.settimeout(self.REQUEST_TIMEOUT)
            except OSError:  # noqa: BLE001 — race with a closing peer
                pass
            super().handle_one_request()
        finally:
            if slots is not None:
                slots.release()

    def _send_busy(self) -> None:
        # No request has been parsed yet, so give send_error the
        # attributes it assumes (log_request reads requestline,
        # our end_headers override reads path).
        self.command = getattr(self, "command", None) or "?"
        self.requestline = getattr(self, "requestline", None) or "?"
        self.request_version = "HTTP/1.0"
        self.path = getattr(self, "path", None) or "/"
        try:
            self.send_error(503, "server busy: too many requests")
        except OSError:  # noqa: BLE001 — peer already gone
            pass
        self.close_connection = True

    def log_message(self, *args: Any) -> None:  # quieter than default
        pass

    def end_headers(self) -> None:  # noqa: N802 — stdlib naming
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        if not urllib.parse.urlparse(self.path).path.startswith(
                "/demo_app/"):
            # The toy demo app is the only page with inline scripts;
            # everything else runs external scripts + inline styles.
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; object-src 'none'; "
                "base-uri 'self'; frame-ancestors 'none'")
        super().end_headers()

    # -- routing --------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802 — stdlib naming
        if not self._boundary_ok():
            return
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/workbench", "/workbench/"):
            return self._redirect("/workbench/web/")
        if parsed.path.startswith(API_PREFIX + "/"):
            return self._api_get(parsed)
        if not self._static_allowed(parsed.path):
            return self._send(404, {"error": "unknown endpoint"})
        super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802
        if not self._boundary_ok():
            return
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/workbench", "/workbench/"):
            return self._redirect("/workbench/web/")
        if parsed.path.startswith(API_PREFIX + "/") \
                or not self._static_allowed(parsed.path):
            self.send_response(404)
            self.end_headers()
            return
        super().do_HEAD()

    def list_directory(self, path: str) -> None:  # noqa: N802,ARG002
        """Directory listings are disabled; index.html still resolves."""
        self._send(404, {"error": "unknown endpoint"})
        return None

    @staticmethod
    def _resolved_denied(candidate: Path, static_root: Path) -> bool:
        """Deny dotfiles, databases, and hardlinks by RESOLVED path.

        Every component of the resolved path (relative to the static
        root) is checked, so a symlink cannot launder a denied name
        at any depth (``docs/x`` → ``docs/y.db``, or ``docs/link``
        → ``docs/.secret/``). Multi-link regular files are refused
        outright: a hardlink launders content with no name trace at
        all, and no legitimate served asset is hardlinked.
        """
        try:
            rel = candidate.relative_to(static_root)
        except ValueError:
            return True
        for part in rel.parts:
            lowered = part.lower()
            if part.startswith("."):
                return True
            if lowered.endswith((".db", ".db-wal", ".db-shm",
                                 ".db-journal")):
                return True
        try:
            if candidate.is_file() and candidate.stat().st_nlink > 1:
                return True
        except OSError:
            return True
        return False

    def _static_allowed(self, path: str) -> bool:
        """Authorize a static request against canonical filesystem paths.

        The raw URL path is percent-decoded FIRST (exactly once, matching
        ``SimpleHTTPRequestHandler.translate_path``), then checked against
        the allowlist and resolved — symlinks included — against the
        static directory. Authorizing the raw path while serving the
        decoded path allowed ``/docs/%2e%2e/...`` to escape the allowlist.

        Residual: the check and the handler's ``open()`` are not atomic
        (a symlink swapped between them needs local write access plus
        exact timing); containment + resolved-name denial bound what any
        single resolution can serve.
        """
        try:
            decoded = urllib.parse.unquote(path)
        except Exception:  # noqa: BLE001 — fail closed on bad escapes
            return False
        if "\x00" in decoded:
            return False
        if decoded in _STATIC_EXACT:
            kind: Optional[str] = "exact"
        elif decoded.startswith(_STATIC_PREFIXES):
            kind = "prefix"
        else:
            return False
        segments = decoded.split("/")
        for segment in segments:
            if segment.startswith("."):
                return False
        if ".." in segments:
            return False
        lowered = decoded.lower()
        if lowered.endswith((".db", ".db-wal", ".db-shm", ".db-journal")):
            return False
        # Filesystem containment: the resolved target must stay inside
        # the static root and, for prefix entries, inside the specific
        # allowed directory. The resolved path is re-checked too, so a
        # planted symlink cannot launder a dotfile or database name.
        try:
            static_root = Path(self.directory).resolve()
            candidate = (static_root / decoded.lstrip("/")).resolve()
            candidate.relative_to(static_root)
        except (OSError, ValueError):
            return False
        if self._resolved_denied(candidate, static_root):
            return False
        if kind == "exact":
            # Exact entries name one file: any symlink in the chain
            # re-targets the entry, so refuse unless resolution is a
            # no-op. (Prefix entries instead re-verify containment in
            # the specific allowed directory below.)
            lexical = static_root / decoded.lstrip("/")
            return candidate == lexical
        for prefix in _STATIC_PREFIXES:
            if decoded.startswith(prefix):
                allowed = (static_root / prefix.strip("/")).resolve()
                if candidate == allowed:
                    return True
                try:
                    candidate.relative_to(allowed)
                except ValueError:
                    continue
                return True
        return False

    def do_POST(self) -> None:  # noqa: N802
        if not self._boundary_ok():
            return
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith(API_PREFIX + "/"):
            return self._api_post(parsed)
        self._send(404, {"error": "unknown endpoint"})

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._boundary_ok():
            return
        parsed = urllib.parse.urlparse(self.path)
        if not parsed.path.startswith(API_PREFIX + "/"):
            return self._send(404, {"error": "unknown endpoint"})
        parts = parsed.path[len(API_PREFIX) + 1:].split("/")
        if len(parts) == 2 and parts[0] == "executions" and parts[1]:
            record = self.state.store.get_execution(parts[1])
            if record is None:
                return self._send(404, {"error": "unknown execution"})
            if record["source"] != "workbench":
                return self._send(403, {"error":
                    "benchmark history rows cannot be deleted"})
            if record["status"] in ("queued", "running", "paused"):
                return self._send(409, {"error":
                    "cannot delete a running execution"})
            from workbench.retention import delete_run_artifacts

            # Files first (contained, best-effort), then rows:
            # deleting rows first would orphan artifacts the row
            # no longer points at.
            files = delete_run_artifacts(
                self.state.store,
                self.state.executor.artifacts_root, parts[1])
            self.state.store.delete_execution(parts[1])
            return self._send(200, {"deleted": parts[1],
                                   "files_deleted": files})
        self._send(404, {"error": "unknown endpoint"})

    def _alert(self, kind: str, severity: str, summary: str, *,
               ref_kind: Optional[str] = None,
               ref_id: Optional[str] = None) -> None:
        """Record an alert (throttled: same kind+prefix 1x/30s).

        Throttling keeps a flooding client from churning the alert
        table (and pruning away older alerts) — repeated identical
        signals collapse to one row per window.
        """
        import time as _time

        now = _time.monotonic()
        bucket = (kind, str(summary)[:60])
        with self.state.alert_lock:
            # None (never seen) always records: a 0.0 default would
            # wrongly throttle when monotonic starts near zero.
            last = self.state._alert_seen.get(bucket)
            if last is not None and now - last < 30.0:
                return
            self.state._alert_seen[bucket] = now
        try:
            self.state.store.record_alert(
                kind, severity, str(summary), ref_kind=ref_kind,
                ref_id=ref_id)
        except Exception:  # noqa: BLE001 — alerting never blocks
            pass

    def _deny(self, exc: BaseException, *,
              ref_kind: Optional[str] = None,
              ref_id: Optional[str] = None) -> None:
        where = urllib.parse.urlparse(
            self.path or "/").path or "/"
        self._alert("denial", "warn",
                    f"denied: {exc} [{where}]",
                    ref_kind=ref_kind, ref_id=ref_id)
        return self._send(403, {"error": str(exc)})

    def _stream_events(self, query: Any) -> None:
        """Bounded server-sent event stream (never infinite).

        Replays matching events, then polls briefly for new ones;
        closes after ``limit`` events or ``timeout_s`` seconds,
        whichever comes first. ``exec_id`` scopes to one run;
        without it the stream covers all runs (newest last).
        """
        try:
            limit = min(200, max(
                1, int(query.get("limit", ["50"])[0])))
            timeout_s = min(60.0, max(
                1.0, float(query.get("timeout_s", ["10"])[0])))
            since = int(query.get("since", ["0"])[0])
        except (TypeError, ValueError):
            return self._send(400, {"error": "bad stream params"})
        exec_ids = query.get("exec_id", [])
        exec_id = exec_ids[0] if exec_ids else None
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        import time as _time

        deadline = _time.monotonic() + timeout_s
        sent = 0
        try:
            while sent < limit and _time.monotonic() < deadline:
                if exec_id is not None:
                    page = self.state.store.list_events(
                        exec_id, page=1, page_size=200)
                    rows = [r for r in page.get("rows", [])
                            if r.get("id", 0) > since]
                else:
                    rows = [r for r in
                            self.state.store.list_recent_events(200)
                            if r.get("id", 0) > since]
                rows.sort(key=lambda r: r.get("id", 0))
                for row in rows:
                    if sent >= limit:
                        break
                    since = max(since, row.get("id", since))
                    payload = json.dumps({
                        "id": row.get("id"),
                        "exec_id": row.get("exec_id"),
                        "seq": row.get("seq"),
                        "kind": row.get("kind"),
                        "source": row.get("source"),
                        "summary": row.get("summary")})
                    self.wfile.write(
                        f"data: {payload}\n\n".encode("utf-8"))
                    sent += 1
                self.wfile.flush()
                if sent >= limit:
                    break
                _time.sleep(0.5)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    # -- API ------------------------------------------------------------

    def _api_get(self, parsed: Any) -> None:
        parts = [p for p in parsed.path[len(API_PREFIX) + 1:].split("/")
                 if p]
        query = urllib.parse.parse_qs(parsed.query)
        store = self.state.store
        if parts == ["health"]:
            return self._send(200, {"ok": True,
                                    "executions": store.count()})
        if parts == ["workers"]:
            return self._send(200, self.state.executor.workers())
        if parts == ["alerts"]:
            try:
                page = int(query.get("page", ["1"])[0])
                page_size = int(query.get("page_size", ["50"])[0])
            except (TypeError, ValueError):
                return self._send(400, {"error": "bad pagination"})
            return self._send(
                200, store.list_alerts(page=page,
                                       page_size=page_size))
        if parts == ["events", "stream"]:
            return self._stream_events(query)
        if parts == ["openapi.json"]:
            from workbench import openapi as openapi_module

            return self._send(200, openapi_module.spec())
        if parts == ["approvals"]:
            return self._send(200, {"approvals":
                                    self.state.executor.authz.
                                    pending_requests()})
        if parts == ["workflows"]:
            return self._send(200, {"workflows": [
                w.to_dict() for w in list_workflows()]})
        if parts == ["facets"]:
            return self._send(200, {"facets": {
                column: store.distinct(column)
                for column in _FACET_COLUMNS}})
        if parts == ["executions"]:
            try:
                page = store.list_executions(
                    filters=_filters(query),
                    sort=query.get("sort", ["-created_at"])[0],
                    page=int(query.get("page", ["1"])[0]),
                    page_size=int(query.get("page_size", ["50"])[0]))
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(200, page)
        if len(parts) == 2 and parts[0] == "executions":
            record = store.get_execution(parts[1])
            if record is None:
                return self._send(404, {"error": "unknown execution"})
            record["stages_available"] = self._has_stages(record)
            record["steps_available"] = self._has_steps(record)
            record["receipt"] = self._read_receipt(record)
            from workbench import chronicle as chronicle_module
            record["failure"] = chronicle_module.locate_failure(
                record, record.get("checks", []),
                record.get("actions", []))
            record["seal"] = seal_module.verify_seal(
                record.get("seal_path"), self.state.root,
                expected={"trace": record.get("trace_path"),
                          "snapshot": record.get("snapshot_path"),
                          "actions": record.get("actions_path"),
                          "screenshot": record.get("screenshot_path")})
            return self._send(200, {"execution": record})
        if len(parts) == 3 and parts[0] == "executions" \
                and parts[2] == "recoveries":
            from recovery import classes as classes_module

            record = store.get_execution(parts[1])
            if record is None:
                return self._send(404, {"error": "unknown execution"})
            try:
                classification = classes_module.classify(record)
            except ValueError as exc:
                return self._send(409, {"error": str(exc)})
            return self._send(200, {
                "classification": classification,
                "retryable": classes_module.retryable(classification),
                "retries_used": store.count_recovery_retries(parts[1]),
                "retry_budget": 3,
                "attempts": store.list_recovery_attempts(parts[1])})
        if len(parts) == 3 and parts[0] == "executions" \
                and parts[2] == "artifact":
            kind = query.get("kind", [""])[0]
            if kind == "stepshot":
                return self._stepshot(parts[1],
                                      query.get("ref", [""])[0])
            return self._artifact(parts[1], kind)
        if len(parts) == 3 and parts[0] == "executions" \
                and parts[2] in ("events", "timeline", "graph",
                                 "compare", "export"):
            from workbench import chronicle as chronicle_module

            if store.get_execution(parts[1]) is None:
                return self._send(404, {"error": "unknown execution"})
            try:
                if parts[2] in ("events", "timeline"):
                    kinds = query.get("kinds", [""])[0]
                    sources = query.get("sources", [""])[0]
                    payload = chronicle_module.build_timeline(
                        store, parts[1],
                        kinds=[k for k in kinds.split(",") if k]
                        or None,
                        sources=[s for s in sources.split(",") if s]
                        or None,
                        page=int(query.get("page", ["1"])[0]),
                        page_size=int(
                            query.get("page_size", ["100"])[0]))
                    return self._send(200, payload)
                if parts[2] == "graph":
                    return self._send(200, chronicle_module.build_graph(
                        store, parts[1]))
                if parts[2] == "compare":
                    base = query.get("base", [""])[0]
                    if not base:
                        return self._send(
                            400, {"error": "compare needs ?base=<id>"})
                    return self._send(
                        200, chronicle_module.compare_runs(
                            store, parts[1], base))
                return self._send(200, chronicle_module.export_run(
                    store, parts[1]))
            except KeyError as exc:
                return self._send(404, {"error": str(exc)})
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
        if len(parts) == 2 and parts[0] == "analytics" \
                and parts[1] in ANALYTICS:
            try:
                return self._send(200, ANALYTICS[parts[1]](
                    store, _filters(query)))
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
        if parts == ["campaigns"]:
            return self._send(200, {"campaigns":
                                    store.list_campaigns()})
        if len(parts) == 2 and parts[0] == "campaigns":
            record = store.get_campaign(parts[1])
            if record is None:
                return self._send(404, {"error": "unknown campaign"})
            record["trial_counts"] = store.campaign_trial_counts(
                parts[1])
            return self._send(200, {"campaign": record})
        if parts == ["sequences"]:
            return self._send(200, {"sequences":
                                    store.list_sequences()})
        if parts == ["lab", "claims"]:
            from dataclasses import asdict as _asdict

            return self._send(200, {"claims": [
                _asdict(c) for c in self.state.ledger.list(
                    status=query.get("status", [None])[0],
                    claim_type=query.get("type", [None])[0])]})
        if len(parts) == 3 and parts[:2] == ["lab", "claims"]:
            import lab as _lab
            from dataclasses import asdict as _asdict

            from lab import explorer as explorer_module

            claim = self.state.ledger.get(parts[2])
            if claim is None:
                return self._send(404, {"error": "unknown claim"})
            root = Path(_lab.__file__).resolve().parent.parent
            chain = explorer_module.build_chain(claim, root)
            chain["claim"] = _asdict(claim)
            return self._send(200, chain)
        if len(parts) == 2 and parts[0] == "sequences":
            record = store.get_sequence(parts[1])
            if record is None:
                return self._send(404, {"error": "unknown sequence"})
            record["step_counts"] = store.sequence_step_counts(
                parts[1])
            return self._send(200, {"sequence": record})
        if parts == ["export.csv"]:
            return self._export_csv(_filters(query))
        if parts == ["studio", "workflows"]:
            return self._send(200, {"workflows":
                                    store.list_studio_workflows()})
        if parts == ["studio", "meta"]:
            from workbench import studio as studio_module

            return self._send(200, {
                "step_types": list(studio_module.STEP_TYPES),
                "environments": list(studio_module.ENVIRONMENTS),
                "defaults": {
                    "timeout_ms": studio_module.DEFAULT_TIMEOUT_MS,
                    "max_attempts":
                        studio_module.DEFAULT_CHIMERA_ATTEMPTS,
                },
                "bounds": {
                    "timeout_ms": [studio_module.MIN_TIMEOUT_MS,
                                   studio_module.MAX_TIMEOUT_MS],
                    "max_attempts": [studio_module.MIN_ATTEMPTS,
                                     studio_module.MAX_ATTEMPTS],
                    "max_steps": studio_module.MAX_STEPS,
                },
            })
        if parts == ["studio", "templates"]:
            from workbench import studio as studio_module

            return self._send(200, {"templates": [
                {k: t[k] for k in ("id", "title", "description",
                                   "environment")}
                for t in studio_module.list_templates()]})
        if len(parts) == 3 and parts[0] == "studio" \
                and parts[1] == "templates":
            from workbench import studio as studio_module

            try:
                return self._send(200, {"template":
                                        studio_module.get_template(
                                            parts[2])})
            except studio_module.StudioError as exc:
                return self._send(404, {"error": str(exc)})
        if len(parts) == 4 and parts[0] == "studio" \
                and parts[1] == "workflows" and parts[3] == "export":
            from workbench import studio as studio_module

            record = store.get_studio_workflow(parts[2])
            if record is None or record.get("definition") is None:
                return self._send(404, {"error":
                                        "unknown studio workflow"})
            try:
                return self._send(200, studio_module.export_definition(
                    record["name"], record["environment"],
                    record["definition"]))
            except studio_module.StudioError as exc:
                return self._send(400, {"error": str(exc)})
        if parts == ["studio", "schedules"]:
            from workbench.schedules import redact_schedule_for_read

            return self._send(200, {"schedules": [
                redact_schedule_for_read(store, record)
                for record in store.list_studio_schedules()]})
        if len(parts) == 3 and parts[0] == "studio" \
                and parts[1] == "schedules":
            from workbench.schedules import redact_schedule_for_read

            record = store.get_studio_schedule(parts[2])
            if record is None:
                return self._send(404, {"error": "unknown schedule"})
            return self._send(200, {"schedule":
                                   redact_schedule_for_read(
                                       store, record)})
        if len(parts) == 3 and parts[0] == "studio" \
                and parts[1] == "workflows":
            version = query.get("version", [None])[0]
            try:
                pinned = int(version) if version is not None else None
            except ValueError:
                return self._send(400, {"error":
                                        "version must be a whole number"})
            record = store.get_studio_workflow(parts[2], pinned)
            if record is None:
                return self._send(404, {"error":
                                        "unknown studio workflow"})
            return self._send(200, {"workflow": record})
        self._send(404, {"error": "unknown endpoint"})

    def _api_post(self, parsed: Any) -> None:
        parts = [p for p in parsed.path[len(API_PREFIX) + 1:].split("/")
                 if p]
        if parts == ["executions"]:
            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            try:
                exec_id = self.state.executor.submit(
                    body.get("workflow_id", ""),
                    body.get("driver", ""),
                    body.get("params", {}),
                    profile=body.get("profile"),
                    confirm_profile=body.get("confirm_profile") is True,
                    approval=body.get("approval"))
            except ExecutorBusyError as exc:
                self._alert("busy", "warn",
                            f"admission refused: {exc}")
                return self._send(503, {"error": str(exc)})
            except authz_module.AuthzError as exc:
                return self._deny(exc)
            except WorkflowValidationError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(201, {"id": exec_id})
        if len(parts) == 3 and parts[0] == "executions" \
                and parts[2] == "cancel":
            if self.state.store.get_execution(parts[1]) is None:
                return self._send(404, {"error": "unknown execution"})
            try:
                body = self._read_json()
            except ValueError:
                body = {}
            try:
                cancelled = self.state.executor.cancel(
                    parts[1], approval=(body or {}).get("approval"))
            except authz_module.AuthzError as exc:
                return self._deny(exc, ref_kind="run",
                                       ref_id=parts[1])
            # Truthful stop: the request receipt PLUS the row's real
            # state (a request is not a termination).
            current = self.state.store.get_execution(parts[1])
            return self._send(200, {
                "cancelled": cancelled,
                "status": current.get("status") if current else None})
        if len(parts) == 3 and parts[0] == "executions" and parts[1] \
                and parts[2] in ("pause", "resume"):
            record = self.state.store.get_execution(parts[1])
            if record is None:
                return self._send(404, {"error": "unknown execution"})
            try:
                body = self._read_json()
            except ValueError:
                body = {}
            body = body or {}
            try:
                if parts[2] == "pause":
                    try:
                        seconds = float(body.get("seconds", 60.0))
                    except (TypeError, ValueError):
                        return self._send(
                            400, {"error": "seconds must be a number"})
                    done = self.state.executor.pause(
                        parts[1], seconds,
                        approval=body.get("approval"))
                else:
                    done = self.state.executor.resume(
                        parts[1], approval=body.get("approval"))
            except authz_module.AuthzError as exc:
                return self._deny(exc, ref_kind="run",
                                       ref_id=parts[1])
            except WorkflowValidationError as exc:
                return self._send(400, {"error": str(exc)})
            current = self.state.store.get_execution(parts[1])
            return self._send(200, {
                parts[2] + "d": done,
                "status": current.get("status") if current else None})
        if len(parts) == 3 and parts[0] == "executions" and parts[1] \
                and parts[2] == "recover":
            from recovery import plans as plans_module

            if self.state.store.get_execution(parts[1]) is None:
                return self._send(404, {"error": "unknown execution"})
            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            if not isinstance(body, dict):
                return self._send(400, {"error":
                                        "body must be an object"})
            try:
                result = plans_module.recover(
                    self.state.store, self.state.executor,
                    self.state.executor.authz, parts[1],
                    body.get("plan"),
                    approval=body.get("approval"))
            except plans_module.RecoveryError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(200, result)
        if len(parts) == 3 and parts[0] == "executions" and parts[1] \
                and parts[2] == "recovery-binding":
            from recovery import plans as plans_module

            if self.state.store.get_execution(parts[1]) is None:
                return self._send(404, {"error": "unknown execution"})
            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            if not isinstance(body, dict):
                return self._send(400, {"error":
                                        "body must be an object"})
            try:
                payload = plans_module.binding(
                    parts[1], body.get("plan"))
            except plans_module.RecoveryError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(200, payload)
        if parts == ["approvals"]:
            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            try:
                request_id = self.state.executor.authz.\
                    request_approval(
                        body.get("action", ""),
                        body.get("scope", {}),
                        body.get("params", {}))
            except authz_module.ApprovalDeniedError as exc:
                return self._deny(exc)
            except authz_module.AuthzError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(201, {"id": request_id})
        if len(parts) == 3 and parts[0] == "approvals" \
                and parts[2] == "approve":
            try:
                body = self._read_json()
            except ValueError:
                body = {}
            max_uses = body.get("max_uses", 1) \
                if isinstance(body, dict) else 1
            try:
                token = self.state.executor.authz.approve(
                    parts[1], max_uses=max_uses)
            except authz_module.ApprovalNotFoundError as exc:
                return self._send(404, {"error": str(exc)})
            except authz_module.AuthzError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(200, {"token": token})
        if parts == ["capabilities", "revoke"]:
            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            revoked = self.state.executor.authz.revoke(
                body.get("token", ""))
            return self._send(200, {"revoked": revoked})
        if parts == ["codeclaims"]:
            from veritas import codecheck as codecheck_module
            from workbench import codeclaim as codeclaim_module

            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            if not isinstance(body, dict):
                return self._send(400, {"error":
                                        "body must be an object"})
            if "approvals" in body:
                # Reviews attest owners, not claimants: self-supplied
                # approvals would be self-attestation wearing the
                # owner-approvals/1 producer.
                return self._send(400, {"error":
                                        "approvals come from the "
                                        "owner's codecheck-approvals."
                                        "json, never the request"})
            owner_path = Path(self.state.root) / \
                "codecheck-approvals.json"
            try:
                owner_approvals = codecheck_module.\
                    load_approvals_file(owner_path) \
                    if owner_path.is_file() else None
            except codecheck_module.ClaimError as exc:
                return self._send(500, {"error":
                                        "owner approvals unreadable: "
                                        f"{exc}"})
            try:
                exec_id = codeclaim_module.submit(
                    self.state.store, self.state.executor.authz,
                    body.get("repo", ""), body.get("claim"),
                    approvals=owner_approvals,
                    approval=body.get("approval"),
                    timeout=body.get("timeout", 300.0),
                    artifacts_root=Path(self.state.root) / "codeclaims",
                    worktree_parent=Path(self.state.root) / "worktrees",
                    trust=body.get("trust", "untrusted"))
            except codeclaim_module.CodecheckBusyError as exc:
                return self._send(503, {"error": str(exc)})
            except codeclaim_module.CodeclaimError as exc:
                return self._send(400, {"error": str(exc)})
            except authz_module.AuthzError as exc:
                return self._deny(exc)
            return self._send(201, {"id": exec_id})
        if parts == ["emergency", "stop"]:
            try:
                body = self._read_json()
            except ValueError:
                body = {}
            body = body or {}
            if body.get("confirm") is not True:
                return self._send(400, {"error":
                                        "emergency stop needs "
                                        "confirm=true"})
            try:
                result = self.state.executor.emergency_stop(
                    body.get("reason") or "operator emergency stop",
                    approval=body.get("approval"))
            except authz_module.AuthzError as exc:
                return self._deny(exc)
            try:
                self.state.schedules.shutdown()
            except Exception:  # noqa: BLE001 — best effort
                pass
            return self._send(200, result)
        if parts == ["emergency", "clear"]:
            try:
                body = self._read_json()
            except ValueError:
                body = {}
            try:
                cleared = self.state.executor.emergency_clear(
                    approval=(body or {}).get("approval"))
            except authz_module.AuthzError as exc:
                return self._deny(exc)
            self.state.schedules.ensure_running()
            return self._send(200, {"cleared": cleared})
        if parts == ["import"]:
            try:
                result = import_paths(
                    self.state.store, default_run_files(self.state.root))
            except (OSError, ValueError) as exc:
                return self._send(500, {"error": str(exc)})
            result["total"] = self.state.store.count()
            return self._send(200, result)
        if parts == ["campaigns"]:
            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            try:
                campaign_id = self.state.campaigns.create(body)
            except WorkflowValidationError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(201, {"id": campaign_id})
        if parts == ["lab", "claims"]:
            from dataclasses import asdict as _asdict

            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            try:
                claim = self.state.ledger.register(body)
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(201, {"claim": _asdict(claim)})
        if len(parts) == 4 and parts[:2] == ["lab", "claims"] \
                and parts[3] == "verify":
            import lab as _lab
            from dataclasses import asdict as _asdict

            from lab import checks as checks_module

            claim = self.state.ledger.get(parts[2])
            if claim is None:
                return self._send(404, {"error": "unknown claim"})
            root = Path(_lab.__file__).resolve().parent.parent
            findings = checks_module.verify_claim(claim, root)
            demotion = checks_module.suggest_status(claim, findings)
            severity = {"SUPPORTED": 4, "PARTIAL": 3,
                        "UNVERIFIED": 2, "UNAVAILABLE": 1,
                        "CONTRADICTED": 0}
            applied = None
            if demotion is not None and severity.get(
                    demotion, -1) < severity.get(claim.status, -1):
                claim = self.state.ledger.set_status(
                    claim.id, demotion,
                    f"verify: {len(findings)} finding(s); "
                    f"first: {findings[0]['code']}")
                applied = demotion
            return self._send(200, {
                "claim": _asdict(claim), "findings": findings,
                "demoted_to": applied})
        if parts == ["sequences"]:
            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            try:
                sequence_id = self.state.sequences.create(body)
            except WorkflowValidationError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(201, {"id": sequence_id})
        if len(parts) == 4 and parts[0] == "studio" \
                and parts[1] == "workflows" \
                and parts[3] == "approval-binding":
            from workbench import studio as studio_module

            record = self.state.store.get_studio_workflow(parts[2])
            if record is None:
                return self._send(404, {"error":
                                        "unknown studio workflow"})
            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            if not isinstance(body, dict):
                return self._send(400, {"error":
                                        "body must be an object"})
            from workbench import flow as flow_module

            key = body.get("key")
            gates = [g["key"] for g in flow_module.collect_approvals(
                (record.get("definition") or {}).get("steps", []))]
            if key not in gates:
                return self._send(400, {"error":
                                        f"no approval gate {key!r}"})
            variables = body.get("variables", {})
            if not isinstance(variables, dict):
                return self._send(400, {"error":
                                        "variables must be an object"})
            version = body.get("version", record["version"])
            task = studio_module.studio_workflow_id(parts[2])
            return self._send(200, {
                "action": "studio.step_approval",
                "scope": {"task": task, "key": key},
                "params": {
                    **studio_module.approval_params(
                        variables, version),
                    "step": key}})
        if parts == ["studio", "import"]:
            from workbench import studio as studio_module

            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            try:
                imported = studio_module.import_definition(body)
            except studio_module.StudioError as exc:
                return self._send(400, {"error": str(exc)})
            workflow_id = self.state.store.create_studio_workflow({
                "name": imported["name"],
                "description": imported["description"],
                "environment": imported["environment"],
                "env_params": {},
            })
            self.state.store.save_studio_version(
                workflow_id, imported["definition"])
            return self._send(201, {"id": workflow_id})
        if len(parts) == 4 and parts[0] == "studio" \
                and parts[1] == "workflows" and parts[3] == "dryrun":
            from workbench import studio as studio_module

            record = self.state.store.get_studio_workflow(parts[2])
            if record is None or record.get("definition") is None:
                return self._send(404, {"error":
                                        "unknown studio workflow"})
            try:
                body = self._read_json()
            except ValueError:
                body = {}
            if not isinstance(body, dict):
                return self._send(400, {"error":
                                        "body must be an object"})
            definition = {**record["definition"],
                          "environment": record["environment"]}
            return self._send(200, studio_module.dry_run(
                definition, body.get("variables")))
        if parts == ["studio", "schedules"]:
            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            from workbench.schedules import ScheduleError

            try:
                schedule_id = self.state.schedules.create(body)
            except ScheduleError as exc:
                return self._send(400, {"error": str(exc)})
            self.state.schedules.ensure_running()
            return self._send(201, {"id": schedule_id})
        if len(parts) == 4 and parts[0] == "studio" \
                and parts[1] == "schedules" and parts[3] == "stop":
            from workbench.schedules import ScheduleError

            try:
                record = self.state.schedules.stop(parts[2])
            except ScheduleError as exc:
                return self._send(404, {"error": str(exc)})
            from workbench.schedules import redact_schedule_for_read

            return self._send(200, {"schedule":
                                   redact_schedule_for_read(
                                       self.state.store, record)})
        if parts == ["studio", "validate"]:
            from workbench import studio as studio_module

            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            definition = body.get("definition", body)
            if not isinstance(definition, dict):
                return self._send(400, {"error":
                                        "definition must be an object"})
            if body.get("environment") is not None:
                definition = {**definition,
                              "environment": body["environment"]}
            return self._send(200, {"errors":
                                    studio_module.validate_definition(
                                        definition)})
        if parts == ["studio", "workflows"]:
            from workbench import studio as studio_module

            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            name = (body.get("name") or "").strip()
            environment = body.get("environment")
            if not name:
                return self._send(400, {"error":
                                        "studio workflow name is required"})
            if len(name) > 120:
                return self._send(400, {"error":
                                        "name must be at most 120 "
                                        "characters"})
            if environment not in studio_module.ENVIRONMENTS:
                return self._send(400, {"error":
                                        "environment must be one of "
                                        f"{list(studio_module.ENVIRONMENTS)}"})
            param_errors = studio_module.validate_env_params(
                body.get("env_params"))
            if param_errors:
                return self._send(400, {"error": "; ".join(param_errors)})
            workflow_id = self.state.store.create_studio_workflow({
                "name": name,
                "description": body.get("description", ""),
                "environment": environment,
                "env_params": body.get("env_params") or {},
            })
            return self._send(201, {"id": workflow_id})
        if len(parts) == 3 and parts[0] == "studio" \
                and parts[1] == "workflows":
            from workbench import studio as studio_module

            try:
                body = self._read_json()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            record = self.state.store.get_studio_workflow(parts[2])
            if record is None:
                return self._send(404, {"error":
                                        "unknown studio workflow"})
            definition = body.get("definition")
            if not isinstance(definition, dict):
                return self._send(400, {"error":
                                        "definition must be an object"})
            definition = {**definition,
                          "environment": record["environment"],
                          "env_params": record.get("env_params") or {}}
            errors = studio_module.validate_definition(definition)
            if errors:
                return self._send(400, {"error": "definition invalid",
                                        "errors": errors})
            version = self.state.store.save_studio_version(
                parts[2], definition)
            return self._send(200, {"id": parts[2], "version": version})
        if len(parts) == 4 and parts[0] == "studio" \
                and parts[1] == "workflows" and parts[3] == "clone":
            try:
                new_id = self.state.store.clone_studio_workflow(parts[2])
            except KeyError:
                return self._send(404, {"error":
                                        "unknown studio workflow"})
            return self._send(201, {"id": new_id})
        if len(parts) == 3 and parts[0] == "campaigns" \
                and parts[2] in ("start", "pause", "resume", "cancel"):
            action = getattr(self.state.campaigns, parts[2])
            try:
                record = action(parts[1])
            except WorkflowValidationError as exc:
                message = str(exc)
                if message.startswith("unknown campaign"):
                    return self._send(404, {"error": message})
                return self._send(400, {"error": message})
            return self._send(200, {"campaign": record})
        if len(parts) == 3 and parts[0] == "sequences" \
                and parts[2] in ("start", "pause", "resume", "cancel"):
            action = getattr(self.state.sequences, parts[2])
            try:
                record = action(parts[1])
            except WorkflowValidationError as exc:
                message = str(exc)
                if message.startswith("unknown sequence"):
                    return self._send(404, {"error": message})
                return self._send(400, {"error": message})
            return self._send(200, {"sequence": record})
        self._send(404, {"error": "unknown endpoint"})

    def _stepshot(self, exec_id: str, ref: str) -> None:
        record = self.state.store.get_execution(exec_id)
        if record is None:
            return self._send(404, {"error": "unknown execution"})
        if not ref or "/" in ref or "\\" in ref or ".." in ref \
                or not ref.endswith(".png"):
            return self._send(400, {"error": "invalid shot reference"})
        shots = Path(self.state.executor.shots_dir)
        try:
            resolved = (shots / ref).resolve()
            resolved.relative_to(shots.resolve())
            data = resolved.read_bytes()
        except (OSError, ValueError):
            return self._send(404, {"error": "artifact unreadable"})
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_receipt(self, record: Mapping[str, Any]) -> Any:
        """Best-effort parsed receipt for the detail view (or None)."""
        raw = record.get("receipt_path")
        if not raw:
            return None
        path = Path(raw)
        if not path.is_absolute():
            path = self.state.root / path
        try:
            resolved = path.resolve()
            resolved.relative_to(self.state.root.resolve())
            with open(resolved, "rb") as fh:
                data = fh.read(1024 * 1024 + 1)
            if len(data) > 1024 * 1024:
                return None
            doc = json.loads(data.decode("utf-8"))
        except (OSError, ValueError):
            return None
        return doc if isinstance(doc, dict) else None

    def _has_steps(self, record: Mapping[str, Any]) -> bool:
        from workbench import studio as studio_module

        sibling = studio_module.steps_path_for_trace(
            record.get("trace_path"))
        if not sibling:
            return False
        path = Path(sibling)
        if not path.is_absolute():
            path = self.state.root / path
        try:
            resolved = path.resolve()
            resolved.relative_to(self.state.root.resolve())
            return resolved.is_file()
        except (OSError, ValueError):
            return False

    def _has_stages(self, record: Mapping[str, Any]) -> bool:
        from adapters import saucedemo as sauce_adapter

        sibling = sauce_adapter.stages_path_for_trace(
            record.get("trace_path"))
        if not sibling:
            return False
        path = Path(sibling)
        if not path.is_absolute():
            path = self.state.root / path
        try:
            resolved = path.resolve()
            resolved.relative_to(self.state.root.resolve())
            return resolved.is_file()
        except (OSError, ValueError):
            return False

    def _artifact(self, exec_id: str, kind: str) -> None:
        from adapters import saucedemo as sauce_adapter

        record = self.state.store.get_execution(exec_id)
        if record is None:
            return self._send(404, {"error": "unknown execution"})
        mapping = {"trace": ("trace_path", "application/json"),
                   "snapshot": ("snapshot_path", "application/json"),
                   "actions": ("actions_path", "application/json"),
                   "receipt": ("receipt_path", "application/json"),
                   "screenshot": ("screenshot_path", "image/png")}
        raw: Optional[str]
        if kind == "stages":
            raw = sauce_adapter.stages_path_for_trace(
                record.get("trace_path"))
            content_type = "application/json"
        elif kind == "steps":
            from workbench import studio as studio_module

            raw = studio_module.steps_path_for_trace(
                record.get("trace_path"))
            content_type = "application/json"
        elif kind in mapping:
            column, content_type = mapping[kind]
            raw = record.get(column)
        else:
            return self._send(400, {"error":
                f"unknown artifact kind {kind!r}"})
        if not raw:
            return self._send(404, {"error": f"no {kind} for execution"})
        path = Path(raw)
        if not path.is_absolute():
            path = self.state.root / path
        try:
            resolved = path.resolve()
            resolved.relative_to(self.state.root.resolve())
            # One open FD pins the inode: no stat-vs-read TOCTOU
            # (swap/growth window), and the read loop below stays
            # capped however much a concurrent writer appends.
            fd = os.open(resolved, os.O_RDONLY)
        except (OSError, ValueError):
            return self._send(404, {"error": "artifact unreadable"})
        try:
            size = os.fstat(fd).st_size
            if size > _ARTIFACT_READ_CAP:
                # 32 handler slots × unbounded reads = memory
                # pressure. The per-run artifact quota is 25 MB, so
                # nothing legitimate exceeds this cap; oversized
                # files fail loudly instead of loading whole.
                return self._send(413, {
                    "error": f"artifact too large ({size} bytes)"})
            chunks = []
            remaining = _ARTIFACT_READ_CAP + 1
            while remaining > 0:
                piece = os.read(fd, min(65536, remaining))
                if not piece:
                    break
                chunks.append(piece)
                remaining -= len(piece)
            data = b"".join(chunks)
            if len(data) > _ARTIFACT_READ_CAP:
                return self._send(413, {
                    "error": "artifact grew past cap during read"})
        except OSError:
            return self._send(404, {"error": "artifact unreadable"})
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _export_csv(self, filters: Dict[str, Any]) -> None:
        import csv
        import io
        store = self.state.store
        first = store.list_executions(filters=filters, sort="created_at",
                                      page=1, page_size=500)
        columns = list(first["rows"][0].keys()) if first["rows"] \
            else ["id"]
        if first["total"] > _EXPORT_ROW_CAP:
            return self._send(413, {
                "error": f"export too large ({first['total']} rows)"})
        # Streamed (HTTP/1.0 close-delimited): memory stays one page,
        # not the whole table. The row-count header lets the client
        # detect a truncated body (disconnect/timeout mid-stream).
        self.send_response(200)
        self.send_header("Content-Type", "text/csv")
        self.send_header("Content-Disposition",
                         "attachment; filename=chimera-executions.csv")
        self.send_header("X-Chimera-Row-Count", str(first["total"]))
        self.end_headers()
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=columns,
                                extrasaction="ignore")
        try:
            writer.writeheader()
            self.wfile.write(buf.getvalue().encode("utf-8"))
            buf.seek(0)
            buf.truncate(0)
            page = 1
            while True:
                chunk = first if page == 1 else store.list_executions(
                    filters=filters, sort="created_at",
                    page=page, page_size=500)
                for row in chunk["rows"]:
                    writer.writerow({
                        key: _csv_cell(value)
                        for key, value in row.items()})
                    self.wfile.write(buf.getvalue().encode("utf-8"))
                    buf.seek(0)
                    buf.truncate(0)
                if page >= chunk["pages"] or not chunk["rows"]:
                    break
                page += 1
        except (BrokenPipeError, ConnectionResetError):
            pass  # client went away mid-stream: nothing to do

    # -- helpers --------------------------------------------------------

    def _boundary_ok(self) -> bool:
        """Reject rebound hosts and cross-origin requests (403)."""
        host = (self.headers.get("Host") or "").strip().lower()
        name = host.split(":", 1)[0].strip("[]")
        if name not in ("127.0.0.1", "localhost"):
            self._send(403, {"error":
                "refusing request for non-loopback host"})
            return False
        origin = self.headers.get("Origin")
        if origin is not None:
            try:
                parts = urllib.parse.urlparse(origin)
            except Exception:  # noqa: BLE001 — fail closed
                parts = None
            if parts is None or parts.scheme != "http" \
                    or (parts.netloc or "").lower() != host:
                self._send(403, {"error":
                    "refusing cross-origin request"})
                return False
        site = (self.headers.get("Sec-Fetch-Site") or "").lower()
        if site and site not in ("same-origin", "none"):
            self._send(403, {"error": "refusing cross-site request"})
            return False
        return True

    def _read_json(self) -> Dict[str, Any]:
        ctype = (self.headers.get("Content-Type") or "").split(";")[0]
        if ctype.strip().lower() != "application/json":
            raise ValueError(
                "request body must be JSON "
                "(Content-Type: application/json)")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length < 0 or length > 1_000_000:
            # Drain a bounded prefix so the client receives the 400
            # instead of a reset connection; the cap bounds the drain
            # against lying Content-Length values.
            remaining = min(max(length, 0), 8_000_000)
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            raise ValueError("request body too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            raise ValueError("request body must be JSON") from None
        if not isinstance(body, dict):
            raise ValueError("request body must be a JSON object")
        return body

    def _send(self, status: int, payload: Any) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, target: str) -> None:
        self.send_response(302)
        self.send_header("Location", target)
        self.end_headers()


def create_server(root: Path, port: int = 0,
                  state: Optional[WorkbenchState] = None,
                  static_dir: Optional[Path] = None
                  ) -> http.server.ThreadingHTTPServer:
    # ``root`` is the STATE root (database, traces, artifacts).
    # Static files always come from the package directory (or the
    # explicit ``static_dir`` in tests) — never from CWD or --root.
    handler = type("WorkbenchHandler", (Handler,), {})
    handler.state = state or WorkbenchState(root)
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", port),
        functools.partial(handler,
                          directory=str(static_dir or ROOT)))
    server.daemon_threads = True
    # Bounded handler concurrency: API calls are quick single-shot
    # DB/file operations, so 32 in flight is generous; excess waits
    # SLOT_WAIT_S then gets an explicit 503 (see handle_one_request).
    server.handler_slots = threading.Semaphore(32)
    return server


def main(argv: Optional[list] = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(
        description="Chimera Workbench server")
    parser.add_argument("--port", type=int, default=8130)
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--no-import", action="store_true",
                        help="skip the first-start history import")
    args = parser.parse_args(argv)
    root = Path(args.root)
    state = WorkbenchState(root)
    if not args.no_import:
        result = state.ensure_history()
        if result["files"]:
            print(f"imported {result['imported']} benchmark episodes "
                  f"as labelled history")
    server = create_server(root, args.port, state)
    port = server.server_address[1]
    print(f"Chimera Workbench: http://127.0.0.1:{port}/workbench/")
    print(f"Research Console:  http://127.0.0.1:{port}/research/")
    state.schedules.ensure_running()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        state.schedules.shutdown()
        server.server_close()
        state.store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
