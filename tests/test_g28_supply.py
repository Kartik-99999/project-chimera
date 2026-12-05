"""G28: supply-chain pins, SBOM, and scan scope.

Pins CI actions to immutable SHAs (no floating tags), checks the
SBOM generator output shape against the installed environment,
and pins the vulnerability-waiver scope (PYSEC-2026-1845 only on
the 3.9-only pytest pin, documented in requirements-dev.txt).
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_ci_actions_pinned_to_shas():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8")
    uses = re.findall(r"uses:\s*(\S+)", text)
    assert uses
    for ref in uses:
        assert re.match(r"^[\w-]+/[\w.-]+@[0-9a-f]{40}$", ref), ref


def test_ci_workflow_renders_required_jobs():
    import yaml

    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(
            encoding="utf-8"))
    jobs = workflow["jobs"]
    assert {"python-tests", "js-tests", "lint", "packaging",
            "pip-audit", "gitleaks", "research-smoke"} <= set(jobs)
    assert workflow.get("permissions", {}).get("contents") == "read"
    smoke = jobs["research-smoke"]
    assert "timeout-minutes" in smoke
    assert any("run_experiment.py" in str(step)
               for step in smoke["steps"])


def test_sbom_lists_installed_closure():
    from tools.sbom import build_sbom

    sbom = build_sbom()
    assert sbom["tool"] == "tools/sbom.py"
    assert sbom["packages"]
    by_name = {p["name"].lower(): p for p in sbom["packages"]}
    assert "playwright" in by_name
    assert "pytest" in by_name
    for package in sbom["packages"]:
        assert package["version"] != "unknown"
        assert package["license"]


def test_sbom_cli_emits_json():
    done = subprocess.run(
        [sys.executable, "tools/sbom.py"], capture_output=True,
        text=True, timeout=60, cwd=str(ROOT))
    assert done.returncode == 0, done.stderr
    sbom = json.loads(done.stdout)
    assert isinstance(sbom["packages"], list)


def test_waiver_scope_documented():
    dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    assert "PYSEC-2026-1845" in dev
    assert "3.9" in dev
    workflow = (ROOT / ".github" / "workflows" / "ci.yml"
                ).read_text(encoding="utf-8")
    # The waiver applies only on the 3.9 leg; other legs scan clean.
    assert "--ignore-vuln PYSEC-2026-1845" in workflow
    assert 'matrix.python-version' in workflow
