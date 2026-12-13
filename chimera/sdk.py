"""Public Chimera SDK: typed client for the local Workbench API.

Standard library only (``urllib`` + ``dataclasses``), no private
workbench imports: this is the same surface the external-agent
example and the ``chimera run`` / ``chimera inspect`` commands use.
The API is loopback-only by design (the server binds 127.0.0.1);
the client refuses non-loopback hosts unless ``allow_remote`` is
set explicitly.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

API_PREFIX = "/api/workbench"
SDK_VERSION = "1"

_LIVE = ("queued", "running", "paused")


class ChimeraError(Exception):
    """API failure: HTTP status plus the server's error message."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"chimera API {status}: {message}")
        self.status = status
        self.message = message


def _host(url: str) -> str:
    return (urllib.parse.urlparse(url).hostname or "").lower()


def _is_loopback(host: str) -> bool:
    return host in ("127.0.0.1", "::1", "localhost")


def _qp(segment: Any) -> str:
    """Quote one path segment so ids cannot escape their route."""
    return urllib.parse.quote(str(segment), safe="")


# -- typed models ----------------------------------------------------


@dataclass(frozen=True)
class SubmitRequest:
    workflow_id: str
    driver: str
    params: Dict[str, Any] = field(default_factory=dict)
    profile: Optional[str] = None
    confirm_profile: bool = False
    approval: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "workflow_id": self.workflow_id,
            "driver": self.driver,
            "params": self.params,
        }
        if self.profile is not None:
            body["profile"] = self.profile
            body["confirm_profile"] = self.confirm_profile
        if self.approval is not None:
            body["approval"] = self.approval
        return body


@dataclass(frozen=True)
class Check:
    check_id: str
    satisfied: Optional[bool]
    detail: str = ""

    @classmethod
    def from_dict(cls, raw: Any) -> "Check":
        raw = raw if isinstance(raw, dict) else {}
        satisfied = raw.get("satisfied")
        # Strict tri-state: real bools (and sqlite 0/1) decide;
        # truthy strings like "false" abstain instead of
        # misreading as True.
        if type(satisfied) is bool:
            clean: Any = satisfied
        elif type(satisfied) is int and satisfied in (0, 1):
            clean = bool(satisfied)
        else:
            clean = None
        return cls(check_id=str(raw.get("check_id", "?")),
                   satisfied=clean,
                   detail=str(raw.get("detail") or ""))


@dataclass(frozen=True)
class Failure:
    stage: str
    reason: str = ""
    check_id: Optional[str] = None
    action_seq: Any = None
    action_type: Optional[str] = None
    error_type: Optional[str] = None
    undecided: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["Failure"]:
        if not isinstance(raw, dict):
            return None
        undecided = raw.get("undecided") or []
        return cls(
            stage=str(raw.get("stage", "?")),
            reason=str(raw.get("reason") or ""),
            check_id=raw.get("check_id"),
            action_seq=raw.get("action_seq"),
            action_type=raw.get("action_type"),
            error_type=raw.get("error_type"),
            undecided=[str(c) for c in undecided
                       if isinstance(c, str)])


@dataclass(frozen=True)
class Execution:
    id: str
    workflow_id: str
    driver: str
    status: str
    verdict: str
    checks: List[Check] = field(default_factory=list)
    failure: Optional[Failure] = None
    error_type: Optional[str] = None
    error: Optional[str] = None
    duration_ms: Any = None
    receipt: Optional[Dict[str, Any]] = None

    @classmethod
    def from_dict(cls, raw: Any) -> "Execution":
        raw = raw if isinstance(raw, dict) else {}
        return cls(
            id=str(raw.get("id", "")),
            workflow_id=str(raw.get("workflow_id", "")),
            driver=str(raw.get("driver", "")),
            status=str(raw.get("status", "")),
            verdict=str(raw.get("verdict", "")),
            checks=[Check.from_dict(c)
                    for c in (raw.get("checks") or [])],
            failure=Failure.from_dict(raw.get("failure")),
            error_type=raw.get("error_type"),
            error=raw.get("error"),
            duration_ms=raw.get("duration_ms"),
            receipt=raw.get("receipt")
            if isinstance(raw.get("receipt"), dict) else None)

    @property
    def terminal(self) -> bool:
        # Terminal means "the worker will write no more": anything
        # but the two live states (succeeded/failed/cancelled/error
        # today; unknown future states fail safe, not hang).
        return self.status not in _LIVE


@dataclass(frozen=True)
class Event:
    id: int
    seq: int
    kind: str
    source: str
    summary: str
    parent_id: Optional[int] = None
    redacted: bool = False

    @classmethod
    def from_dict(cls, raw: Any) -> "Event":
        raw = raw if isinstance(raw, dict) else {}
        return cls(id=int(raw.get("id", 0) or 0),
                   seq=int(raw.get("seq", 0) or 0),
                   kind=str(raw.get("kind", "?")),
                   source=str(raw.get("source", "?")),
                   summary=str(raw.get("summary", "")),
                   parent_id=raw.get("parent_id"),
                   redacted=bool(raw.get("redacted")))


