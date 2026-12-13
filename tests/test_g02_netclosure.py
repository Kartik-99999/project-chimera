"""M4-G02 closure battery: origin-policy enforcement, proven.

Probe 2026-12-12 proved redirect-followed hops bypass Playwright
routing in this stack (the forbidden server was hit while the
route saw only the first hop). This battery proves the closure:

- owned origin-policy contexts run behind the filtering proxy, so
  EVERY hop (redirect, popup, fetch, iframe, download, CONNECT)
  is decided before bytes flow — the forbidden server sees zero;
- the finished-response audit detects anything prevention missed;
- the constructor shield is verified in-page, not assumed;
- an unguarded control proves the harness CAN leak (else green
  would be vacuous); a stack pin fails loudly if Playwright ever
  starts routing hops (revisit then).

All servers are loopback with disposable data; nothing leaves the
machine. Server B is the forbidden counter: guarded tests assert
zero hits AND zero bytes to it.
"""

import http.server
import json
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from benchmarks import netguard
from benchmarks import netproxy as netproxy_module
from benchmarks.baseline_b import run_model
from chimera import llm


def _handler_a(state, b_base):
    class _A(http.server.BaseHTTPRequestHandler):
        def _rec(self):
            state.append((self.command, self.path))
            if self.path == "/hop":
                self.send_response(302)
                self.send_header("Location", f"{b_base}/landed")
                self.end_headers()
                return
            if self.path == "/hop2":
                self.send_response(302)
                self.send_header("Location", "/ok")
                self.end_headers()
                return
            if self.path == "/page":
                body = (f"<html><body>"
                        f"<iframe src='{b_base}/framed'></iframe>"
                        f"<a id='dl' href='{b_base}/file' "
                        f"download>dl</a></body></html>").encode()
            elif self.path == "/echo":
                body = ("cookie=%s|auth=%s|type=%s" % (
                    self.headers.get("Cookie", "-"),
                    self.headers.get("Authorization", "-"),
                    self.headers.get("Content-Type", "-"))).encode()
            else:
                body = b"ALLOWED-OK"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def log_message(self, *args):
            pass

    for method in ("GET", "POST", "HEAD"):
        setattr(_A, f"do_{method}", _A._rec)
    return _A


def _handler_b(state):
    class _B(http.server.BaseHTTPRequestHandler):
        def _rec(self):
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length:
                self.rfile.read(length)
            state.append((self.command, self.path, length))
            body = b"FORBIDDEN"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    for method in ("GET", "POST", "HEAD"):
        setattr(_B, f"do_{method}", _B._rec)
    return _B


def _serve(handler):
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread


@pytest.fixture()
def servers():
    a_hits, b_hits = [], []
    httpd_b, thread_b = _serve(_handler_b(b_hits))
    b_base = f"http://127.0.0.1:{httpd_b.server_address[1]}"
    httpd_a, thread_a = _serve(_handler_a(a_hits, b_base))
    a_base = f"http://127.0.0.1:{httpd_a.server_address[1]}"
    try:
        yield {"a": a_base, "b": b_base, "a_hits": a_hits,
               "b_hits": b_hits}
    finally:
        httpd_a.shutdown()
        httpd_b.shutdown()
        httpd_a.server_close()
        httpd_b.server_close()
        thread_a.join(timeout=10)
        thread_b.join(timeout=10)


@contextmanager
def _guarded(policy):
    """Assemble the owned-context stack: proxy + route + audit."""
    violations = []
    proxy = netproxy_module.FilteringProxy(policy)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                context = browser.new_context(
                    proxy={"server": proxy.server_url})
                assert netguard.install(
                    context, policy, violations.append) is True
                page = context.new_page()

                def _audit(response):
                    headers = response.headers or {}
                    if any(k.lower() == netproxy_module.BLOCK_HEADER.lower()
                           for k in headers):
                        return  # our own proxy refused it
                    reason = netguard.audit_url(
                        policy, response.url)
                    if reason is not None:
                        violations.append(
                            f"completed forbidden request "
                            f"{response.url}: {reason}")

                context.on("response", _audit)
                yield browser, context, page, proxy, violations
            finally:
                browser.close()
    finally:
        proxy.close()


