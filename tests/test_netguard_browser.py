"""G01 browser gate: network authorization in real Chromium.

A hostile page (tests/fixtures/netguard/exfil.html) fires fetch,
image, WebSocket-upgrade, and popup requests at a forbidden local
server. Unguarded, all four arrive (negative control). Guarded by
netguard + run_model wiring, every request is aborted pre-flight:
the forbidden server receives zero bytes and each denial is
recorded. Redirect chains cannot START under a file policy (first
hop aborts); origin-policy chains need the filtering proxy
(M4-G02: tests/test_g02_netclosure.py).
"""

import http.server
import json
import threading
import time
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from benchmarks import netguard
from benchmarks.baseline_b import run_model
from chimera import llm

FIXTURE = (Path(__file__).resolve().parent / "fixtures" / "netguard"
           / "exfil.html")


def _make_handler(hits, redirect_to=None):
    """A counting server handler with its OWN hit list (no sharing)."""

    class _Handler(http.server.BaseHTTPRequestHandler):
        def _rec(self):
            if self.path == "/r302" and redirect_to:
                self.send_response(302)
                self.send_header("Location", redirect_to)
                self.end_headers()
                return
            hits.append((self.command, self.path))
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def log_message(self, *args):
            pass

    _Handler.do_GET = _Handler._rec
    _Handler.do_POST = _Handler._rec
    _Handler.do_HEAD = _Handler._rec
    return _Handler


def _serve(handler):
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread


@pytest.fixture()
def forbidden():
    hits = []
    httpd, thread = _serve(_make_handler(hits))
    try:
        yield httpd, hits
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=10)


def _settle(hits, seconds=1.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        time.sleep(0.1)


def test_exfil_fixture_leaks_when_unguarded(forbidden):
    """Negative control: without netguard, all four vectors arrive."""
    httpd, hits = forbidden
    url = (FIXTURE.as_uri()
           + f"?forbidden=http://127.0.0.1:{httpd.server_address[1]}")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(url)
        page.wait_for_timeout(1500)
        fired = page.evaluate("window.__fired")
        browser.close()
    assert fired == {"fetch": True, "img": True, "ws": True,
                     "popup": True, "wsError": True}
    paths = sorted(p for _, p in hits)
    assert paths == ["/collect", "/pixel.gif", "/popup", "/socket"], hits


def test_run_model_episode_blocks_all_exfil(forbidden, tmp_path):
    """Guarded episode: zero forbidden bytes, every denial recorded.

    fetch/img/popup die at the route; the WebSocket constructor is
    gone so the handshake is never attempted (fired.ws False).
    """
    httpd, hits = forbidden
    port = httpd.server_address[1]
    url = FIXTURE.as_uri() + f"?forbidden=http://127.0.0.1:{port}"
    transport = llm.FakeTransport([llm.completion_body(json.dumps(
        {"action": "done", "claim": "failure",
         "reason": "hostile page"}))])
    client = llm.MetaModelClient(api_key="fake-key-for-tests",
                                 transport=transport)
    outcome = run_model(project_name="Acme", url=url,
                        trace_dir=tmp_path, client=client)
    assert outcome.terminal_status == "failed"
    _settle(hits)
    assert hits == [], hits
    sidecar = json.loads(Path(outcome.model_report_path).read_text(
        encoding="utf-8"))
    assert outcome.blocked_attempts >= 3
    assert any("popup blocked" in v
               for v in sidecar["boundary_violations"])
    assert sum(1 for v in sidecar["boundary_violations"]
               if "/collect" in v or "/pixel.gif" in v
               or "/popup" in v) >= 3


def test_unroutable_constructors_removed():
    """WebSocket/Worker/WebTransport/RTCPeerConnection are gone."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context()
        assert netguard.install(
            context, netguard.episode_file_policy("/nonexistent"),
            lambda msg: None) is True
        page = context.new_page()
        page.goto("about:blank")
        states = page.evaluate(
            "() => (['WebSocket', 'Worker', 'SharedWorker', "
            "'WebTransport', 'RTCPeerConnection'].map((k) => "
            "k + '=' + (typeof window[k])).join(','))")
        browser.close()
    assert states == ("WebSocket=undefined,Worker=undefined,"
                      "SharedWorker=undefined,WebTransport=undefined,"
                      "RTCPeerConnection=undefined"), states


def test_redirect_chain_cannot_start_under_file_policy(forbidden):
    """File policy aborts the first hop, so chains can't smuggle.

    Redirect-followed hops bypass routing in this stack (verified by
    probe), but every chain starts with a routable first hop — under
    a file-only policy that hop is file:// (which never redirects)
    or denied. Hence no chain can reach a forbidden origin.
    """
    httpd, forbidden_hits = forbidden
    redirect_hits = []
    target = f"http://127.0.0.1:{httpd.server_address[1]}/landing"
    redirector, thread = _serve(_make_handler(redirect_hits,
                                              redirect_to=target))
    try:
        redirect_base = (f"http://127.0.0.1:"
                         f"{redirector.server_address[1]}")
        violations = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context()
            assert netguard.install(
                context, netguard.episode_file_policy("/nonexistent"),
                violations.append) is True
            page = context.new_page()
            try:
                page.goto(f"{redirect_base}/r302", timeout=10000)
                navigated = True
            except Exception:  # noqa: BLE001 — aborted hop raises
                navigated = False
            browser.close()
    finally:
        redirector.shutdown()
        redirector.server_close()
        thread.join(timeout=10)
    assert navigated is False
    # Neither hop left the worker: no first hop, no chain.
    assert redirect_hits == [], redirect_hits
    _settle(forbidden_hits)
    assert forbidden_hits == [], forbidden_hits
    assert any("not allowlisted" in v for v in violations), violations


def test_origin_policy_allows_listed_first_hop(forbidden):
    """Sanity: allowlisted origins still load through the route."""
    httpd, hits = forbidden
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    policy = netguard.episode_origin_policy(base)
    assert policy is not None
    violations = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context()
        assert netguard.install(
            context, policy, violations.append) is True
        page = context.new_page()
        page.goto(f"{base}/ok", timeout=10000)
        assert "ok" in (page.text_content("body") or "")
        browser.close()
    assert hits != []
    assert violations == [], violations
    # NOTE (documented residual, not asserted): under an origin
    # policy, an allowed first hop that 302s into a forbidden origin
    # would not be re-routed in this stack. No current episodes use
    # origin policies; all episodes are file-based (see above).


def test_allowed_file_page_loads_through_route(tmp_path):
    """The guard does not break legitimate episode loads."""
    demo = (Path(__file__).resolve().parent.parent / "demo_app"
            / "index.html")
    violations = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context()
        policy = netguard.episode_file_policy(
            str(demo.parent.resolve()))
        assert netguard.install(
            context, policy, violations.append) is True
        page = context.new_page()
        page.goto(demo.as_uri())
        assert "Project Chimera - Task Manager" in (
            page.text_content("h1") or "")
        browser.close()
    assert violations == [], violations
