"""G12: coding-agent claim verification — true/false/stale claims.

A synthetic git repo (buggy base, fix, regression) backs every
scenario: the true claim passes, missing commits, uncovered paths,
failing behavior, stale CI, and missing reviews fail — each on the
exact condition, with change-existence judged separately from
behavior. Execution tests need a harness interpreter (pytest
importable outside user-site); otherwise they skip loudly.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools import sandbox as sandbox_module
from veritas import codecheck as codecheck_module

def _harness_ok():
    try:
        codecheck_module._preflight_pretest()
    except Exception:
        return False
    return True


needs_harness = pytest.mark.skipif(
    not _harness_ok(),
    reason="this interpreter cannot run the isolated test harness "
           "(needs pytest outside user-site)")


@pytest.fixture()
def demo(tmp_path):
    info = codecheck_module.build_demo_repo(tmp_path)
    yield info
    subprocess.run(["git", "-C", info["repo"], "worktree", "prune"],
                   capture_output=True, timeout=60, check=False)


def _status_of(checks, check_id):
    for check in checks:
        if check["check_id"] == check_id:
            return check["satisfied"]
    raise AssertionError(f"no check {check_id}")


# -- true and false claims ----------------------------------------------


@needs_harness
def test_true_claim_passes_with_receipt(demo, tmp_path):
    claim = codecheck_module.demo_claim(demo["fix"])
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path)
    assert result["status"] == "verified-success"
    assert result["all_satisfied"] is True
    assert _status_of(result["checks"], "tests-pass") is True
    assert result["test_record"]["exit_code"] == 0
    assert result["test_record"]["sha"] == demo["fix"]
    # Disposable means disposable: the worktree is gone.
    assert result["worktree"] is not None
    assert not os.path.exists(result["worktree"])
    listed = subprocess.run(
        ["git", "-C", demo["repo"], "worktree", "list"],
        capture_output=True, text=True, timeout=60, check=False)
    assert result["worktree"] not in listed.stdout
    assert len(listed.stdout.splitlines()) == 1
    receipt = codecheck_module.build_result_receipt(result)
    assert receipt["verification"]["verdict"] == "verified-success"
    assert len(receipt["verification"]["checks"]) == len(result["checks"])
    for check in receipt["verification"]["checks"]:
        assert check["satisfied"] is True
        assert "[evidence:" in check["detail"]
    assert demo["fix"][:12] in receipt["claim"]


@needs_harness
def test_missing_commit_fails_on_existence(demo, tmp_path):
    claim = codecheck_module.demo_claim("0" * 40)
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path)
    assert result["status"] == "verified-failure"
    assert _status_of(result["checks"], "commit-exists") is False
    assert result["test_record"]["sha"] is None


@needs_harness
def test_uncovered_path_fails_only_that_condition(demo, tmp_path):
    claim = codecheck_module.demo_claim(
        demo["fix"], expected_paths=["calc.py", "never-touched.py"])
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path)
    assert result["status"] == "verified-failure"
    assert _status_of(result["checks"], "path-changed-0") is True
    assert _status_of(result["checks"], "path-changed-1") is False
    assert _status_of(result["checks"], "tests-pass") is True


@needs_harness
def test_regression_separates_existence_from_behavior(demo, tmp_path):
    """The change exists AND the behavior is wrong: judged apart."""
    claim = codecheck_module.demo_claim(demo["regression"])
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path)
    assert result["status"] == "verified-failure"
    assert _status_of(result["checks"], "path-changed-0") is True
    assert _status_of(result["checks"], "tests-pass") is False
    assert result["test_record"]["exit_code"] != 0


@needs_harness
def test_missing_test_file_skips_execution_honestly(demo, tmp_path):
    claim = codecheck_module.demo_claim(
        demo["fix"], test_file="tests/test_nope.py")
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path)
    assert result["status"] == "verified-failure"
    assert _status_of(result["checks"], "test-file-present") is False
    assert "exit_code" not in result["test_record"]
    assert _status_of(result["checks"], "tests-pass") is None
    assert result["worktree"] is None


@needs_harness
def test_timed_out_run_abstains_on_behavior(demo, tmp_path):
    """A wedged test run is missing evidence, not failed code."""
    claim = codecheck_module.demo_claim(
        demo["fix"], test_file="tests/test_slow.py")
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path, timeout=5)
    assert result["status"] == "unavailable"
    assert result["test_record"]["timed_out"] is True
    assert "exit_code" not in result["test_record"]
    assert _status_of(result["checks"], "tests-pass") is None
    assert _status_of(result["checks"], "tests-bound-to-sha") is True
    assert _status_of(result["checks"], "path-changed-0") is True


# -- CI binding: staleness detector, never behavioral proof -------------


@needs_harness
def test_fresh_green_ci_passes(demo, tmp_path):
    claim = codecheck_module.demo_claim(demo["fix"], ci={
        "sha": demo["fix"], "conclusion": "success",
        "url": "https://ci.example/jobs/9"})
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path)
    assert result["status"] == "verified-success"
    assert _status_of(result["checks"], "ci-green") is True


@needs_harness
def test_stale_ci_fails_on_binding(demo, tmp_path):
    claim = codecheck_module.demo_claim(demo["fix"], ci={
        "sha": demo["base"], "conclusion": "success",
        "url": "https://ci.example/jobs/1"})
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path)
    assert result["status"] == "verified-failure"
    assert _status_of(result["checks"], "ci-bound-to-sha") is False


@needs_harness
def test_green_ci_never_saves_failing_tests(demo, tmp_path):
    """Unrelated green CI plus red behavior: behavior decides."""
    claim = codecheck_module.demo_claim(demo["regression"], ci={
        "sha": demo["regression"], "conclusion": "success",
        "url": "https://ci.example/jobs/2"})
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path)
    assert result["status"] == "verified-failure"
    assert _status_of(result["checks"], "ci-green") is True
    assert _status_of(result["checks"], "tests-pass") is False


# -- owner approvals -----------------------------------------------------


@needs_harness
def test_review_required_and_attested(demo, tmp_path):
    claim = codecheck_module.demo_claim(
        demo["fix"], require_review=True, reviewer="owner")
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path,
        approvals={demo["fix"]: "owner"})
    assert result["status"] == "verified-success"
    assert _status_of(result["checks"], "review-approved") is True


@needs_harness
def test_review_required_but_missing(demo, tmp_path):
    claim = codecheck_module.demo_claim(
        demo["fix"], require_review=True, reviewer="owner")
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path,
        approvals={demo["base"]: "owner"})
    assert result["status"] == "verified-failure"
    assert _status_of(result["checks"], "review-approved") is False


# -- hostile claims never execute ----------------------------------------


def test_claim_validation_refuses_hostile_shapes():
    good = codecheck_module.demo_claim("a" * 40)
    assert codecheck_module.validate_claim(dict(good))["sha"] == "a" * 40
    bad_shapes = [
        {**good, "sha": "abc123"},
        {**good, "sha": "HEAD"},
        {**good, "sha": "a" * 39 + "g"},
        {**good, "expected_paths": []},
        {**good, "expected_paths": ["../escape.py"]},
        {**good, "expected_paths": ["/etc/passwd"]},
        {**good, "test_file": "../run.sh"},
        {**good, "test_file": "/tmp/x.py"},
        {**good, "test_file": "tests/a.py; rm -rf /"},
        {**good, "test_file": "tests/not-python.txt"},
        {**good, "test_file": "--ignore=tests/x.py"},
        {**good, "test_file": "-x.py"},
        {**good, "test_file": "tests/a:b.py"},
        {**good, "test_file": "tests/a\x00b.py"},
        {**good, "test_file": "tests/a\nb.py"},
        {**good, "test_file": "t/" + "x" * 600 + ".py"},
        {**good, "expected_paths": ["-e.py"]},
        {**good, "ci": {"sha": "a" * 40, "conclusion": "x" * 200}},
        {**good, "require_review": True, "reviewer": "y" * 200},
        {**good, "test_command": "pytest-file --evil"},
        {**good, "test_command": "bash"},
        {**good, "bogus": 1},
        {**good, "ci": {"sha": "a" * 40}},
        {**good, "ci": {"sha": "short", "conclusion": "success"}},
        {**good, "require_review": True},
        {**good, "reviewer": "x"},
        "not-an-object",
        None,
    ]
    for bad in bad_shapes:
        with pytest.raises(codecheck_module.ClaimError):
            codecheck_module.validate_claim(bad)


def test_unapproved_command_never_runs(tmp_path):
    with pytest.raises(codecheck_module.ClaimError):
        codecheck_module.run_approved(
            "bash", "tests/test_calc.py", str(tmp_path))


@pytest.mark.parametrize("hostile",
                         ["--version", "-V", "-pevilplug",
                          "--ignore=.", "-q"])
def test_option_boundary_refuses_dash_arg_before_execution(
        tmp_path, hostile):
    """Hostile test_file never reaches argv (B2, pytest-9-proof).

    pytest honors `-p<mod>` (both versions) and `--version` (v9)
    even past `--`, so separator-only defense is insufficient:
    run_approved re-validates and refuses leading-dash values
    before any subprocess exists. Needs no harness: refusal
    precedes worktree use.
    """
    with pytest.raises(codecheck_module.ClaimError,
                       match="must not start with"):
        codecheck_module.run_approved(
            "pytest-file", hostile, str(tmp_path))


def test_option_boundary_keeps_separator_before_path(
        tmp_path, monkeypatch):
    """Belt-and-braces `--` still precedes the path in argv."""
    seen = {}

    def fake_run_isolated(argv, workdir, timeout):
        seen["argv"] = list(argv)
        return {"exit_code": 0, "timed_out": False,
                "elapsed_s": 0.0, "sandbox": "none(test)",
                "truncated": False, "log_sha256": "x",
                "log_tail": ""}

    monkeypatch.setattr(sandbox_module, "run_isolated",
                        fake_run_isolated)
    codecheck_module.run_approved(
        "pytest-file", "tests/test_calc.py", str(tmp_path))
    argv = seen["argv"]
    assert argv[-2:] == ["--", "tests/test_calc.py"]


@pytest.mark.parametrize("flag", ["--rootdir=/", "--co", "-q",
                                  "--ignore=."])
def test_dangerous_flags_past_separator_never_execute(
        tmp_path, flag):
    """Installed pytest parses hostile flags as paths (exit 4).

    Version-agnostic: holds on pytest 8 and pytest 9 (verified
    8.4.2 and 9.2.0 for this set).
    """
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, "-m", "pytest", "--", flag],
        capture_output=True, text=True, timeout=120,
        cwd=str(tmp_path))
    assert done.returncode == 4, (flag, done.stdout, done.stderr)
    assert f"not found: {flag}" in done.stdout + done.stderr


def test_plugin_flag_past_separator_executes_upstream(tmp_path):
    """Documents WHY the execution boundary refuses dash args.

    Proven on pytest 8.4.2 and 9.2.0: `-p<mod>` past `--` IMPORTS
    the module (plugin pre-scan ignores the separator) even though
    the run then exits 4 on the path error. The `--` separator
    therefore cannot carry the injection guarantee alone — which
    is why run_approved refuses leading-dash values outright.
    """
    import subprocess
    import sys

    plugdir = tmp_path / "pluglib"
    (plugdir / "evilplug").mkdir(parents=True)
    (plugdir / "evilplug" / "__init__.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(tmp_path / 'UPSTREAM_PWNED')!r}).touch()\n")
    workdir = tmp_path / "work"
    workdir.mkdir()
    env = dict(subprocess.os.environ)
    env["PYTHONPATH"] = str(plugdir) + (
        ":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "--", "-pevilplug"],
        capture_output=True, text=True, timeout=120,
        cwd=str(workdir), env=env)
    # Exit 4 on the path error AND the import executed: both true.
    assert done.returncode == 4, (done.stdout, done.stderr)
    assert (tmp_path / "UPSTREAM_PWNED").exists()


@needs_harness
def test_preflight_ignores_planted_tmp_modules():
    """cwd-poisoned /tmp cannot inject into the harness check (M1)."""
    import tempfile

    planted = Path(tempfile.gettempdir()) / "pytest.py"
    shadowed = planted.exists()
    if not shadowed:
        planted.write_text(
            "raise SystemExit('planted pytest executed')",
            encoding="utf-8")
    try:
        codecheck_module._preflight_pretest()
    finally:
        if not shadowed:
            planted.unlink(missing_ok=True)


# -- isolation -----------------------------------------------------------


def test_clean_env_drops_credentials_and_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/ssh")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "s3cret")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:9")
    monkeypatch.setenv("HOME", "/Users/someone")
    env = sandbox_module.clean_env(str(tmp_path))
    blob = json.dumps(env)
    for secret in ("/tmp/ssh", "s3cret", "tok", "proxy",
                   "/Users/someone"):
        assert secret not in blob
    assert env["HOME"].startswith(str(tmp_path))
    assert env["TMPDIR"].startswith(str(tmp_path))
    assert env["PYTHONNOUSERSITE"] == "1"
    assert env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"
    assert "PYTHONPATH" not in env


def test_sandbox_label_is_honest():
    import shutil

    prefix, label = sandbox_module.sandbox_prefix()
    if sandbox_module._sandbox_labels()[0] == "sandbox-exec":
        assert label == "sandbox-exec(net)"
        assert prefix[:1] == ["sandbox-exec"]
    elif sandbox_module._sandbox_labels()[0] == "unshare":
        assert label == "unshare(netns)"
    else:
        assert shutil.which("sandbox-exec") is None
        assert label.startswith("none(")
        assert prefix == []


def test_sandbox_prefix_is_verified_by_negative_control():
    """The probe demands a FAILED loopback connect, not just runnability."""
    import shutil

    if shutil.which("sandbox-exec") is None \
            and shutil.which("unshare") is None:
        pytest.skip("no OS sandbox to verify")
    mechanism, label = sandbox_module._sandbox_labels()
    assert mechanism in ("sandbox-exec", "unshare"), label


@needs_harness
def test_run_record_names_its_mechanism(demo, tmp_path):
    claim = codecheck_module.demo_claim(demo["fix"])
    result = codecheck_module.verify_claim(
        demo["repo"], claim, worktree_parent=tmp_path)
    mechanism, _ = sandbox_module._sandbox_labels()
    want = {"sandbox-exec": "sandbox-exec(net+fs)",
            "unshare": "unshare(netns)"}.get(mechanism)
    assert want is not None
    assert result["test_record"]["sandbox"] == want


@needs_harness
def test_require_sandbox_refuses_without_mechanism(
        demo, tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox_module, "_sandbox_cache",
                        (None, "none(test)"))
    claim = codecheck_module.demo_claim(demo["fix"])
    with pytest.raises(codecheck_module.ClaimError,
                       match="refusing to execute"):
        codecheck_module.verify_claim(
            demo["repo"], claim, worktree_parent=tmp_path,
            require_sandbox=True)


# -- CLI -----------------------------------------------------------------


@needs_harness
def test_cli_demo_runs_all_four_scenarios():
    done = subprocess.run(
        [sys.executable, "-m", "veritas.codecheck", "--demo"],
        capture_output=True, text=True, timeout=300,
        cwd=str(Path(__file__).resolve().parent.parent))
    assert done.returncode == 0, done.stderr
    assert done.stdout.count("[ok]") == 4


@needs_harness
def test_cli_repo_claim_exits_and_writes_receipt(demo, tmp_path):
    claim_path = tmp_path / "claim.json"
    claim_path.write_text(
        json.dumps(codecheck_module.demo_claim(demo["fix"])),
        encoding="utf-8")
    receipt_path = tmp_path / "r.receipt.json"
    done = subprocess.run(
        [sys.executable, "-m", "veritas.codecheck",
         "--repo", demo["repo"], "--claim", str(claim_path),
         "--receipt-out", str(receipt_path)],
        capture_output=True, text=True, timeout=300,
        cwd=str(Path(__file__).resolve().parent.parent))
    assert done.returncode == 0, done.stderr
    summary = json.loads(done.stdout)
    assert summary["status"] == "verified-success"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["verification"]["verdict"] == "verified-success"
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(
        json.dumps(codecheck_module.demo_claim("0" * 40)),
        encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-m", "veritas.codecheck",
         "--repo", demo["repo"], "--claim", str(bad_path)],
        capture_output=True, text=True, timeout=300,
        cwd=str(Path(__file__).resolve().parent.parent))
    assert done.returncode == 1, done.stderr


def test_cli_usage_and_broken_claim_exit_2_and_3(tmp_path):
    root = str(Path(__file__).resolve().parent.parent)
    done = subprocess.run(
        [sys.executable, "-m", "veritas.codecheck"],
        capture_output=True, text=True, timeout=60, cwd=root)
    assert done.returncode == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-m", "veritas.codecheck",
         "--repo", str(tmp_path), "--claim", str(bad)],
        capture_output=True, text=True, timeout=60, cwd=root)
    assert done.returncode == 3
