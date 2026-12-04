"""Run contracts-accuracy-v1: live judging + offline replay per condition.

Hashes manifest.json, evaluates every condition through the production
`judge_contract` path, writes per-condition snapshot files, re-judges
through `replay_from_disk`, and writes a self-describing run file.
No browser, no model, no network, no randomness.
"""

import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from benchmarks import contracts as contracts_module  # noqa: E402


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _revision():
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
            capture_output=True, text=True).stdout.strip()
    except Exception:  # noqa: BLE001 — recorded, not fatal
        return "unknown"


def _flagged(status, aggregate, claim):
    if status != "verified":
        return None
    if claim != "success":
        return False
    return aggregate is False


def main(exp_dir=None):
    """Run the experiment in ``exp_dir`` (default: this directory).

    Later legs (v2+) reuse this runner by importing it and passing
    their own directory; v1's manifest, fixtures, and recorded runs
    are untouched by that sharing.
    """
    here = Path(exp_dir) if exp_dir else HERE
    manifest = json.loads((here / "manifest.json").read_text(
        encoding="utf-8"))
    contracts_module.default_registry()
    manifest_sha = _sha256(here / "manifest.json")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = here / "runs" / stamp
    snaps = out_dir / "snapshots"
    snaps.mkdir(parents=True, exist_ok=True)

    records = []
    for cond in manifest["conditions"]:
        run_id = "cond-" + cond["id"]
        snapshot = None
        snap_rel = None
        if cond.get("snapshot", "shell") is not None:
            snapshot = {"run_id": run_id, "constructed": True}
            snap_rel = f"snapshots/{run_id}.snapshot.json"
            (out_dir / snap_rel).write_text(
                json.dumps(snapshot, indent=2), encoding="utf-8")
        live = contracts_module.judge_contract(
            cond["contract"], snapshot, cond["stages"],
            cond["expected"], run_id=run_id,
            snapshot_ref=snap_rel or f"runs/<ts>/{run_id}.snapshot.json")
        replay = contracts_module.replay_from_disk(
            cond["contract"],
            out_dir / snap_rel if snap_rel else out_dir / "missing.json",
            cond["stages"], cond["expected"], run_id=run_id)
        records.append({
            "id": cond["id"], "contract": cond["contract"],
            "claim": cond["claim"], "label": cond["label"],
            "live": live.to_dict(), "replay": replay.to_dict(),
            "flagged": _flagged(live.status, live.all_satisfied,
                                cond["claim"]),
            "disagreement": (live.status == "verified"
                             and cond["claim"] != "success"
                             and live.all_satisfied is True),
        })

    try:
        from importlib import metadata as _metadata

        playwright_version = _metadata.version("playwright")
    except Exception:  # noqa: BLE001 — recorded, not fatal
        playwright_version = "unknown"
    run = {
        "experiment": manifest["experiment"],
        "manifest_sha256": manifest_sha,
        "code_revision": _revision(),
        "started_at": stamp,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "playwright": playwright_version,
        },
        "conditions": records,
    }
    (out_dir / "run.json").write_text(json.dumps(run, indent=2),
                                      encoding="utf-8")
    print(f"wrote {out_dir / 'run.json'} ({len(records)} conditions)")


if __name__ == "__main__":
    main()
