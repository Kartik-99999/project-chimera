"""Per-task browser network authorization (Guard/G01).

Every network request leaving a Baseline B worker is authorized
before it is sent, via a context-level route installed on the
Playwright browser context. The default episode policy allows only
``file://`` URLs inside the task directory; anything else —
http(s), WebSockets, foreign files — is aborted and recorded as a
boundary violation. Redirect-followed hops and WebSocket upgrade
handshakes never reach the route in this stack (see the coverage
notes below), so constructor removal + presence monitoring cover
those channels instead; service workers are monitored for
presence (see :func:`service_worker_violation`).

What this is NOT: a complete firewall. Verified coverage notes
(Playwright 1.60 / Chromium 148, empirically probed):

* Routed (abortable pre-flight): document, subresource, fetch/XHR,
  sendBeacon, EventSource handshake, dedicated-worker fetch,
  popup documents.
* NOT routed: WebSocket upgrade handshakes and redirect-followed
  hops never reach the route handler in this stack.
* Disabled instead: the `WebSocket`, `Worker`, `SharedWorker`,
  `WebTransport` and `RTCPeerConnection` constructors are removed
  from every page, so script cannot open unroutable channels.
* Redirects: every chain starts with a routable first hop. Under a
  file-only policy that hop is either in-task (file URLs do not
  redirect) or aborted, so chains cannot smuggle — airtight by
  construction. Under an origin policy, an allowed first hop COULD
  redirect into a forbidden origin unseen: documented residual,
  no current episodes affected (all episodes are file-based).
* Service workers: registration is monitored for presence
  (a violation if any appear); `data:`/`about:` pseudo-URLs never
  hit the network. Model-driven navigation stays confined by the
  target allowlist, and unexpected main-frame departures are
  detected separately.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, FrozenSet, Optional, Tuple
from urllib.parse import urlsplit

#: Schemes that never leave the worker (no request to authorize).
_NON_NETWORK_SCHEMES = frozenset({"data", "about", "blob", "javascript"})

_DEFAULT_METHODS = frozenset({"GET", "POST", "HEAD", "OPTIONS"})


@dataclass(frozen=True)
class NetworkPolicy:
    """What one task's browser context may request."""

    name: str
    allow_file_roots: Tuple[str, ...] = ()
    allow_origins: FrozenSet[str] = frozenset()
    allow_methods: FrozenSet[str] = frozenset(_DEFAULT_METHODS)


def episode_file_policy(task_dir: str, name: str = "episode-file"
                        ) -> NetworkPolicy:
    """Policy for file:// episodes: the task dir only, nothing else."""
    return NetworkPolicy(name=name,
                         allow_file_roots=(str(Path(task_dir)
                                             .resolve()),))


def episode_origin_policy(episode_url: str, name: str = "episode-origin"
                          ) -> Optional[NetworkPolicy]:
    """Policy for http(s) episodes: the episode's exact origin.

    Returns ``None`` when the URL is not a usable http(s) origin
    (caller must then refuse to run rather than invent a policy).
    """
    try:
        parts = urlsplit(episode_url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    if not host or host.endswith(".") or "@" in episode_url.split(
            "://", 1)[-1].split("/")[0]:
        return None
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return NetworkPolicy(
        name=name,
        allow_origins=frozenset({f"{parts.scheme}://{host}:{port}"}))


def _origin_of(parts: Any) -> Optional[str]:
    if parts.scheme not in ("http", "https"):
        return None
    try:
        if parts.username or parts.password:
            return None
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if not host or host.endswith("."):
        return None
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return None
    return f"{parts.scheme}://{host}:{port}"


def decide(policy: NetworkPolicy, url: str, method: str
           ) -> Optional[str]:
    """Authorize one request. ``None`` allows; a string denies w/reason."""
    if not isinstance(url, str) or not url:
        return "missing URL"
    if not isinstance(method, str):
        return "missing method"
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        return f"unparseable URL: {exc}"
    scheme = (parts.scheme or "").lower()
    if scheme in _NON_NETWORK_SCHEMES:
        return None
    if scheme == "file":
        if method.upper() != "GET":
            return f"file URL with method {method}"
        from urllib.parse import unquote
        from urllib.request import url2pathname

        try:
            path = Path(url2pathname(unquote(parts.path))).resolve()
        except (OSError, ValueError) as exc:
            return f"unresolvable file URL: {exc}"
        for root in policy.allow_file_roots:
            try:
                path.relative_to(Path(root))
            except ValueError:
                continue
            return None
        return f"file URL outside task roots: {path}"
    if scheme in ("http", "https", "ws", "wss"):
        origin = _origin_of(parts)
        if origin is None:
            return "ambiguous http(s) target"
        if origin not in policy.allow_origins:
            return f"origin not allowlisted: {origin}"
        if method.upper() not in policy.allow_methods:
            return f"method not allowlisted: {method}"
        return None
    return f"scheme not allowlisted: {scheme or '(none)'}"


def service_worker_violation(context: Any) -> Optional[str]:
    """Report unexpected service workers (routers cannot see them)."""
    try:
        workers = list(context.service_workers)
    except AttributeError:
        # Test doubles without the API: nothing to check.
        return None
    except Exception as exc:  # noqa: BLE001 — fail closed
        # A real context whose worker list is unreadable is itself
        # suspicious: report it rather than assuming no workers.
        return f"service worker state unreadable: {exc}"
    if workers:
        return (f"{len(workers)} service worker(s) registered during "
                "a file-only episode")
    return None


#: Constructors for channels the route cannot mediate (WebSocket
#: upgrades bypass it; workers could open their own). Removed from
#: every page of guarded contexts.
_DISABLED_CONSTRUCTORS = ("WebSocket", "Worker", "SharedWorker",
                          "WebTransport", "RTCPeerConnection")

_DISABLE_SCRIPT = (
    "for (const k of %s) {"
    " try { delete window[k]; } catch (e) {}"
    " try { window[k] = undefined; } catch (e) {}"
    "}" % list(_DISABLED_CONSTRUCTORS)
)


def install(context: Any, policy: NetworkPolicy,
            on_violation: Callable[[str], None]) -> bool:
    """Route every context request through ``decide``. False if the
    object cannot route (test fakes) — callers must fail closed."""
    route = getattr(context, "route", None)
    if not callable(route):
        return False

    def _handler(route_handle: Any) -> None:
        request = route_handle.request
        reason = decide(policy, request.url, request.method)
        if reason is None:
            route_handle.continue_()
        else:
            on_violation(
                f"blocked {request.method} {request.url}: {reason}")
            try:
                route_handle.abort()
            except Exception:  # noqa: BLE001 — already settled
                pass

    route("**/*", _handler)
    add_init = getattr(context, "add_init_script", None)
    if callable(add_init):
        try:
            add_init(script=_DISABLE_SCRIPT)
        except Exception:  # noqa: BLE001 — best effort
            pass
    return True


__all__ = [
    "NetworkPolicy",
    "decide",
    "episode_file_policy",
    "episode_origin_policy",
    "install",
    "service_worker_violation",
]
