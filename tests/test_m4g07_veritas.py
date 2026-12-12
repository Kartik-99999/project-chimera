"""M4-G07: Veritas semantic validation battery.

Part 1 — contract audit matrix: EVERY registered benchmark
contract proves the framework semantics (absent evidence,
wrong run, stale evidence, hostile shapes, forged satisfied
flags, unknown contracts) instead of trusting per-adapter
unit tests alone. Part 2 — keyless codecheck demo: the full
seven-scenario matrix (true claim, false test claim, wrong
SHA, stale CI, missing evidence, denied tool, harness failure)
verified via the installed CLI (exit codes + receipts) and the
SDK (server mode). No network credentials, no host execution
outside the sandbox.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from benchmarks import contracts as contracts_module
# ruff: noqa: F811 — `server` is the imported live-server fixture.
from tests.test_workbench_server import server  # noqa: F401
from tests.test_g12_codecheck import needs_harness
from veritas import codecheck as codecheck_module

REPO_ROOT = str(Path(__file__).resolve().parent.parent)

NAMES = sorted(contracts_module.default_registry())

# Minimal valid `expected` per contract: the forged/hostile
# snapshots must reach the JUDGE (past expected-validation),
# or those tests pass vacuously on the ContractError escape.
EXPECTED = {
    "bbc": {"section": "news"},
    "crates": {"crate": "serde"},
    "github": {"username": "octocat"},
    "pypi": {"package": "requests"},
    "sauce": {"items": [], "sort": "none"},
    "sauce-stress": {"added": []},
    "weather": {"city": "london"},
    "wikt": {"word": "test"},
}


def _judge(name, snapshot, stages, expected, **kw):
    return contracts_module.judge_contract(
        name, snapshot, stages, expected, **kw)


# -- Part 1: contract audit matrix ------------------------------------


def test_matrix_all_contracts_registered():
    assert len(NAMES) == 16
    assert set(NAMES) == {
        "amazon", "arxiv", "bbc", "crates", "flipkart",
        "github", "gsearch", "pypi", "sauce", "sauce-stress",
        "so", "steam", "studio", "weather", "wiki", "wikt"}


@pytest.mark.parametrize("name", NAMES)
def test_matrix_absent_evidence_abstains(name):
    result = _judge(name, None, [], {})
    assert result.status == "unavailable"
    assert result.all_satisfied is None
    assert result.unavailable_reason


@pytest.mark.parametrize("name", NAMES)
def test_matrix_wrong_run_abstains(name):
    result = _judge(
        name, {"run_id": "someone-else", "captured_at": None},
        [], {}, run_id="mine")
    assert result.status == "unavailable"
    assert "someone-else" in result.unavailable_reason


@pytest.mark.parametrize("name", NAMES)
def test_matrix_stale_evidence_abstains(name):
    result = _judge(
        name, {"captured_at": "2020-01-01T00:00:00Z"},
        [], {}, run_started="2026-01-01T00:00:00Z")
    assert result.status == "unavailable"
    assert "stale" in result.unavailable_reason


@pytest.mark.parametrize("name", NAMES)
def test_matrix_hostile_shapes_fail_loud(name):
    # Non-list stages: contract misuse, always ContractError.
    with pytest.raises(contracts_module.ContractError):
        _judge(name, {}, {"not": "a list"}, {})
    # Non-mapping expected: same.
    with pytest.raises(contracts_module.ContractError):
        _judge(name, {}, [], ["not", "a", "mapping"])
    # Hostile snapshot values: either a typed ContractError
    # (judge crashed — loud, never quiet) or a verdict that is
    # NOT satisfied. Never a traceback, never a false pass.
    # Valid `expected`: the hostile snapshot must reach the
    # judge, not die in expected-validation — so a ContractError
    # here must blame the hostile evidence, never `expected`.
    try:
        result = _judge(
            name, {"run_id": None, "captured_at": object(),
                   "nested": {"deep": [object()]}},
            [{"stage": object()}], dict(EXPECTED.get(name, {})))
    except contracts_module.ContractError as exc:
        assert "expected[" not in str(exc), str(exc)
        return
    assert result.status in ("verified", "unavailable")
    assert result.all_satisfied is not True


@pytest.mark.parametrize("name", NAMES)
def test_matrix_forged_satisfied_flags_never_win(name):
    # A snapshot claiming satisfaction with no domain evidence
    # must not judge satisfied: flags are never ground truth.
    # Valid `expected` forces the forged snapshot through the
    # real judge (no ContractError escape allowed here at all).
    forged: dict = {"satisfied": True, "all_satisfied": True,
                    "verdict": "verified-success",
                    "checks": [{"check_id": "x",
                                "satisfied": True}]}
    result = _judge(name, forged, [], dict(EXPECTED.get(name, {})))
    assert result.status in ("verified", "unavailable")
    assert result.all_satisfied is not True, name


def test_matrix_unknown_contract_rejected():
    with pytest.raises(contracts_module.ContractError,
                       match="unknown verification contract"):
        _judge("no-such-contract", None, [], {})


# -- Part 1b: cross-adapter witness binding ---------------------------


def _browser_contract():
    return {
        "name": "demo", "version": 1,
        "input": {"want": {"type": "str", "required": True}},
        "witnesses": [{"key": "page", "kind": "browser",
                       "target": "page"}],
        "predicates": [
            {"id": "title", "op": "eq", "witness": "page",
             "path": "title", "value": {"input": "want"}},
        ],
        "evidence": {},
    }


def _observation(kind, payload, **over):
    base = {"id": "o1", "kind": kind, "target": "page",
            "task": "task", "run_id": "r",
            "captured_at": "2026-12-12T12:00:00Z",
            "producer": f"veritas-{kind}/1", "observed": True,
            "payload": payload}
    base.update(over)
    return base


@pytest.mark.parametrize("kind", ["fs", "db", "git", "http"])
def test_cross_adapter_wrong_kind_never_binds(kind):
    from veritas import contracts as veritas_contracts

    verdict = veritas_contracts.judge(
        _browser_contract(),
        [_observation(kind, {"title": "Hi"})],
        {"want": "Hi"}, run_id="r", task="task")
    assert verdict.status == "unavailable"
    assert verdict.all_satisfied is None


def test_cross_adapter_irrelevant_extra_ignored():
    from veritas import contracts as veritas_contracts

    verdict = veritas_contracts.judge(
        _browser_contract(),
        [_observation("browser", {"title": "Hi"}),
         _observation("db", {"rows": [[1]]}, id="o2",
                      target="other.db")],
        {"want": "Hi"}, run_id="r", task="task")
    assert verdict.status == "verified-success"


def test_cross_adapter_conflicting_duplicates_latest_wins():
    from veritas import contracts as veritas_contracts

    verdict = veritas_contracts.judge(
        _browser_contract(),
        [_observation("browser", {"title": "Bye"}),
         _observation("browser", {"title": "Hi"}, id="o2")],
        {"want": "Hi"}, run_id="r", task="task")
    assert verdict.status == "verified-success"
    verdict = veritas_contracts.judge(
        _browser_contract(),
        [_observation("browser", {"title": "Hi"}),
         _observation("browser", {"title": "Bye"}, id="o2")],
        {"want": "Hi"}, run_id="r", task="task")
    assert verdict.status == "verified-failure"


# -- Part 2: keyless codecheck demo via CLI + SDK ----------------------


@pytest.fixture()
def demo(tmp_path):
    info = codecheck_module.build_demo_repo(tmp_path)
    yield info
    subprocess.run(["git", "-C", info["repo"], "worktree",
                    "prune"],
                   capture_output=True, timeout=60, check=False)


def _chimera(*args, timeout=300):
    return subprocess.run(
        [sys.executable, "-m", "chimera.cli", *args],
        capture_output=True, text=True, timeout=timeout,
        cwd=REPO_ROOT)


@needs_harness
def test_demo_cli_all_seven_scenarios():
    done = _chimera("codecheck", "--demo")
    assert done.returncode == 0, done.stderr
    assert "all seven scenarios behaved as specified" in \
        done.stdout
    assert done.stdout.count("[ok]") == 7
    assert "MISMATCH" not in done.stdout


def test_demo_cli_wrong_sha_exit_code_and_summary(demo, tmp_path):
    claim_path = tmp_path / "claim.json"
    claim_path.write_text(json.dumps(codecheck_module.demo_claim(
        "0" * 40)))
    done = _chimera("codecheck", "--repo", demo["repo"],
                    "--claim", str(claim_path),
                    "--worktree-parent", str(tmp_path))
    assert done.returncode == 1, done.stderr
    summary = json.loads(done.stdout)
    assert summary["status"] == "verified-failure"


@needs_harness
def test_demo_cli_denied_tool_and_receipt_out(demo, tmp_path):
    claim_path = tmp_path / "claim.json"
    claim_path.write_text(json.dumps({
        "sha": demo["fix"], "expected_paths": ["calc.py"],
        "test_file": "tests/test_calc.py",
        "test_command": "bash"}))
    done = _chimera("codecheck", "--repo", demo["repo"],
                    "--claim", str(claim_path))
    assert done.returncode == 3, done.stdout
    assert "must be one of" in done.stderr
    # The true claim writes a receipt whose verdict matches the
    # exit code (0) and the judged status.
    good_path = tmp_path / "good.json"
    good_path.write_text(json.dumps(codecheck_module.demo_claim(
        demo["fix"])))
    receipt_path = tmp_path / "receipt.json"
    done = _chimera(
        "codecheck", "--repo", demo["repo"], "--claim",
        str(good_path), "--worktree-parent", str(tmp_path),
        "--receipt-out", str(receipt_path), "--trust-local")
    assert done.returncode == 0, done.stderr
    receipt = json.loads(receipt_path.read_text(
        encoding="utf-8"))
    assert receipt["verification"]["verdict"] == \
        "verified-success"
    assert json.loads(done.stdout)["status"] == \
        "verified-success"


@needs_harness
def test_demo_cli_missing_evidence_abstains(demo, tmp_path):
    claim_path = tmp_path / "claim.json"
    claim_path.write_text(json.dumps(codecheck_module.demo_claim(
        demo["fix"], test_file="tests/test_slow.py")))
    done = _chimera("codecheck", "--repo", demo["repo"],
                    "--claim", str(claim_path),
                    "--worktree-parent", str(tmp_path),
                    "--timeout", "5", "--trust-local")
    assert done.returncode == 1, done.stderr
    assert json.loads(done.stdout)["status"] == "unavailable"


@needs_harness
def test_demo_sdk_true_and_false_claims(server, tmp_path):
    from chimera.sdk import Client

    call, _ = server
    client = Client(call.base)
    info = codecheck_module.build_demo_repo(tmp_path)
    try:
        record = client.submit_codeclaim(
            info["repo"],
            codecheck_module.demo_claim(info["fix"]),
            trust="local")
        assert record.workflow_id == "code-claim"
        assert record.verdict == "verified-success"
        assert record.receipt is not None
        assert record.receipt["verification"]["verdict"] == \
            "verified-success"
        assert [c.satisfied for c in record.checks]
        record = client.submit_codeclaim(
            info["repo"],
            codecheck_module.demo_claim(info["regression"]),
            trust="local")
        assert record.verdict == "verified-failure"
        assert any(c.satisfied is False for c in record.checks)
    finally:
        subprocess.run(["git", "-C", info["repo"], "worktree",
                        "prune"],
                       capture_output=True, timeout=60,
                       check=False)