# -- client ----------------------------------------------------------


class Client:
    """Typed loopback client for the Workbench API."""

    def __init__(self, base_url: str = "http://127.0.0.1:8130",
                 timeout: float = 30.0,
                 allow_remote: bool = False) -> None:
        host = _host(base_url)
        if not host:
            raise ChimeraError(0, f"not a URL: {base_url!r}")
        if not allow_remote and not _is_loopback(host):
            raise ChimeraError(
                0, f"refusing non-loopback host {host!r}: the "
                   f"Chimera API is loopback-only (pass allow_remote="
                   f"True to override)")
        self._base = base_url.rstrip("/")
        self._timeout = timeout

    def _call(self, method: str, path: str,
              body: Any = None) -> Any:
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            self._base + API_PREFIX + path, data=data,
            method=method, headers=headers)
        try:
            with urllib.request.urlopen(req,
                                        timeout=self._timeout) as res:
                raw = res.read()
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8"))
                message = str(payload.get("error", exc))
            except ValueError:
                message = str(exc)
            raise ChimeraError(exc.code, message) from exc
        except OSError as exc:
            raise ChimeraError(
                0, f"cannot reach {self._base}: {exc}") from exc
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise ChimeraError(0, "server returned non-JSON") \
                from exc

    def health(self) -> Dict[str, Any]:
        return self._call("GET", "/health")

    def workflows(self) -> List[Dict[str, Any]]:
        return self._call("GET", "/workflows").get("workflows", [])

    def submit(self, request: SubmitRequest) -> str:
        return self._call("POST", "/executions",
                          request.to_dict())["id"]

    def get(self, exec_id: str) -> Execution:
        return Execution.from_dict(
            self._call("GET", f"/executions/{_qp(exec_id)}")[
                "execution"])

    def wait(self, exec_id: str,
             timeout: float = 300.0) -> Execution:
        """Poll until the run leaves queued/running (never forever)."""
        deadline = time.monotonic() + max(1.0, timeout)
        while True:
            record = self.get(exec_id)
            if record.terminal:
                return record
            if time.monotonic() >= deadline:
                raise ChimeraError(
                    0, f"run {exec_id} still {record.status} after "
                       f"{timeout}s")
            time.sleep(0.5)

    def cancel(self, exec_id: str) -> bool:
        return bool(self._call(
            "POST", f"/executions/{_qp(exec_id)}/cancel", {}
        ).get("cancelled", False))

    def pause(self, exec_id: str, seconds: float = 60.0) -> bool:
        return bool(self._call(
            "POST", f"/executions/{_qp(exec_id)}/pause",
            {"seconds": seconds}).get("paused", False))

    def resume(self, exec_id: str) -> bool:
        return bool(self._call(
            "POST", f"/executions/{_qp(exec_id)}/resume", {}
        ).get("resumed", False))

    def recover(self, exec_id: str, strategy: str, reason: str, *,
                approvals: Optional[Dict[str, str]] = None,
                approval: Optional[str] = None) -> Dict[str, Any]:
        return self._call(
            "POST", f"/executions/{_qp(exec_id)}/recover",
            {"plan": {"strategy": strategy, "reason": reason,
                      "approvals": approvals or {}},
             "approval": approval})

    def recoveries(self, exec_id: str) -> Dict[str, Any]:
        return self._call(
            "GET", f"/executions/{_qp(exec_id)}/recoveries")

    def recovery_binding(self, exec_id: str, strategy: str,
                         reason: str) -> Dict[str, Any]:
        return self._call(
            "POST", f"/executions/{_qp(exec_id)}/recovery-binding",
            {"plan": {"strategy": strategy, "reason": reason}})

    def claims(self, status: Optional[str] = None,
               claim_type: Optional[str] = None) -> Dict[str, Any]:
        query = urllib.parse.urlencode(
            [(key, value)
             for key, value in (("status", status),
                                ("type", claim_type))
             if value])
        return self._call(
            "GET", f"/lab/claims{'?' + query if query else ''}")

    def claim(self, claim_id: str) -> Dict[str, Any]:
        return self._call("GET", f"/lab/claims/{_qp(claim_id)}")

    def register_claim(self, claim: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("POST", "/lab/claims", claim)

    def verify_claim(self, claim_id: str) -> Dict[str, Any]:
        return self._call(
            "POST", f"/lab/claims/{_qp(claim_id)}/verify", {})

    def workers(self) -> Dict[str, Any]:
        return self._call("GET", "/workers")

    def alerts(self, page: int = 1,
               page_size: int = 50) -> Dict[str, Any]:
        return self._call(
            "GET", f"/alerts?page={int(page)}"
            f"&page_size={int(page_size)}")

    def emergency_stop(self, reason: str = "sdk stop") -> Dict[str, Any]:
        return self._call("POST", "/emergency/stop",
                          {"confirm": True, "reason": reason})

    def emergency_clear(self) -> bool:
        return bool(self._call(
            "POST", "/emergency/clear", {}).get("cleared", False))

    def submit_codeclaim(self, repo: str, claim: Dict[str, Any], *,
                         approval: Optional[str] = None,
                         timeout: float = 300.0,
                         trust: str = "untrusted") -> Execution:
        """Verify a code claim as a workbench run (synchronous).

        Returns the terminal execution: Guard authorized it,
        Veritas judged it, the Chronicle recorded it, and a
        receipt seals it — inspectable via get()/events()/graph().
        Reviews attest from the server owner's approvals file;
        callers cannot supply their own.
        ``trust`` scopes sandbox-less execution: untrusted
        claims (the default) are refused without an OS
        sandbox; pass ``"local"`` only for repos you authored
        and trust.
        """
        body: Dict[str, Any] = {"repo": repo, "claim": claim,
                                "timeout": timeout, "trust": trust}
        if approval is not None:
            body["approval"] = approval
        exec_id = self._call("POST", "/codeclaims", body)["id"]
        return self.get(exec_id)

    def events(self, exec_id: str, *,
               kinds: Optional[List[str]] = None,
               page_size: int = 500) -> List[Event]:
        query = f"?page_size={int(page_size)}"
        if kinds:
            query += "&kinds=" + ",".join(
                urllib.parse.quote(k) for k in kinds)
        page = self._call(
            "GET", f"/executions/{_qp(exec_id)}/events{query}")
        rows = page.get("rows", [])
        return [Event.from_dict(r) for r in rows
                if isinstance(r, dict)]

    def graph(self, exec_id: str) -> Dict[str, Any]:
        return self._call("GET", f"/executions/{_qp(exec_id)}/graph")

    def compare(self, exec_id: str, base_id: str) -> Dict[str, Any]:
        return self._call(
            "GET", f"/executions/{_qp(exec_id)}/compare?base="
            f"{urllib.parse.quote(base_id)}")

    def export(self, exec_id: str) -> Dict[str, Any]:
        return self._call("GET", f"/executions/{_qp(exec_id)}/export")

    def openapi(self) -> Dict[str, Any]:
        return self._call("GET", "/openapi.json")

    def studio_dryrun(self, workflow_id: str,
                      variables: Optional[Dict[str, Any]] = None
                      ) -> Dict[str, Any]:
        return self._call(
            "POST", f"/studio/workflows/{_qp(workflow_id)}/dryrun",
            {"variables": variables or {}})

    def studio_export(self, workflow_id: str) -> Dict[str, Any]:
        return self._call(
            "GET", f"/studio/workflows/{_qp(workflow_id)}/export")

    def studio_import(self, payload: Dict[str, Any]) -> str:
        return self._call("POST", "/studio/import", payload)["id"]

    def studio_templates(self) -> List[Dict[str, Any]]:
        return self._call("GET", "/studio/templates")["templates"]

    def studio_template(self, template_id: str) -> Dict[str, Any]:
        return self._call(
            "GET", f"/studio/templates/{_qp(template_id)}")[
                "template"]

    def studio_schedules(self) -> List[Dict[str, Any]]:
        return self._call("GET", "/studio/schedules")["schedules"]

    def studio_schedule(self, schedule_id: str) -> Dict[str, Any]:
        return self._call(
            "GET", f"/studio/schedules/{_qp(schedule_id)}")[
                "schedule"]

    def studio_schedule_create(
            self, payload: Dict[str, Any]) -> str:
        return self._call(
            "POST", "/studio/schedules", payload)["id"]

    def studio_schedule_stop(
            self, schedule_id: str) -> Dict[str, Any]:
        return self._call(
            "POST", f"/studio/schedules/{_qp(schedule_id)}/stop",
            {})["schedule"]

    def approval_request(self, action: str, scope: Dict[str, Any],
                         params: Dict[str, Any]) -> str:
        return self._call("POST", "/approvals", {
            "action": action, "scope": scope,
            "params": params})["id"]

    def approval_approve(self, request_id: str,
                         max_uses: int = 1) -> str:
        return self._call(
            "POST", f"/approvals/{_qp(request_id)}/approve",
            {"max_uses": max_uses})["token"]

    def artifact_url(self, exec_id: str, kind: str) -> str:
        return (f"{self._base}{API_PREFIX}/executions/{_qp(exec_id)}"
                f"/artifact?kind={urllib.parse.quote(kind)}")
