"""Authorization gateway: typed capabilities + approvals (G08).

Threat model (honest scope): this is a single-user local server, so
there is no operator identity to check — approval cannot stop a
malicious local operator and does not try. What it stops: unintended
submits (confused deputy: a page, script, or agent step submitting
consequential work the operator never confirmed), replayed or
tampered approvals, stale approvals, and scope creep. Every
consequential action needs a SECOND, explicit operator step whose
result is bound to the exact action, scope, and parameters.

Mechanics:

- Policy (data): ordered rules mapping (action, scope) to
  allow / deny / require-approval. Unknown actions default-deny.
- Approval requests: minted per sensitive call, short TTL,
  single-approve (replay-safe).
- Capability tokens: opaque 128-bit bearers in a server-side
  registry (unforgeable by construction — no parser, no crypto to
  misuse; signed capabilities arrive with G09 key management).
  Single-use by default, monotonic expiry, exact parameter binding
  (any substitution or extra parameter refuses), explicit
  revocation.
- Tokens never persist and are never logged: restart clears them
  (safe default), and error paths never echo them.

Sensitive actions wired today: user-profile browser runs
(``run.profile``) and external-environment studio runs
(``run.external``). Routine local runs stay frictionless.
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

#: Approval requests die this fast without an operator (seconds).
APPROVAL_TTL_S = 300.0

#: Minted capabilities live this long at most (seconds).
CAPABILITY_TTL_S = 300.0

#: Live capability entries cap (revocation-spam bound).
_MAX_LIVE_CAPABILITIES = 16384


class AuthzError(ValueError):
    """Base authorization failure (never carries token material)."""


class ApprovalRequiredError(AuthzError):
    """The action needs an operator approval first."""


class ApprovalDeniedError(AuthzError):
    """The policy denies this action outright."""


class ApprovalNotFoundError(AuthzError):
    """Unknown, expired, or already-consumed approval request."""


class CapabilityError(AuthzError):
    """A capability token was rejected (no reason details leak)."""


@dataclass(frozen=True)
class Decision:
    effect: str  # allow | deny | require-approval
    reason: str = ""


def _scope_matches(pattern: Mapping[str, Any],
                   scope: Mapping[str, Any]) -> bool:
    """Subset match: every pattern key must equal; EXTRA keys in the
    presented scope are ignored BY DESIGN. Security attributes must
    therefore travel in capability ``params`` (exact-match) rather
    than in ``scope`` — callers are audited for this in M4-G05."""
    for key, want in pattern.items():
        if want == "*":
            continue
        if scope.get(key) != want:
            return False
    return True


@dataclass
class PolicyRule:
    action: str  # exact action, or "*" for the default rule
    scope: Dict[str, Any]
    effect: str
    reason: str = ""


DEFAULT_POLICY: Tuple[PolicyRule, ...] = (
    PolicyRule(action="run.profile", scope={}, effect="require-approval",
               reason="user-profile runs drive a logged-in browser"),
    PolicyRule(action="run.external", scope={},
               effect="require-approval",
               reason="external environments have outside side effects"),
    PolicyRule(action="run.local", scope={}, effect="allow"),
    PolicyRule(action="codecheck.run", scope={}, effect="allow",
               reason="local test execution (network-sandboxed "
                      "where the OS offers one; see the run's "
                      "sandbox label)"),
    PolicyRule(action="tool.browser_snapshot", scope={},
               effect="allow"),
    PolicyRule(action="tool.browser_read_text", scope={},
               effect="allow"),
    PolicyRule(action="tool.browser_navigate", scope={},
               effect="allow",
               reason="approved origins enforced at the tool"),
    PolicyRule(action="tool.browser_fill", scope={}, effect="allow",
               reason="demo-local page acts; netguard still applies"),
    PolicyRule(action="tool.browser_click", scope={}, effect="allow",
               reason="demo-local page acts; netguard still applies"),
    PolicyRule(action="tool.http_fetch", scope={}, effect="allow",
               reason="GET-only approved origins, bounded"),
    PolicyRule(action="tool.fs_read", scope={}, effect="allow"),
    PolicyRule(action="tool.fs_write", scope={}, effect="allow",
               reason="disposable root enforced at the tool"),
    PolicyRule(action="tool.db_query", scope={}, effect="allow",
               reason="read-only parameterized SELECT"),
    PolicyRule(action="tool.shell_run", scope={}, effect="allow",
               reason="reviewed argv allowlist + sandbox"),
    PolicyRule(action="studio.step_approval", scope={},
               effect="require-approval",
               reason="consequential workflow steps need an operator"),
    PolicyRule(action="pause", scope={}, effect="allow"),
    PolicyRule(action="resume", scope={}, effect="allow"),
    PolicyRule(action="emergency", scope={}, effect="allow",
               reason="local operator stop; gate this in shared use"),
    PolicyRule(action="recovery.execute", scope={},
               effect="require-approval",
               reason="recovery re-runs work; explicit decision"),
    PolicyRule(action="cancel", scope={}, effect="allow"),
    PolicyRule(action="approve", scope={}, effect="allow"),
    PolicyRule(action="*", scope={}, effect="deny",
               reason="unknown action"),
)


def decide(rules: Tuple[PolicyRule, ...], action: str,
           scope: Mapping[str, Any]) -> Decision:
    """First matching rule wins; the default rule must deny."""
    if not isinstance(action, str) or not action:
        return Decision("deny", "missing action")
    if not isinstance(scope, Mapping):
        return Decision("deny", "malformed scope")
    for rule in rules:
        if rule.action in (action, "*") and _scope_matches(
                rule.scope, scope):
            return Decision(rule.effect, rule.reason)
    return Decision("deny", "no rule matched")


@dataclass
class _ApprovalRequest:
    request_id: str
    action: str
    scope: Dict[str, Any]
    params: Dict[str, Any]
    expires_at: float
    approved: bool = False


@dataclass
class _Capability:
    token: str
    action: str
    scope: Dict[str, Any]
    params: Dict[str, Any]
    expires_at: float
    max_uses: int
    uses: int = 0
    revoked: bool = False


def _freeze(params: Mapping[str, Any]) -> Dict[str, Any]:
    import json

    try:
        return json.loads(json.dumps(params, sort_keys=True))
    except (TypeError, ValueError) as exc:
        raise AuthzError(
            f"parameters must be JSON-serializable: {exc}") from exc


class AuthorizationGateway:
    """Issues and enforces approvals + capabilities (in-memory)."""

    def __init__(self, rules: Tuple[PolicyRule, ...] = DEFAULT_POLICY,
                 approval_ttl_s: float = APPROVAL_TTL_S,
                 capability_ttl_s: float = CAPABILITY_TTL_S) -> None:
        self._rules = rules
        self._approval_ttl_s = approval_ttl_s
        self._capability_ttl_s = capability_ttl_s
        self._lock = threading.Lock()
        self._requests: Dict[str, _ApprovalRequest] = {}
        self._capabilities: Dict[str, _Capability] = {}

    # -- policy ------------------------------------------------------

    def decide(self, action: str,
               scope: Optional[Mapping[str, Any]]) -> Decision:
        return decide(self._rules, action, scope or {})

    # -- approvals ---------------------------------------------------

    def request_approval(self, action: str,
                         scope: Mapping[str, Any],
                         params: Mapping[str, Any]) -> str:
        """Open an approval request; returns its id (single-approve)."""
        decision = self.decide(action, scope)
        if decision.effect == "deny":
            raise ApprovalDeniedError(
                f"policy denies {action}: {decision.reason}")
        if decision.effect == "allow":
            raise AuthzError(
                f"{action} needs no approval; just do it")
        if not isinstance(scope, Mapping) \
                or not isinstance(params, Mapping):
            raise AuthzError("scope and params must be objects")
        frozen_params = _freeze(params)
        request_id = "apr-" + secrets.token_urlsafe(16)
        with self._lock:
            self._prune_locked()
            self._requests[request_id] = _ApprovalRequest(
                request_id=request_id, action=action,
                scope=dict(scope), params=frozen_params,
                expires_at=time.monotonic() + self._approval_ttl_s)
        return request_id

    def pending_requests(self) -> List[Dict[str, Any]]:
        """List open approval requests (no token material exists yet)."""
        with self._lock:
            self._prune_locked()
            return [{
                "id": r.request_id, "action": r.action,
                "scope": dict(r.scope), "params": dict(r.params),
                "expires_in_s": max(
                    0.0, r.expires_at - time.monotonic()),
            } for r in self._requests.values() if not r.approved]

    def approve(self, request_id: str, *,
                max_uses: int = 1) -> str:
        """Approve a request, minting a single-use capability token.

        The request dies here: approving twice (replay) fails, and
        the token binds the EXACT approved parameters.
        """
        if type(max_uses) is not int or max_uses < 1:
            raise AuthzError("max_uses must be a positive integer")
        with self._lock:
            self._prune_locked()
            req = self._requests.get(request_id)
            if req is None or req.approved:
                raise ApprovalNotFoundError(
                    "unknown, expired, or already-approved request")
            req.approved = True
            del self._requests[request_id]
            token = "cap-" + secrets.token_urlsafe(24)
            self._capabilities[token] = _Capability(
                token=token, action=req.action, scope=req.scope,
                params=req.params,
                expires_at=time.monotonic() + self._capability_ttl_s,
                max_uses=max_uses)
            return token

    # -- capabilities ------------------------------------------------

    def authorize(self, token: Any, action: str,
                  scope: Mapping[str, Any],
                  params: Mapping[str, Any]) -> None:
        """Consume one use of a capability, or raise CapabilityError.

        Checks, in order: known token, fresh, unrevoked, uses left,
        exact action, scope match, EXACT parameter match (any
        substitution, addition, or removal refuses). Reasons stay
        generic so a rejected guess teaches nothing.
        """
        with self._lock:
            self._prune_locked()
            cap = self._capabilities.get(token) \
                if isinstance(token, str) else None
            if cap is None or cap.revoked:
                raise CapabilityError("capability rejected")
            if cap.uses >= cap.max_uses:
                raise CapabilityError("capability rejected")
            if cap.action != action:
                raise CapabilityError("capability rejected")
            if not isinstance(scope, Mapping) or not _scope_matches(
                    cap.scope, scope):
                raise CapabilityError("capability rejected")
            try:
                frozen = _freeze(params)
            except AuthzError:
                raise CapabilityError("capability rejected") from None
            if frozen != cap.params:
                raise CapabilityError("capability rejected")
            cap.uses += 1

    def revoke(self, token: str) -> bool:
        """Revoke a capability. True when one was live."""
        with self._lock:
            cap = self._capabilities.get(token)
            if cap is None or cap.revoked:
                return False
            cap.revoked = True
            return True

    def _prune_locked(self) -> None:
        now = time.monotonic()
        dead_requests = [key for key, req in self._requests.items()
                         if req.expires_at <= now]
        for key in dead_requests:
            del self._requests[key]
        # NOTE: revoked capabilities are KEPT (not pruned) so a
        # replayed token is still recognized as revoked; only
        # expiry prunes. A live-entry cap bounds revocation spam
        # (oldest evicted first; evicting a live token fails its
        # next use closed, which beats unbounded growth).
        dead_caps = [key for key, cap in self._capabilities.items()
                     if cap.expires_at <= now]
        for key in dead_caps:
            del self._capabilities[key]
        while len(self._capabilities) > _MAX_LIVE_CAPABILITIES:
            self._capabilities.pop(
                next(iter(self._capabilities)))
