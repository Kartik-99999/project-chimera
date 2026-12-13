"""Filtering loopback proxy: network enforcement below Playwright.

Playwright request routing cannot see redirect-followed hops or
WebSocket handshakes in this stack (proven by probe 2026-12-12:
a 302 hop reached the forbidden server while the route saw only
the first hop). Routing alone therefore cannot enforce an origin
policy. This proxy is the enforcement boundary that can:

- plain HTTP requests arrive in absolute form and are decided by
  :func:`benchmarks.netguard.decide` BEFORE forwarding — every hop
  of a redirect chain re-arrives here, so smuggling stops;
- HTTPS/WSS arrive as CONNECT with an explicit host:port, decided
  against the allowlisted origins before any tunnel opens;
- allowlisted DNS names that resolve to non-public IPs are refused
  (DNS-rebinding guard); loopback fixtures use literal IPs that
  the operator allowlists explicitly.

Bounds: loopback bind only, ephemeral port, 32 concurrent
connections, 15 s forward timeout, 30 s tunnel idle timeout, 8 MB
per-body caps, daemon threads, explicit close. No auth (loopback
only, dies with the episode), no MITM (CONNECT tunnels bytes;
origin-level enforcement only), no caching. Response headers pass
a small allowlist; hop-by-hop headers are stripped.

Closed (M5-G01, was F10): the guard used to resolve at
decide time while the forward/connect resolved again — a
hostile DNS winning that race could steer an allowlisted NAME
at a private IP. Names now resolve EXACTLY ONCE
(:func:`resolve_vetted`) and both the plain-HTTP forward and
the CONNECT tunnel open to the vetted address. Fixtures use
literals (never touched this path).
"""

from __future__ import annotations

import http.client
import ipaddress
import select
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from benchmarks import netguard

#: Max concurrent proxied connections (excess are refused).
MAX_CONNECTIONS = 32

#: Forward (plain HTTP) timeout, seconds.
FORWARD_TIMEOUT_S = 15.0

#: CONNECT tunnel idle timeout, seconds.
TUNNEL_IDLE_S = 30.0

#: Per-body byte cap in either direction.
BODY_CAP = 8 * 1024 * 1024

#: Response headers passed through to the client.
_PASS_HEADERS = frozenset({
    "content-type", "content-language", "content-encoding",
    "cache-control", "expires", "etag", "last-modified",
    "location", "set-cookie", "date", "vary",
    "access-control-allow-origin", "access-control-allow-methods",
    "access-control-allow-headers", "access-control-max-age",
})

#: Request headers forwarded upstream (no Connection/Upgrade/
#: Proxy-*: hop-by-hop stays here, and plain-HTTP WebSocket
#: upgrade stays broken even without the constructor shield).
_FWD_HEADERS = frozenset({
    "cookie", "authorization", "content-type", "accept",
    "accept-language", "accept-encoding", "referer", "origin",
})

#: Marks our own denials so the finished-response audit can tell
#: a correct block from a real leak (M4-G02 review F2).
BLOCK_HEADER = "X-Chimera-Block"


class ProxyError(ValueError):
    """The proxy cannot serve this configuration (loud)."""


def _origin_allowed(policy: netguard.NetworkPolicy,
                    scheme: str, host: str, port: int) -> bool:
    return (netguard.decide(
        policy, f"{scheme}://{host}:{port}/", "GET") is None)


def resolve_vetted(host: str) -> Tuple[Optional[str], Optional[str]]:
    """Resolve once; return ``(ip, None)`` or ``(None, reason)``.

    Literal IPs pass through untouched (the operator's explicit
    choice, loopback fixtures included). DNS names resolve
    EXACTLY ONCE here; any non-public answer refuses the whole
    name. Callers connect to the returned IP — never re-resolve
    — so a flapping hostile DNS cannot steer the connection
    after the guard ran (M5-G01 closes the F10 decide/connect
    race; fixtures use literals and never touch this path).
    """
    try:
        ipaddress.ip_address(host.strip("[]"))
        return host, None
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        return None, f"unresolvable proxy target {host!r}: {exc}"
    ips = sorted({info[4][0] for info in infos})
    bad = []
    for text in ips:
        try:
            if not ipaddress.ip_address(text).is_global:
                bad.append(text)
        except ValueError:
            bad.append(text)
    if bad:
        return None, (f"dns-rebinding guard: {host!r} resolves to "
                      f"non-public {','.join(bad)}")
    if not ips:
        return None, f"unresolvable proxy target {host!r}: no answers"
    return ips[0], None


