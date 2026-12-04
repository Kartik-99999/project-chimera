#!/usr/bin/env python3
"""Rerun contracts-accuracy v1-v4 in isolated review directories.

The manifests and the project runner are read-only inputs. All generated
snapshots and run files are written under review/evidence. These are
constructed, no-browser, no-model checks. Label mismatches are recorded,
not hidden by an assertion, because code fixes can change old fixture labels.
"""

from __future__ import annotations

import importlib.util
import hashlib
import json
import shutil
import sys
import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List


ROOT = Path(__file__).resolve().parents[1]
RUNNER_PATH = ROOT / "experiments" / "contracts-accuracy-v1" / "run_experiment.py"
H4_FIELDS = ("status", "all_satisfied", "checks")
REVIEWED_SOURCE_FILES = (
    ".github/workflows/ci.yml", "requirements-audit.txt",
    "adapters/arxiv.py", "adapters/bbc.py", "adapters/github_search.py",
    "adapters/saucedemo.py", "adapters/stackoverflow.py", "adapters/weather.py",
    "benchmarks/contracts.py",
)


def load_runner():
    sys.path.insert(0, str(ROOT))
    spec = importlib.util.spec_from_file_location(
        "chimera_contracts_accuracy_runner", RUNNER_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load runner: {RUNNER_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def summarize(version: int, runner: Any, work_root: Path) -> Dict[str, Any]:
    source = ROOT / "experiments" / f"contracts-accuracy-v{version}"
    temp_dir = work_root / f"v{version}"
    temp_dir.mkdir()
    manifest_path = source / "manifest.json"
    shutil.copyfile(manifest_path, temp_dir / "manifest.json")

    runner.main(temp_dir)
    run_paths = sorted((temp_dir / "runs").glob("*/run.json"))
    if len(run_paths) != 1:
        raise RuntimeError(f"expected one run for v{version}, got {run_paths}")
    manifest = json.loads((temp_dir / "manifest.json").read_text())
    run = json.loads(run_paths[0].read_text())

    expected_flags = {
        row["id"] for row in manifest["conditions"]
        if row.get("label") == "flag"
    }
    actual_flags = {
        row["id"] for row in run["conditions"]
        if row.get("flagged") is True
    }
    false_flags = sorted(actual_flags - expected_flags)
    missed_flags = sorted(expected_flags - actual_flags)
    label_matches = sum(
        (row.get("flagged") is True) == (row.get("label") == "flag")
        for row in run["conditions"]
        if row.get("label") != "unavailable"
    )
    unavailable = sorted(
        row["id"] for row in run["conditions"]
        if row.get("label") == "unavailable"
        and row.get("live", {}).get("status") == "unavailable"
        and row.get("flagged") is None
    )
    h4_agreement = all(
        all(row.get("live", {}).get(key) == row.get("replay", {}).get(key)
            for key in H4_FIELDS)
        for row in run["conditions"]
    )
    unavailable_reason_agreement = all(
        row.get("live", {}).get("unavailable_reason")
        == row.get("replay", {}).get("unavailable_reason")
        for row in run["conditions"]
    )
    summary = {
        "version": version,
        "run_file": run_paths[0].relative_to(work_root).as_posix(),
        "run_sha256": hashlib.sha256(run_paths[0].read_bytes()).hexdigest(),
        "code_revision": run.get("code_revision"),
        "started_at": run.get("started_at"),
        "conditions": len(run["conditions"]),
        "expected_flags": len(expected_flags),
        "observed_flags": len(actual_flags),
        "expected_flag_ids": sorted(expected_flags),
        "observed_flag_ids": sorted(actual_flags),
        "false_flags": false_flags,
        "missed_flags": missed_flags,
        "decisive_label_matches": label_matches,
        "unavailable_cases": unavailable,
        "reported_h4_field_agreement": h4_agreement,
        "unavailable_reason_agreement": unavailable_reason_agreement,
        "all_decisive_labels_match": not false_flags and not missed_flags,
    }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        help="review-relative output directory; defaults to a timestamped review/evidence path",
    )
    args = parser.parse_args()
    runner = load_runner()
    summaries: List[Dict[str, Any]] = []
    if args.output_dir:
        out_root = Path(args.output_dir)
        if not out_root.is_absolute():
            out_root = ROOT / out_root
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_root = ROOT / "review" / "evidence" / f"contracts-rerun-{stamp}"
    if out_root.exists():
        raise FileExistsError(
            f"output exists; choose a new review evidence path: {out_root}")
    out_root.mkdir(parents=True)
    for version in range(1, 5):
        summaries.append(summarize(version, runner, out_root))
    data = {
        "runner_recorded_git_head": runner._revision(),
        "git_head_identifies_worktree_code": False,
        "provenance_note": (
            "The experiment runner records git HEAD only. The source hashes "
            "below identify the reviewed working-tree implementation used "
            "for this rerun."
        ),
        "reviewed_source_sha256": {
            path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
            for path in REVIEWED_SOURCE_FILES
        },
        "scope": "constructed stages and scripted claims; no browser/model/network",
        "runs": summaries,
    }
    summary_path = out_root / "summary.json"
    summary_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print(summary_path.relative_to(ROOT))
    print(json.dumps(data, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