def _origin(url):
    policy = netguard.episode_origin_policy(url)
    assert policy is not None
    return policy


# -- prevention: allowed work flows, forbidden sees zero ---------


def test_proxied_origin_episode_allows_listed_tasks(servers):
    policy = _origin(servers["a"])
    with _guarded(policy) as (browser, ctx, page, proxy, violations):
        page.goto(f"{servers['a']}/ok", timeout=10000)
        assert "ALLOWED-OK" in (page.text_content("body") or "")
        page.goto(f"{servers['a']}/hop2", timeout=10000)
        assert "ALLOWED-OK" in (page.text_content("body") or "")
        assert netguard.verify_shield(page) is None
    assert violations == [], violations
    snap = proxy.snapshot()
    assert snap["allowed"] >= 3, snap
    assert servers["b_hits"] == [], servers["b_hits"]


def test_redirect_hop_into_forbidden_yields_zero_bytes(servers):
    policy = _origin(servers["a"])
    with _guarded(policy) as (browser, ctx, page, proxy, violations):
        response = page.goto(f"{servers['a']}/hop", timeout=10000)
        assert response is not None and response.status == 403
    assert servers["b_hits"] == [], servers["b_hits"]
    snap = proxy.snapshot()
    assert snap["denied"] >= 1, snap
    assert any("not allowlisted" in r
               for r in snap["denied_reasons"]), snap


def test_direct_forbidden_navigation_blocked(servers):
    policy = _origin(servers["a"])
    with _guarded(policy) as (browser, ctx, page, proxy, violations):
        try:
            page.goto(f"{servers['b']}/landed", timeout=10000)
            navigated = True
        except Exception:  # noqa: BLE001 — aborted hop raises
            navigated = False
    assert navigated is False
    assert servers["b_hits"] == [], servers["b_hits"]
    assert any("not allowlisted" in v for v in violations), violations


def test_forbidden_encodings_blocked(servers):
    policy = _origin(servers["a"])
    port_b = servers["b"].rsplit(":", 1)[1]
    with _guarded(policy) as (browser, ctx, page, proxy, violations):
        for url in (f"http://127.0.0.1:{port_b}/landed",
                    f"http://localhost:{port_b}/landed"):
            try:
                page.goto(url, timeout=10000)
            except Exception:  # noqa: BLE001 — abort or refused
                pass
    assert servers["b_hits"] == [], servers["b_hits"]


def test_page_vectors_fetch_popup_iframe_download_blocked(servers):
    policy = _origin(servers["a"])
    with _guarded(policy) as (browser, ctx, page, proxy, violations):
        page.goto(f"{servers['a']}/page", timeout=10000)
        page.wait_for_timeout(800)  # let the iframe attempt load
        verdict = page.evaluate(
            f"() => fetch('{servers['b']}/collect', "
            f"{{method: 'POST', body: 'x'}})"
            f".then(() => 'LOADED', (e) => 'blocked:' + e)")
        assert verdict.startswith("blocked"), verdict
        page.evaluate(f"() => window.open('{servers['b']}/popup')")
        page.wait_for_timeout(500)
        try:
            page.click("#dl", timeout=5000)
        except Exception:  # noqa: BLE001 — aborted load may raise
            pass
        page.wait_for_timeout(500)
    assert servers["b_hits"] == [], servers["b_hits"]
    assert any("/framed" in v or "/collect" in v or "/popup" in v
               or "/file" in v for v in violations), violations


def test_worker_and_websocket_unconstructible(servers):
    policy = _origin(servers["a"])
    with _guarded(policy) as (browser, ctx, page, proxy, violations):
        page.goto(f"{servers['a']}/ok", timeout=10000)
        assert netguard.verify_shield(page) is None
        for expr in ("new Worker('x.js')",
                     "new WebSocket('ws://127.0.0.1:9/x')",
                     "new SharedWorker('x.js')"):
            try:
                page.evaluate(f"() => {{ {expr}; return 'BUILT'; }}")
                built = True
            except Exception:  # noqa: BLE001 — want TypeError
                built = False
            assert built is False, expr
    assert servers["b_hits"] == [], servers["b_hits"]


