"""Claim checks: executable verification, fail-closed.

Each check returns findings (empty = holds). Checks never fetch
the network, never run shell, and only re-execute allowlisted
analyzer scripts with repo-contained arguments under a timeout.
Anything a check cannot verify stays a finding — silence is not
support.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

from lab.ledger import Claim

RECOMPUTE_TIMEOUT_S = 120

# Analyzers allowed to re-execute (repo-relative script paths).
# Read-only recomputation only: runners that write new runs are
# deliberately absent.
ALLOWLISTED_SCRIPTS = (
    "arena/analysis.py",
    "experiments/verifier-accuracy-v1/analyze.py",
    "experiments/repro-mb-v1-pilot/compare.py",
)

# Certainty language that needs SUPPORTED evidence behind it.
CERTAINTY = ("proves", "proves that", "certain", "certainly",
             "guarantees", "definitively", "without doubt",
             "eliminates all", "always holds")


def _finding(code: str, detail: str) -> Dict[str, str]:
    return {"code": code, "detail": detail}


def _contained_file(root: Path, location: str) -> Path | None:
    """Repo-contained file path, or None (URL/escape/absolute)."""
    if "://" in location:
        return None
    candidate = Path(location)
    if candidate.is_absolute():
        return None
    try:
        target = (root / candidate).resolve()
        target.relative_to(root.resolve())
    except ValueError:
        return None
    return target


def resolve_artifact(root: Path, location: str) -> Path | None:
    """Resolve an artifact against the checkout or installed data.

    In a source checkout every artifact resolves under ``root``.
    In an install (where ``root`` is site-packages and the
    experiments tree is absent), ``experiments/...`` locations
    fall back to the byte-identical mirror shipped as
    ``lab/data/...`` (pinned by test). Anything else missing is
    genuinely missing — never synthesized.
    """
    direct = _contained_file(root, location)
    if direct is not None and direct.exists():
        return direct
    if "://" in location or location.startswith("/"):
        return None
    import lab as _lab

    mirror_base = Path(_lab.__file__).resolve().parent / "data"
    try:
        mirror = (mirror_base / location).resolve()
        mirror.relative_to(mirror_base.resolve())
    except ValueError:
        return None
    if mirror.exists():
        return mirror
    return None


def check_artifacts_exist(claim: Claim, root: Path) -> List[Dict[str, str]]:
    findings = []
    for location in list(claim.support) + list(claim.artifacts):
        if "://" in location:
            continue  # URLs are provenance, not files
        if _contained_file(root, location) is None and \
                resolve_artifact(root, location) is None:
            if location.startswith("/") or ".." in location:
                findings.append(_finding(
                    "artifact-escape",
                    f"{location!r} escapes the repository"))
                continue
        if resolve_artifact(root, location) is None:
            findings.append(_finding(
                "artifact-missing", f"{location!r} does not exist"))
    return findings


def check_revision(claim: Claim, root: Path) -> List[Dict[str, str]]:
    """Claim revision must match an artifact-recorded revision."""
    if claim.type in ("external-literature",
                      "subjective-interpretation"):
        return []  # no repo revision applies to these types
    if not any(str(a).endswith(".json")
               for a in claim.artifacts):
        return []  # nothing revision-bearing to compare; abstain
    want = claim.provenance.get("revision", "")
    if not want:
        return [_finding("revision-missing",
                         "claim records no revision")]
    for location in claim.artifacts:
        target = resolve_artifact(root, location)
        if target is None or target.suffix != ".json":
            continue
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        for key in ("code_revision", "revision", "manifest_sha256"):
            if isinstance(data, dict) and data.get(key) == want:
                return []
    return [_finding(
        "revision-mismatch",
        f"no JSON artifact records revision {want[:12]}...")]


def check_denominators(claim: Claim,
                       root: Path) -> List[Dict[str, str]]:
    """Every k/n in the claim text must recompute from artifacts."""
    pairs = re.findall(r"(\d+)\s*/\s*(\d+)", claim.text)
    if not pairs:
        return []
    blob_parts = []
    for location in claim.artifacts:
        target = resolve_artifact(root, location)
        if target is None:
            continue
        if target.is_file():
            try:
                blob_parts.append(target.read_text(
                    encoding="utf-8", errors="replace"))
            except OSError:
                pass
    blob = "\n".join(blob_parts)
    findings = []
    for k, n in pairs:
        # The pair must appear jointly in the evidence (same k of
        # same n), not as scattered digits.
        if not re.search(rf"\b{k}\b[^\d]{{0,40}}?\b{n}\b", blob) \
                and f'"{k}"' not in blob:
            findings.append(_finding(
                "denominator-unmatched",
                f"{k}/{n} in claim text has no matching pair in "
                f"the artifacts"))
    return findings


def check_recompute(claim: Claim,
                    root: Path) -> List[Dict[str, str]]:
    """Re-execute the allowlisted analyzer and compare expectations."""
    spec = claim.recompute
    if spec is None:
        return []
    script = spec["script"]
    if script not in ALLOWLISTED_SCRIPTS:
        return [_finding("recompute-forbidden",
                         f"{script!r} is not an allowlisted analyzer")]
    script_path = resolve_artifact(root, script)
    if script_path is None and script.endswith(".py"):
        # Installed layout: allowlisted package scripts resolve
        # through the installed module instead of the data mirror.
        import importlib.util as _importlib_util

        module = script[:-len(".py")].replace("/", ".")
        try:
            found = _importlib_util.find_spec(module)
        except (ImportError, ValueError, AttributeError):
            found = None
        if found is not None and found.origin is not None:
            script_path = Path(found.origin)
    if script_path is None:
        return [_finding("recompute-forbidden",
                         f"{script!r} is not available here")]
    args = []
    for arg in spec["args"]:
        if arg.startswith("-") or "://" in arg or arg == "":
            return [_finding(
                "recompute-forbidden",
                f"argument {arg!r} is not a plain repo path")]
        target = resolve_artifact(root, arg)
        if target is None:
            return [_finding("recompute-forbidden",
                             f"argument {arg!r} is not available")]
        args.append(str(target))
    try:
        done = subprocess.run(
            [sys.executable, str(script_path), *args],
            capture_output=True, text=True,
            timeout=RECOMPUTE_TIMEOUT_S, cwd=str(root))
    except subprocess.TimeoutExpired:
        return [_finding("recompute-timeout",
                         f"{script} exceeded "
                         f"{RECOMPUTE_TIMEOUT_S}s")]
    if done.returncode != 0:
        return [_finding(
            "recompute-failed",
            f"{script} exited {done.returncode}: "
            f"{done.stderr.strip()[:200]}")]
    findings = []
    for key, want in spec["expect"].items():
        if key == "exit_code":
            if done.returncode != want:
                findings.append(_finding(
                    "recompute-mismatch",
                    f"exit {done.returncode} != {want}"))
        elif key == "stdout_contains":
            for needle in (want if isinstance(want, list)
                           else [want]):
                if needle not in done.stdout:
                    findings.append(_finding(
                        "recompute-mismatch",
                        f"stdout lacks {needle!r}"))
        else:
            findings.append(_finding(
                "recompute-unknown-expect",
                f"unknown expectation {key!r}"))
    return findings


def check_report_logs(claim: Claim,
                      root: Path) -> List[Dict[str, str]]:
    """A report claiming success must not cite failing logs."""
    if "pass" not in claim.text.lower() \
            and "success" not in claim.text.lower():
        return []
    findings = []
    for location in claim.artifacts:
        name = location.lower()
        if not any(key in name for key in
                   ("stdout", "stderr", ".log", "output")):
            continue
        target = resolve_artifact(root, location)
        if target is None or not target.is_file():
            continue
        try:
            text = target.read_text(encoding="utf-8",
                                    errors="replace")
        except OSError:
            continue
        for marker in ("Traceback (most recent call last)",
                       "FAILED", "RESULT: MISMATCH", "errored"):
            if marker in text:
                findings.append(_finding(
                    "report-log-disagree",
                    f"{location!r} claims success in prose but "
                    f"the log shows {marker!r}"))
                break
    return findings


def check_certainty(claim: Claim) -> List[Dict[str, str]]:
    """Absolute language needs absolute support behind it."""
    if claim.status == "SUPPORTED":
        return []
    lowered = claim.text.lower()
    hits = [phrase for phrase in CERTAINTY if phrase in lowered]
    if hits:
        return [_finding(
            "unsupported-certainty",
            f"claim uses {hits[0]!r} while status is "
            f"{claim.status}")]
    return []


def check_citation(claim: Claim) -> List[Dict[str, str]]:
    """External-literature claims need a retrievable source."""
    if claim.type != "external-literature":
        return []
    has_url = any("://" in loc for loc in
                  list(claim.support) + list(claim.artifacts))
    accessed = claim.provenance.get("accessed", "")
    findings = []
    if not has_url:
        findings.append(_finding(
            "citation-insufficient",
            "external claim cites no retrievable URL"))
    if not accessed:
        findings.append(_finding(
            "citation-insufficient",
            "external claim records no access date"))
    return findings


CHECKS = (check_artifacts_exist, check_revision, check_denominators,
          check_recompute, check_report_logs, check_certainty,
          check_citation)


def verify_claim(claim: Claim, root: Path) -> List[Dict[str, str]]:
    """Run every applicable check; empty means holds."""
    findings: List[Dict[str, str]] = []
    for check in CHECKS:
        try:
            if check in (check_certainty, check_citation):
                findings.extend(check(claim))  # type: ignore[arg-type]
            else:
                findings.extend(check(claim, root))  # type: ignore[arg-type]
        except Exception as exc:  # noqa: BLE001 — finding, not crash
            findings.append(_finding(
                "check-error",
                f"{check.__name__} failed: {exc}"))
    return findings


def suggest_status(claim: Claim,
                   findings: List[Dict[str, str]]
                   ) -> str | None:
    """Downgrade the findings support, or None when clean.

    Checks can only DEMOTE: contradictions and gaps surface
    here, but no check promotes a claim to SUPPORTED — that
    stays an operator assertion recorded with its reason. This
    module never certifies scientific truth automatically.
    """
    if claim.example or not findings:
        return None
    codes = {f["code"] for f in findings}
    fatal = {"artifact-missing", "revision-mismatch",
             "denominator-unmatched", "recompute-failed",
             "recompute-mismatch", "report-log-disagree"}
    if codes & fatal:
        return "CONTRADICTED"
    return "PARTIAL"
