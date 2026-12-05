"""G19: disposable rehearsal environments — reset, cleanup, escapes.

Browser contexts prove reset + isolation + cleanup with real
Chromium. Container tests prove the hardened worker where a
daemon answers, and skip loudly otherwise (never fake a pass).
"""

import pytest

from sandbox import contexts as contexts_module
from sandbox import rehearse as rehearse_module
from sandbox import workers as workers_module


def _chromium_available():
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            browser.close()
        return True
    except Exception:
        return False


needs_chromium = pytest.mark.skipif(
    not _chromium_available(), reason="needs launchable Chromium")
needs_docker = pytest.mark.skipif(
    not workers_module.available(),
    reason="no container runtime answers")


# -- browser contexts ----------------------------------------------------------


@needs_chromium
def test_contexts_isolated_and_resettable():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        with contexts_module.DisposableContext(pw) as first:
            assert first.reset()["cookies"] == 0
            first.page.goto("about:blank")
            first.context.add_cookies([{
                "name": "tag", "value": "first",
                "domain": "example.com", "path": "/"}])
            assert first.reset()["cookies"] == 0
        with contexts_module.DisposableContext(pw) as second:
            # Nothing leaks across contexts.
            assert second.reset()["cookies"] == 0
            assert second.page.context.cookies() == []
        assert first.browser is None
        assert second.browser is None


@needs_chromium
def test_context_storage_snapshots(tmp_path):
    from playwright.sync_api import sync_playwright

    from chimera.agent import get_demo_url

    with sync_playwright() as pw:
        with contexts_module.DisposableContext(pw) as ctx:
            before = ctx.storage_snapshot()
            assert before["cookies"] == []
            ctx.page.goto(get_demo_url())
            ctx.page.evaluate(
                "() => localStorage.setItem('k', 'v')")
            after = ctx.storage_snapshot()
            assert after["storage"]["local"] == ["k"]


# -- dry-run vs rehearsal ----------------------------------------------------------


def _definition():
    return {
        "environment": "demo",
        "variables": [{"name": "word"}],
        "steps": [
            {"key": "go", "type": "navigate", "url": "demo"},
            {"key": "poke", "type": "fill",
             "selector": "#project-name", "value": "{{word}}"},
            {"key": "check", "type": "verify-text",
             "text": "Create Project"},
        ],
    }


def test_dry_run_inspects_without_executing():
    report = rehearse_module.dry_run(
        _definition(), {"word": "Acme"})
    assert report["errors"] == []
    assert report["executed"] is False
    assert [e["key"] for e in report["proposed"]] == [
        "go", "poke", "check"]
    assert report["preview"] == ["go", "poke", "check"]
    bad = rehearse_module.dry_run(
        {"environment": "demo", "steps": [{"key": "a"}]}, {})
    assert bad["errors"] != []
    assert bad["executed"] is False


@needs_chromium
def test_rehearsal_compares_actual_vs_plan(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        report = rehearse_module.rehearse(
            _definition(), {"word": "Acme"}, playwright=pw,
            trace_dir=tmp_path / "traces")
    assert report["initial"]["cookies"] == 0
    assert report["executed"] == ["go", "poke", "check"]
    assert report["verdict"] == "verified-success"
    assert all(c["satisfied"] is True for c in report["checks"])
    assert report["cleanup"] == {"browser_disconnected": True}
    assert report["run_success"] is True


@needs_chromium
def test_rehearsal_repeats_identically(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        first = rehearse_module.rehearse(
            _definition(), {"word": "Acme"}, playwright=pw,
            trace_dir=tmp_path / "t1")
        second = rehearse_module.rehearse(
            _definition(), {"word": "Acme"}, playwright=pw,
            trace_dir=tmp_path / "t2")
    assert first["initial"] == second["initial"]
    assert first["executed"] == second["executed"]
    assert [(c["check_id"], c["satisfied"])
            for c in first["checks"]] == [
                (c["check_id"], c["satisfied"])
                for c in second["checks"]]
    assert first["verdict"] == second["verdict"]


@needs_chromium
def test_rehearsal_rejects_invalid_definitions(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        with pytest.raises(ValueError, match="invalid"):
            rehearse_module.rehearse(
                {"environment": "demo",
                 "steps": [{"key": "a"}]},
                {}, playwright=pw, trace_dir=tmp_path)


# -- container workers -------------------------------------------------------------


@needs_docker
def test_container_allowlist_and_refusal(tmp_path):
    workers_module.ensure_image()
    with pytest.raises(workers_module.SandboxError,
                       match="unapproved"):
        workers_module.run("rm -rf /")
    with pytest.raises(workers_module.SandboxError,
                       match="not reviewed"):
        workers_module.ensure_image("evil:latest")
    done = workers_module.run("python-version")
    assert done["exit_code"] == 0
    assert "Python 3.12" in done["output"]
    assert done["user"] == "65534:65534"
    assert done["network"] == "none"


@needs_docker
def test_container_escape_battery_denies_all():
    report = workers_module.verify_isolation()
    assert report["all_denied"] is True, report
    assert set(report["checks"]) == {
        "write_denied", "non_root", "network_denied",
        "no_host_env", "memory_capped"}


@needs_docker
def test_container_python_fixture_read_only(tmp_path):
    fixture = tmp_path / "fx"
    fixture.mkdir()
    script = "assert 1 + 1 == 2\nprint('fixture-ok')\n"
    (fixture / "check_fx.py").write_text(script)
    done = workers_module.run(
        "python-file", fixture_dir=str(fixture),
        test_file="check_fx.py")
    assert done["exit_code"] == 0, done["output"]
    assert "fixture-ok" in done["output"]
    with pytest.raises(workers_module.SandboxError):
        workers_module.run(
            "python-file", fixture_dir=str(fixture),
            test_file="../evil.py")
    # The fixture dir is untouched (read as bytes; the container
    # mounts nothing, so it cannot write back by construction).
    assert (fixture / "check_fx.py").read_text() == script
    assert not list(fixture.glob("__pycache__"))


@needs_docker
def test_container_leaves_no_residue():
    import subprocess

    before = subprocess.run(
        ["docker", "ps", "-aq", "--filter", "name=chimera-"],
        capture_output=True, text=True, timeout=30, check=False)
    workers_module.run("python-version")
    after = subprocess.run(
        ["docker", "ps", "-aq", "--filter", "name=chimera-"],
        capture_output=True, text=True, timeout=30, check=False)
    assert before.stdout.strip() == ""
    assert after.stdout.strip() == ""
