#!/usr/bin/env python3
"""Compare frozen contracts-accuracy runs with a separate rerun directory."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict


ROOT = Path(__file__).resolve().parents[1]
FROZEN_RUNS = {
    1: "experiments/contracts-accuracy-v1/runs/20261204T160143Z/run.json",
    2: "experiments/contracts-accuracy-v2/runs/20261204T164410Z/run.json",
    3: "experiments/contracts-accuracy-v3/runs/20261204T170956Z/run.json",
    4: "experiments/contracts-accuracy-v4/runs/20261204T174012Z/run.json",
}
COMPARE_FIELDS = ("status", "all_satisfied", "checks")


def load(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def compare(version: int, new_root: Path) -> Dict[str, Any]:
    before_path = ROOT / FROZEN_RUNS[version]
    after_paths = sorted((new_root / f"v{version}" / "runs").glob("*/run.json"))
    if len(after_paths) != 1:
        raise RuntimeError(f"expected one v{version} rerun, found {after_paths}")
    before = load(before_path)
    after = load(after_paths[0])
    old_rows = {row["id"]: row for row in before["conditions"]}
    new_rows = {row["id"]: row for row in after["conditions"]}
    if old_rows.keys() != new_rows.keys():
        raise ValueError(f"v{version} condition IDs changed")

    changes = []
    for condition_id in old_rows:
        old = old_rows[condition_id]
        new = new_rows[condition_id]
        old_result = old["live"]
        new_result = new["live"]
        changed_fields = [
            field for field in COMPARE_FIELDS
            if old_result.get(field) != new_result.get(field)
        ]
        if old.get("flagged") != new.get("flagged") or changed_fields:
            changes.append({
                "condition_id": condition_id,
                "label": old.get("label"),
                "before": {
                    "flagged": old.get("flagged"),
                    **{field: old_result.get(field) for field in COMPARE_FIELDS},
                },
                "after": {
                    "flagged": new.get("flagged"),
                    **{field: new_result.get(field) for field in COMPARE_FIELDS},
                },
                "changed_fields": changed_fields,
            })

    return {
        "version": version,
        "frozen_run": before_path.relative_to(ROOT).as_posix(),
        "rerun_file": after_paths[0].relative_to(ROOT).as_posix(),
        "frozen_conditions": len(old_rows),
        "rerun_conditions": len(new_rows),
        "changed_condition_count": len(changes),
        "changed_conditions": changes,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("rerun_directory", help="directory containing v1/ through v4/")
    args = parser.parse_args()
    new_root = Path(args.rerun_directory)
    if not new_root.is_absolute():
        new_root = ROOT / new_root
    output = {
        "baseline": "frozen cb13dba run artifacts",
        "rerun": new_root.relative_to(ROOT).as_posix(),
        "field_scope": ["status", "all_satisfied", "checks", "flagged"],
        "experiments": [compare(v, new_root) for v in range(1, 5)],
    }
    dest = new_root / "before-after-comparison.json"
    dest.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
    print(dest.relative_to(ROOT))
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
