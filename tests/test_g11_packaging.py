"""G11: public CLI/SDK/API contract plus the clean-wheel install test.

Fast tests pin every documented command's exit codes and the SDK's
typed surface; the wheel test builds the distribution, installs it
into a fresh venv without the source tree, and runs install,
execute, verify and inspect using only documented commands.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from chimera import cli as cli_module
from chimera.sdk import ChimeraError, Client, Event, Execution
from workbench import openapi as openapi_module

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "veritas" / "examples" / "quiz-grade"


def _run_cli(argv, **kwargs):
    return subprocess.run(
        [sys.executable, "-m", "chimera"] + argv,
        capture_output=True, text=True, timeout=120, cwd=str(ROOT),
        **kwargs)


# -- CLI exit codes ----------------------------------------------------


def test_cli_doctor_reports_ready():
    done = _run_cli(["doctor"])
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["python"].startswith("3.")
    for name in ("chimera", "adapters", "benchmarks", "workbench",
                 "veritas", "guard", "nexus", "tools", "mcp",
                 "sandbox"):
        assert report["packages"][name] is True, name


def test_cli_policy_allow_and_deny():
    done = _run_cli(["policy", "check", "--action", "run.local",
                     "--scope-json", "{}"])
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["effect"] == "allow"
    done = _run_cli(["policy", "check", "--action", "deploy.prod",
                     "--scope-json", "{}"])
    assert done.returncode == 1, done.stderr
    assert json.loads(done.stdout)["effect"] == "deny"
    done = _run_cli(["policy", "check", "--action", "run.local",
                     "--scope-json", "nope"])
    assert done.returncode == 3


def test_cli_benchmark_list_and_validate():
    done = _run_cli(["benchmark", "--list"])
    assert done.returncode == 0, done.stderr
    names = json.loads(done.stdout)["contracts"]
    assert "pypi" in names and "studio" in names
    for target in ("dev", "eval"):
        done = _run_cli(["benchmark", "--validate", target])
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout)["valid"] is True
    done = _run_cli(["benchmark", "--validate", str(ROOT / "nope")])
    assert done.returncode in (1, 3)


def test_cli_verify_shipped_example():
    base = ["verify",
            "--contract", str(EXAMPLES / "contract.json"),
            "--observations",
            str(EXAMPLES / "observations-pass.json"),
            "--run", "demo-run", "--task", "grade-amy",
            "--now", "2026-12-05T13:00:00Z"]
    done = _run_cli(base + ["--input",
                            str(EXAMPLES / "input-pass.json")])
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["status"] == "verified-success"
    done = _run_cli(base + ["--input",
                            str(EXAMPLES / "input-fail.json")])
    assert done.returncode == 1, done.stderr
    assert json.loads(done.stdout)["status"] == "verified-failure"
    done = _run_cli(["verify", "version"])
    assert done.returncode == 0, done.stderr


def test_cli_receipt_and_replay(tmp_path):
    from benchmarks import receipts as receipts_module

    receipt = receipts_module.build_receipt(
        task_id="w", run_id="r", claim="w run: ok", status="succeeded",
        verdict="verified-success", error_type=None, error=None,
        contract="pypi", contract_version=1, checks=[],
        all_satisfied=True, evidence_root="abc",
        evidence_digests={}, policy_decisions=[],
        started_at="2026-12-05T12:00:00Z",
        completed_at="2026-12-05T12:01:00Z", origin="local")
    path = tmp_path / "r.receipt.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    done = _run_cli(["receipt", "show", str(path)])
    assert done.returncode == 0, done.stderr
    # Unsigned: explicitly reported, never implied valid.
    done = _run_cli(["receipt", "verify", str(path)])
    assert done.returncode == 1, done.stderr
    assert "unsigned" in done.stdout.lower()


def test_cli_openapi_matches_committed_file():
    done = _run_cli(["openapi"])
    assert done.returncode == 0, done.stderr
    live = json.loads(done.stdout)
    committed = json.loads(
        (ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
    assert live == committed


def test_cli_usage_errors_exit_2():
    done = _run_cli(["run", "--workflow", "x"])
    assert done.returncode == 2
    done = _run_cli(["nope"])
    assert done.returncode == 2


# -- OpenAPI shape -----------------------------------------------------


def test_openapi_refs_resolve_and_cover_routes():
    import re

    spec = openapi_module.spec()
    assert spec["openapi"] == "3.0.3"
    refs = set(re.findall(r"#/components/schemas/(\w+)",
                          json.dumps(spec)))
    assert refs <= set(spec["components"]["schemas"])
    assert not refs - set(spec["components"]["schemas"])
    for path in ("/health", "/openapi.json", "/executions",
                 "/executions/{id}", "/executions/{id}/events",
                 "/executions/{id}/graph",
                 "/executions/{id}/compare",
                 "/executions/{id}/export", "/approvals",
                 "/approvals/{id}/approve", "/studio/workflows"):
        assert path in spec["paths"], path


# -- SDK ---------------------------------------------------------------


def test_sdk_refuses_non_loopback():
    with pytest.raises(ChimeraError, match="loopback"):
        Client("https://example.com")
    Client("https://example.com", allow_remote=True)


def test_sdk_models_parse_and_fail_closed():
    record = Execution.from_dict({
        "id": "r", "workflow_id": "w", "driver": "chimera",
        "status": "succeeded", "verdict": "verified-success",
        "checks": [{"check_id": "S1", "satisfied": 1}],
        "failure": {"stage": "evidence", "undecided": ["S2"]}})
    assert record.terminal is True
    assert record.checks[0].satisfied is True
    assert record.failure is not None
    assert record.failure.undecided == ["S2"]
    live = Execution.from_dict({"status": "running"})
    assert live.terminal is False
    assert live.checks == []
    assert Event.from_dict(None).kind == "?"
    assert Execution.from_dict(None).terminal is True
    # Truthy non-bools abstain instead of misreading as True (m10).
    from chimera.sdk import Check

    assert Check.from_dict({"satisfied": "false"}).satisfied is None
    assert Check.from_dict({"satisfied": "0"}).satisfied is None
    assert Check.from_dict({"satisfied": 2}).satisfied is None
    assert Check.from_dict({"satisfied": 0}).satisfied is False


def test_sdk_quotes_ids_and_queries():
    # M4-G01/B7: hostile ids must not escape their route; query
    # values must be encoded. No server needed: capture _call paths.
    seen = []
    client = Client("http://127.0.0.1:8130")
    client._call = lambda method, path, body=None: seen.append(
        (method, path)) or {"execution": {"status": "succeeded"}}
    try:
        client.get("a/b?x=1")
    except Exception:  # noqa: BLE001 — from_dict may reject the stub
        pass
    assert seen[-1][1].startswith("/executions/a%2Fb%3Fx%3D1")
    client.claims(status="a&b=1")
    assert seen[-1][1] == "/lab/claims?status=a%26b%3D1"
    assert client.artifact_url("i/d", "shot") == (
        "http://127.0.0.1:8130/api/workbench/executions/i%2Fd"
        "/artifact?kind=shot")


def test_sdk_submit_request_shape():
    from chimera.sdk import SubmitRequest

    body = SubmitRequest(workflow_id="w", driver="d",
                         params={"a": "b"}).to_dict()
    assert body == {"workflow_id": "w", "driver": "d",
                    "params": {"a": "b"}}
    body = SubmitRequest(workflow_id="w", driver="d",
                         profile="me",
                         confirm_profile=True).to_dict()
    assert body["confirm_profile"] is True


def test_cli_main_returns_int_not_raises():
    assert cli_module.main(["nope"]) == 2
    assert cli_module.main(["policy", "check", "--action", "x",
                            "--scope-json", "1"]) == 2


# -- clean wheel install (slow; the G11 gate) ---------------------------


def _venv_python(venv: Path) -> Path:
    if os.name == "nt":
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def test_clean_wheel_install_run_verify_inspect(tmp_path):
    """Fresh venv + wheel, no source tree: install, run, verify, inspect.

    Uses only documented commands. Real Chromium drives the demo
    task (no mocks, no credentials).
    """
    dist = tmp_path / "dist"
    venv = tmp_path / "venv"
    make = subprocess.run(
        [sys.executable, "-m", "venv", str(venv)],
        capture_output=True, text=True, timeout=180)
    assert make.returncode == 0, make.stderr
    vpy = _venv_python(venv)
    # Fresh environments build with current tooling (PEP 621 needs
    # setuptools>=61; the checkout's own env predates it).
    tools = subprocess.run(
        [str(vpy), "-m", "pip", "install", "--quiet", "--upgrade",
         "pip", "setuptools", "wheel"],
        capture_output=True, text=True, timeout=600)
    assert tools.returncode == 0, tools.stderr
    build = subprocess.run(
        [str(vpy), "-m", "pip", "wheel", ".", "--no-deps",
         "-w", str(dist)],
        capture_output=True, text=True, timeout=300, cwd=str(ROOT))
    assert build.returncode == 0, build.stderr
    wheels = sorted(dist.glob("chimera-*.whl"))
    assert len(wheels) == 1, [w.name for w in dist.iterdir()]
    install = subprocess.run(
        [str(vpy), "-m", "pip", "install", "--quiet", str(wheels[0])],
        capture_output=True, text=True, timeout=600)
    assert install.returncode == 0, install.stderr
    chimera = [str(vpy), "-m", "chimera"]
    env = {"PATH": os.environ.get("PATH", ""),
           "HOME": os.environ.get("HOME", ""),
           "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
           "TMPDIR": os.environ.get("TMPDIR", ""),
           "TEMP": os.environ.get("TEMP", ""),
           "USER": os.environ.get("USER", "")}
    # The venv's own Playwright fetches its matching browser build
    # (documented UX: README/QUICKSTART/CLI.md all prescribe
    # `playwright install chromium`). Free-riding on the outer
    # environment's browser breaks when versions drift (CI 3.11/
    # 3.12 legs: headless-shell build missing from the cache).
    browsers = subprocess.run(
        [str(vpy), "-m", "playwright", "install", "chromium"],
        capture_output=True, text=True, timeout=600,
        cwd=str(tmp_path),
        env={k: v for k, v in env.items() if v})
    assert browsers.returncode == 0, browsers.stderr

    def run(*argv, **kwargs):
        return subprocess.run(
            chimera + list(argv), capture_output=True, text=True,
            timeout=kwargs.pop("timeout", 120), cwd=str(tmp_path),
            env={k: v for k, v in env.items() if v}, **kwargs)

    # Install: all thirteen packages import with their shipped data.
    probe = subprocess.run(
        [str(vpy), "-c",
         "import adapters, arena, benchmarks, chimera, guard, lab, "
         "mcp, nexus, recovery, sandbox, tools, veritas, workbench; "
         "from importlib import resources; "
         "assert (resources.files('benchmarks') / 'manifests' / "
         "'dev-v1.json').is_file(); "
         "assert (resources.files('veritas') / 'examples' / "
         "'quiz-grade' / 'contract.json').is_file(); "
         "assert (resources.files('workbench') / 'web' / "
         "'index.html').is_file(); "
         "assert (resources.files('arena') / 'fixtures' / "
         "'form-create.html').is_file(); "
         "assert (resources.files('lab') / 'seed_claims.json').is_file(); "
         "assert (resources.files('lab') / 'data' / 'experiments' / "
         "'verifier-accuracy-v1' / 'analyze.py').is_file(); "
         "print('imports+data ok')"],
        capture_output=True, text=True, timeout=120, cwd=str(tmp_path),
        env={k: v for k, v in env.items() if v})
    assert probe.returncode == 0, probe.stderr
    assert "imports+data ok" in probe.stdout

    # Installed lab: a seed claim verifies clean against the
    # shipped evidence mirror (no source checkout present).
    installed = subprocess.run(
        [str(vpy), "-c",
         "import json, tempfile; "
         "from pathlib import Path; "
         "from importlib import resources; "
         "from lab.ledger import validate_claim; "
         "from lab import checks as checks_module; "
         "seeds = json.loads((resources.files('lab') / "
         "'seed_claims.json').read_text()); "
         "claim = [validate_claim(r) for r in seeds "
         "if r['id'] == 'va-precision-rerun'][0]; "
         "root = Path(tempfile.mkdtemp()); "
         "findings = checks_module.verify_claim(claim, root); "
         "assert findings == [], findings; "
         "print('installed-verify ok')"],
        capture_output=True, text=True, timeout=180, cwd=str(tmp_path),
        env={k: v for k, v in env.items() if v})
    assert installed.returncode == 0, installed.stderr
    assert "installed-verify ok" in installed.stdout

    done = run("doctor")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["packages"]["workbench"] is True
    # The console script (not just `python -m`) is on PATH.
    script = (venv / "Scripts" / "chimera.exe" if os.name == "nt"
              else venv / "bin" / "chimera")
    assert script.is_file()
    done = subprocess.run(
        [str(script), "benchmark", "--list"], capture_output=True,
        text=True, timeout=120, cwd=str(tmp_path),
        env={k: v for k, v in env.items() if v})
    assert done.returncode == 0, done.stderr
    assert "pypi" in done.stdout

    # Verify: the shipped Veritas example, pure offline.
    find = subprocess.run(
        [str(vpy), "-c",
         "from importlib import resources; "
         "print(resources.files('veritas') / 'examples' / "
         "'quiz-grade')"],
        capture_output=True, text=True, timeout=60, cwd=str(tmp_path),
        env={k: v for k, v in env.items() if v})
    assert find.returncode == 0, find.stderr
    ex = find.stdout.strip()
    done = run("verify", "--contract", f"{ex}/contract.json",
               "--observations", f"{ex}/observations-pass.json",
               "--input", f"{ex}/input-pass.json",
               "--run", "demo-run", "--task", "grade-amy",
               "--now", "2026-12-05T13:00:00Z")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["status"] == "verified-success"

    # Policy + benchmark + spec: deterministic, credential-free.
    done = run("policy", "check", "--action", "run.local",
               "--scope-json", "{}")
    assert done.returncode == 0, done.stderr
    done = run("benchmark", "--validate", "dev")
    assert done.returncode == 0, done.stderr
    done = run("openapi")
    assert done.returncode == 0, done.stderr
    assert "/executions/{id}/graph" in done.stdout

    # Execute + inspect: serve, run the demo task for real, inspect.
    port = 8130
    server = subprocess.Popen(
        chimera + ["serve", "--port", str(port), "--root",
                   str(tmp_path / "state"), "--no-import"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        cwd=str(tmp_path),
        env={k: v for k, v in env.items() if v})
    try:
        import time
        import urllib.request

        deadline = time.monotonic() + 60
        while True:
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/api/workbench/"
                        f"health", timeout=5) as res:
                    assert res.status == 200
                    break
            except OSError:
                assert server.poll() is None, \
                    (server.stdout or "").read() if server.stdout \
                    else "serve died"
                assert time.monotonic() < deadline, "serve never came up"
                time.sleep(0.5)
        # Installed UI serves; research extras honestly 404.
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/workbench/web/",
                timeout=10) as res:
            assert res.status == 200
        try:
            urllib.request.urlopen(
                f"http://127.0.0.1:{port}/research/js/viz/"
                f"convergence.js", timeout=10)
            research = 200
        except urllib.error.HTTPError as exc:
            research = exc.code
        assert research == 404
        done = run("run", "--server", f"http://127.0.0.1:{port}",
                   "--workflow", "create-project", "--driver",
                   "chimera", "--param", "project_name=WheelWidget",
                   "--param", "scenario=normal", "--timeout", "240",
                   timeout=280)
        assert done.returncode == 0, done.stderr + done.stdout
        result = json.loads(done.stdout)
        assert result["verdict"] == "verified-success"
        done = run("inspect", result["id"], "--server",
                   f"http://127.0.0.1:{port}", "--format", "json")
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout)["execution"]["verdict"] == \
            "verified-success"
        # G13 slice smoke: the flagship claim demo runs installed.
        # (pytest is a test-only addition to this venv, like the
        # venv itself; git comes from the system.)
        need = subprocess.run(
            [str(vpy), "-m", "pip", "install", "--quiet", "pytest"],
            capture_output=True, text=True, timeout=600)
        assert need.returncode == 0, need.stderr
        done = run("codecheck", "--demo", timeout=280)
        assert done.returncode == 0, done.stderr + done.stdout
        assert done.stdout.count("[ok]") == 7
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