def rebinding_violation(host: str) -> Optional[str]:
    """Refuse DNS names that resolve to non-public IPs.

    ``None`` allows: literal IPs are the operator's explicit
    choice (loopback fixtures included); public DNS is fine.
    A string denies with the reason.
    """
    _, reason = resolve_vetted(host)
    return reason


class _Handler(BaseHTTPRequestHandler):
    server_version = "ChimeraNetProxy/1"

    def log_message(self, *args: Any) -> None:  # noqa: ANN401
        pass

    @property
    def _proxy(self) -> "FilteringProxy":
        server = self.server
        assert isinstance(server, _Server)
        return server.owner

    def _deny(self, reason: str) -> None:
        self._proxy._note_denied(reason)
        body = f"blocked by netproxy: {reason}".encode("utf-8")
        try:
            self.send_response(403)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.send_header(BLOCK_HEADER, reason[:120])
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass

    def send_error(self, code: int,
                   message: Optional[str] = None,
                   explain: Optional[str] = None) -> None:
        # Count protocol errors (501 unknown method, 400 bad
        # request) as denials: nothing is forwarded on these paths.
        try:
            self._proxy._note_denied(f"http error {code}")
        except Exception:  # noqa: BLE001 — counting never breaks
            pass
        super().send_error(code, message, explain)

    def _forward_http(self) -> None:
        proxy = self._proxy
        if not proxy._slots.acquire(timeout=5.0):
            self._deny("proxy saturated")
            return
        try:
            self._forward_http_inner()
        finally:
            proxy._slots.release()

    def _forward_http_inner(self) -> None:
        proxy = self._proxy
        url = self.path  # absolute-form when sent to a proxy
        reason = netguard.decide(policy=proxy.policy, url=url,
                                 method=self.command)
        if reason is not None:
            self._deny(reason)
            return
        try:
            parts = urlsplit(url)
        except ValueError as exc:
            self._deny(f"unparseable URL: {exc}")
            return
        host = (parts.hostname or "").lower()
        port = parts.port or 80
        vetted, guard = resolve_vetted(host)
        if guard is not None or vetted is None:
            self._deny(guard or "unresolvable proxy target")
            return
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        if self.headers.get("Transfer-Encoding") is not None:
            # Chunked/framed bodies are not forwarded: read logic is
            # Content-Length-only, so anything else fails closed.
            self._deny("transfer-encoding unsupported")
            return
        try:
            # Connect to the VETTED address, not the name: the
            # guard's answer is the connection's answer (no
            # re-resolution, no race). The Host header below still
            # carries the original name for virtual hosting.
            upstream = http.client.HTTPConnection(
                vetted, port, timeout=FORWARD_TIMEOUT_S)
            body_len = 0
            body = None
            try:
                body_len = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._deny("bad content-length")
                return
            if body_len > BODY_CAP:
                self._deny("request body over cap")
                return
            if body_len:
                body = self.rfile.read(body_len)
            forward = {"Host": self.headers.get("Host", host),
                       "Connection": "close",
                       "User-Agent": self.headers.get(
                           "User-Agent", "ChimeraNetProxy/1")}
            for key, value in self.headers.items():
                if key.lower() in _FWD_HEADERS:
                    forward[key] = value
            upstream.request(self.command, path, body=body,
                             headers=forward)
            resp = upstream.getresponse()
            chunks: List[bytes] = []
            total = 0
            while True:
                data = resp.read(65536)
                if not data:
                    break
                total += len(data)
                if total > BODY_CAP:
                    self._deny("response body over cap")
                    return
                chunks.append(data)
            payload = b"".join(chunks)
            proxy._note_allowed(parts, len(payload))
            self.send_response(resp.status)
            for key, value in resp.getheaders():
                if key.lower() in _PASS_HEADERS:
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(payload)
        except (OSError, http.client.HTTPException) as exc:
            self._deny(f"upstream error: {exc}")
        finally:
            try:
                upstream.close()
            except Exception:  # noqa: BLE001 — best effort
                pass

    do_GET = _forward_http
    do_POST = _forward_http
    do_HEAD = _forward_http
    do_OPTIONS = _forward_http
    do_PUT = _forward_http
    do_DELETE = _forward_http
    do_PATCH = _forward_http

    def do_CONNECT(self) -> None:
        proxy = self._proxy
        if not proxy._slots.acquire(timeout=5.0):
            self._deny("proxy saturated")
            return
        try:
            self._connect_inner()
        finally:
            proxy._slots.release()

    def _connect_inner(self) -> None:
        proxy = self._proxy
        authority = self.path
        if "@" in authority or "/" in authority:
            self._deny("ambiguous CONNECT target")
            return
        if authority.startswith("["):
            # IPv6 literal: [::1]:443 (brackets required).
            host, _, port_text = authority[1:].partition("]:")
            if not host or "]" in host:
                self._deny("bad CONNECT target")
                return
        elif ":" not in authority:
            host, port_text = authority, ""
        else:
            # rpartition: host:port splits on the LAST colon; a bare
            # IPv6 literal without brackets has no valid split.
            host, _, port_text = authority.rpartition(":")
            if ":" in host or not host:
                self._deny("bad CONNECT target (bare IPv6?)")
                return
        host = host.strip("[]").lower()
        try:
            port = int(port_text) if port_text else 443
        except ValueError:
            self._deny("bad CONNECT port")
            return
        if not (1 <= port <= 65535):
            self._deny("CONNECT port out of range")
            return
        # https match covers wss-over-TLS too (CONNECT tunnels
        # bytes; netguard origins are http(s) only by design).
        allowed = _origin_allowed(proxy.policy, "https", host, port)
        if not allowed:
            self._deny(f"CONNECT target not allowlisted: {host}:{port}")
            return
        vetted, guard = resolve_vetted(host)
        if guard is not None or vetted is None:
            self._deny(guard or "unresolvable proxy target")
            return
        try:
            # The tunnel opens to the vetted address; the TLS
            # handshake inside still addresses the original name
            # (SNI), so origin semantics are unchanged.
            upstream = socket.create_connection(
                (vetted, port), timeout=FORWARD_TIMEOUT_S)
        except OSError as exc:
            self._deny(f"CONNECT failed: {exc}")
            return
        try:
            self.send_response(200, "Connection established")
            self.send_header("Connection", "close")
            self.end_headers()
            sent = self._relay(self.connection, upstream)
            proxy._note_allowed(None, sent, origin=f"tcp:{host}:{port}")
        except OSError:
            pass
        finally:
            try:
                upstream.close()
            except OSError:
                pass

    def _relay(self, downstream: socket.socket,
               upstream: socket.socket) -> int:
        total = 0
        downstream.setblocking(False)
        upstream.setblocking(False)
        while total < BODY_CAP:
            ready, _, _ = select.select(
                [downstream, upstream], [], [], TUNNEL_IDLE_S)
            if not ready:
                break
            for sock in ready:
                peer = upstream if sock is downstream else downstream
                try:
                    data = sock.recv(65536)
                except OSError:
                    return total
                if not data:
                    return total
                try:
                    peer.sendall(data)
                except OSError:
                    return total
                total += len(data)
        return total


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, owner: "FilteringProxy") -> None:
        self.owner = owner
        super().__init__(("127.0.0.1", 0), _Handler)