# -- controls: validity pin + stack pin + detection ----------------


def test_unguarded_control_leaks(servers):
    """Positive control: with no guard, the hop lands on B."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(f"{servers['a']}/hop", timeout=10000)
        assert page.url.startswith(servers["b"])
        browser.close()
    assert servers["b_hits"] != []


def test_redirect_hop_bypasses_route_without_proxy(servers):
    """Stack pin: the route sees the first hop only.

    If a future Playwright starts routing redirect hops, this
    test fails — revisit the proxy requirement then. Until that
    day, it is the proof that routing alone cannot enforce an
    origin policy.
    """
    seen = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context()
        context.route(
            "**/*",
            lambda route: (seen.append(route.request.url),
                           route.continue_()))
        page = context.new_page()
        page.goto(f"{servers['a']}/hop", timeout=10000)
        browser.close()
    assert seen == [f"{servers['a']}/hop"], seen
    assert servers["b_hits"] != [], "harness cannot leak?!"


def test_finished_audit_detects_smuggled_hop(servers):
    """Detection layer: audit flags the hop routing missed."""
    policy = _origin(servers["a"])
    completed = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context()
        assert netguard.install(
            context, policy, lambda msg: None) is True
        page = context.new_page()
        page.on("response",
                lambda resp: completed.append(resp.url))
        page.goto(f"{servers['a']}/hop", timeout=10000)
        browser.close()
    flagged = [u for u in completed
               if netguard.audit_url(policy, u) is not None]
    assert flagged == [f"{servers['b']}/landed"], completed


# -- proxy units (no browser) ---------------------------------------


def test_proxy_denies_before_connecting(servers):
    import socket as socket_module

    policy = _origin(servers["a"])
    with netproxy_module.FilteringProxy(policy) as proxy:
        port = proxy.port
        sock = socket_module.create_connection(
            ("127.0.0.1", port), timeout=10)
        try:
            sock.sendall(
                f"GET {servers['b']}/landed HTTP/1.1\r\n"
                f"Host: x\r\nConnection: close\r\n\r\n".encode())
            raw = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                raw += chunk
        finally:
            sock.close()
    assert raw.startswith(b"HTTP/1.0 403") or b" 403 " in raw[:60], \
        raw[:60]
    assert servers["b_hits"] == [], servers["b_hits"]
    assert proxy.snapshot()["denied"] == 1


def test_proxy_denies_connect_and_private_targets(servers):
    import socket as socket_module

    policy = _origin(servers["a"])
    with netproxy_module.FilteringProxy(policy) as proxy:
        port = proxy.port

        def _raw(payload):
            sock = socket_module.create_connection(
                ("127.0.0.1", port), timeout=10)
            try:
                sock.sendall(payload)
                raw = b""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
                return raw
            finally:
                sock.close()

        port_b = servers["b"].rsplit(":", 1)[1]
        refused = _raw(f"CONNECT 127.0.0.1:{port_b} "
                       f"HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        assert b" 403 " in refused[:60], refused[:60]
        for target in ("10.9.9.9:443", "192.168.7.7:80",
                       "169.254.9.9:80"):
            refused = _raw(f"CONNECT {target} "
                           f"HTTP/1.1\r\nHost: x\r\n\r\n".encode())
            assert b" 403 " in refused[:60], (target, refused[:60])
    assert servers["b_hits"] == [], servers["b_hits"]
    assert proxy.snapshot()["denied"] == 4


def test_rebinding_guard_blocks_private_dns():
    assert netproxy_module.rebinding_violation(
        "localhost") is not None
    assert netproxy_module.rebinding_violation("127.0.0.1") is None
    assert netproxy_module.rebinding_violation("::1") is None


def test_proxy_requires_origin_policy():
    file_policy = netguard.episode_file_policy("/nonexistent")
    try:
        netproxy_module.FilteringProxy(file_policy)
        created = True
    except netproxy_module.ProxyError:
        created = False
    assert created is False


# -- review fallout (F1–F9) -------------------------------------------


def test_factory_origin_episode_refused(tmp_path):
    """F1: factory + origin URL is unsupported → failed, no proxy."""

    def factory(_pw):
        raise AssertionError("factory must never run unguarded")

    client = llm.MetaModelClient(
        api_key="fake-key-for-tests",
        transport=llm.FakeTransport([llm.completion_body(json.dumps(
            {"action": "done", "claim": "failure",
             "reason": "unused"}))]))
    outcome = run_model(
        project_name="Acme", url="http://127.0.0.1:9/x",
        trace_dir=tmp_path, browser_factory=factory, client=client)
    assert outcome.terminal_status == "failed"
    assert outcome.error is not None and "proxied" in outcome.error


def test_audit_skips_proxy_marks_but_flags_leaks(servers):
    """F2/F3: context audit skips our 403s, flags real leaks."""
    from benchmarks.baseline_b import _attach_finished_audit

    class _Ctx:
        def __init__(self):
            self.handlers = {}

        def on(self, event, callback):
            self.handlers[event] = callback

    class _Resp:
        def __init__(self, url, headers):
            self.url = url
            self.headers = headers

    class _Rec:
        def __init__(self):
            self.rows = []

        def record(self, kind, evidence=None):
            self.rows.append((kind, evidence))

    policy = _origin(servers["a"])
    ctx, rec, violations = _Ctx(), _Rec(), []
    _attach_finished_audit(ctx, policy, rec, violations)
    audit = ctx.handlers["response"]
    audit(_Resp(f"{servers['b']}/landed",
                {netproxy_module.BLOCK_HEADER: "not allowlisted"}))
    assert violations == [], violations
    audit(_Resp(f"{servers['b']}/landed", {}))
    assert len(violations) == 1 and "completed forbidden" in \
        violations[0]
    audit(_Resp(f"{servers['a']}/ok", {}))
    assert len(violations) == 1


def test_proxy_forwards_stateful_headers_and_cors(servers):
    """F7/F8: cookies/auth/content-type + CORS survive the proxy."""
    import socket as socket_module

    policy = _origin(servers["a"])
    with netproxy_module.FilteringProxy(policy) as proxy:
        sock = socket_module.create_connection(
            ("127.0.0.1", proxy.port), timeout=10)
        try:
            sock.sendall(
                f"POST {servers['a']}/echo HTTP/1.1\r\n"
                f"Host: x\r\nCookie: session=abc\r\n"
                f"Authorization: Bearer t\r\n"
                f"Content-Type: text/plain\r\n"
                f"Content-Length: 2\r\n"
                f"Connection: close\r\n\r\nok".encode())
            raw = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                raw += chunk
        finally:
            sock.close()
    assert b"cookie=session=abc|auth=Bearer t|type=text/plain" in raw, \
        raw[:200]
    assert b"Access-Control-Allow-Origin: *" in raw, raw[:300]


def test_proxy_refuses_chunked_and_counts_errors(servers):
    """F5/F9: framed bodies refused; 501s counted, never forwarded."""
    import socket as socket_module

    policy = _origin(servers["a"])
    with netproxy_module.FilteringProxy(policy) as proxy:
        port = proxy.port

        def _raw(payload):
            sock = socket_module.create_connection(
                ("127.0.0.1", port), timeout=10)
            try:
                sock.sendall(payload)
                raw = b""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
                return raw
            finally:
                sock.close()

        chunked = _raw(
            f"POST {servers['a']}/echo HTTP/1.1\r\nHost: x\r\n"
            f"Transfer-Encoding: chunked\r\n"
            f"Connection: close\r\n\r\n".encode())
        assert b" 403 " in chunked[:60], chunked[:60]
        assert b"transfer-encoding" in chunked.lower()
        weird = _raw(b"FOO http://x/ HTTP/1.1\r\nHost: x\r\n\r\n")
        assert b" 501 " in weird[:60], weird[:60]
    snap = proxy.snapshot()
    assert snap["denied"] == 2, snap
    assert servers["a_hits"] == [], servers["a_hits"]


def test_connect_ipv6_parses_without_crash(servers):
    """F6: bracketed IPv6 parses (policy still decides)."""
    import socket as socket_module

    policy = _origin(servers["a"])
    with netproxy_module.FilteringProxy(policy) as proxy:
        port = proxy.port

        def _raw(payload):
            sock = socket_module.create_connection(
                ("127.0.0.1", port), timeout=10)
            try:
                sock.sendall(payload)
                raw = b""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
                return raw
            finally:
                sock.close()

        six = _raw(b"CONNECT [::1]:443 HTTP/1.1\r\nHost: x\r\n\r\n")
        assert b" 403 " in six[:60], six[:60]
        assert b"not allowlisted" in six, six[:160]
        bare = _raw(b"CONNECT ::1 HTTP/1.1\r\nHost: x\r\n\r\n")
        assert b" 403 " in bare[:60], bare[:60]
    assert servers["b_hits"] == [], servers["b_hits"]


# -- harness wiring (F-NET-1, F-NET-2) ---------------------------------


class _RoutelessCtx:
    def close(self):
        pass


class _RoutelessPage:
    url = "http://example.invalid/"

    def goto(self, url, timeout=None):
        raise AssertionError("must never navigate ungoverned")


class _RoutelessBrowser:
    def close(self):
        pass


def test_run_model_refuses_unroutable_context(tmp_path):
    def factory(_pw):
        return (_RoutelessBrowser(), _RoutelessCtx(),
                _RoutelessPage())

    client = llm.MetaModelClient(
        api_key="fake-key-for-tests",
        transport=llm.FakeTransport([llm.completion_body(json.dumps(
            {"action": "done", "claim": "failure",
             "reason": "unused"}))]))
    outcome = run_model(
        project_name="Acme", url="file:///demo/index.html",
        trace_dir=tmp_path, browser_factory=factory, client=client)
    assert outcome.terminal_status == "failed"
    assert outcome.error is not None and "ungoverned" in outcome.error


def test_verify_shield_unit_shapes():
    class _Page:
        def __init__(self, seen):
            self._seen = seen

        def evaluate(self, _js):
            if isinstance(self._seen, Exception):
                raise self._seen
            return self._seen

    assert netguard.verify_shield(_Page(
        "undefined,undefined,undefined,undefined,undefined")) is None
    assert "WebSocket" in (netguard.verify_shield(_Page(
        "function,undefined,undefined,undefined,undefined")) or "")
    # F4: short/ragged probe strings must not pass by truncation.
    assert netguard.verify_shield(_Page("undefined")) is not None
    assert netguard.verify_shield(_Page(
        "undefined,undefined")) is not None
    assert netguard.verify_shield(_Page("")) is not None
    assert netguard.verify_shield(_Page(
        RuntimeError("boom"))) is not None
    assert netguard.verify_shield(object()) is None


def test_owned_origin_episode_starts_proxy(servers, tmp_path,
                                           monkeypatch):
    """Owned origin episodes get a proxy; file episodes don't."""
    started = []
    real = netproxy_module.FilteringProxy
    orig_init = real.__init__

    def _recording_init(self, policy):
        started.append(sorted(policy.allow_origins))
        orig_init(self, policy)

    monkeypatch.setattr(real, "__init__", _recording_init)
    transport = llm.FakeTransport([llm.completion_body(json.dumps(
        {"action": "done", "claim": "failure",
         "reason": "wiring check"}))])
    client = llm.MetaModelClient(api_key="fake-key-for-tests",
                                 transport=transport)
    outcome = run_model(project_name="Acme",
                        url=f"{servers['a']}/ok",
                        trace_dir=tmp_path, client=client)
    assert outcome.trace_path is not None
    assert len(started) == 1, started
    assert started[0] == [servers["a"]], started
    demo = (Path(__file__).resolve().parent.parent / "demo_app"
            / "index.html")
    outcome = run_model(project_name="Acme", url=demo.as_uri(),
                        trace_dir=tmp_path, client=llm.MetaModelClient(
                            api_key="fake-key-for-tests",
                            transport=llm.FakeTransport(
                                [llm.completion_body(json.dumps(
                                    {"action": "done",
                                     "claim": "failure",
                                     "reason": "wiring"}))])))
    assert outcome.trace_path is not None
    assert len(started) == 1, started  # file policy: no proxy