class FilteringProxy:
    """Loopback filtering proxy enforcing a NetworkPolicy."""

    def __init__(self, policy: netguard.NetworkPolicy) -> None:
        if not policy.allow_origins:
            raise ProxyError(
                "proxy needs an origin policy (file-only policies "
                "are already airtight via routing)")
        self.policy = policy
        self._lock = threading.Lock()
        self._allowed = 0
        self._denied = 0
        self._denied_reasons: List[str] = []
        self._bytes = 0
        self._per_origin: Dict[str, int] = {}
        self._slots = threading.Semaphore(MAX_CONNECTIONS)
        self._server = _Server(self)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()
        port = self._server.server_address[1]
        self.server_url = f"http://127.0.0.1:{port}"

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    def _note_allowed(self, parts: Any, count: int,
                      origin: Optional[str] = None) -> None:
        if origin is None and parts is not None:
            try:
                host = (parts.hostname or "").lower()
                port = parts.port or 80
                origin = f"{parts.scheme}://{host}:{port}"
            except ValueError:
                origin = "unknown"
        with self._lock:
            self._allowed += 1
            self._bytes += count
            if origin:
                self._per_origin[origin] = \
                    self._per_origin.get(origin, 0) + count

    def _note_denied(self, reason: str) -> None:
        with self._lock:
            self._denied += 1
            if len(self._denied_reasons) < 100:
                self._denied_reasons.append(reason[:160])

    def snapshot(self) -> Dict[str, Any]:
        """Counter snapshot for tests (allowed/denied/bytes/origins)."""
        with self._lock:
            return {"allowed": self._allowed, "denied": self._denied,
                    "bytes": self._bytes,
                    "per_origin": dict(self._per_origin),
                    "denied_reasons": list(self._denied_reasons)}

    def close(self) -> None:
        try:
            self._server.shutdown()
        finally:
            self._server.server_close()
            self._thread.join(timeout=5.0)

    def __enter__(self) -> "FilteringProxy":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


__all__ = [
    "BLOCK_HEADER",
    "BODY_CAP",
    "FilteringProxy",
    "ProxyError",
    "rebinding_violation",
    "resolve_vetted",
]
