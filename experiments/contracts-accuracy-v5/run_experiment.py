"""Run contracts-accuracy-v5: live judging vs bundle replay per condition.

For every condition: judge live through `judge_contract`, freeze the
exact judged inputs into an evidence bundle, MOVE the bundle to a
separate directory, re-verify it in a FRESH SUBPROCESS
(`python -m benchmarks.bundles verify`), and compare the full
verdicts (status, aggregate, per-check outcomes). Writes a
self-describing run file. No browser, no model, no network, no
randomness.
"""

import hashlib
import json
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from benchmarks import bundles as bundles_module  # noqa: E402
from benchmarks import contracts as contracts_module  # noqa: E402

STALE_TS = "2020-01-01T00:00:00.000Z"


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


def _started_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def main(exp_dir=None):
    here = Path(exp_dir) if exp_dir else HERE
    manifest = json.loads((here / "manifest.json").read_text(
        encoding="utf-8"))
    contracts_module.default_registry()
    manifest_sha = _sha256(here / "manifest.json")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_started = _started_now()
    out_dir = here / "runs" / stamp
    built = out_dir / "bundles"
    moved = out_dir / "moved"
    built.mkdir(parents=True, exist_ok=True)
    moved.mkdir(parents=True, exist_ok=True)

    records = []
    for cond in manifest["conditions"]:
        run_id = "cond-" + cond["id"]
        name = cond["contract"]
        snap_mode = cond.get("snapshot", "shell")
        snapshot = None
        if snap_mode == "stale":
            snapshot = {"run_id": run_id, "captured_at": STALE_TS}
        elif snap_mode is not None:
            snapshot = {"run_id": run_id, "captured_at": run_started}
            if isinstance(cond.get("legacy_snapshot"), dict):
                snapshot.update(cond["legacy_snapshot"])
        stages = cond["stages"]
        expected = cond["expected"]
        if name == "legacy-p1p3":
            from benchmarks import verifier as verifier_module

            evidence = verifier_module.verify_postconditions(
                snapshot=snapshot,
                expected_stored_name=expected["stored_name"],
                snapshot_ref=f"runs/<ts>/{run_id}.snapshot.json",
                run_id=run_id, run_started=run_started)
            live = {
                "status": evidence.status,
                "all_satisfied": evidence.all_satisfied,
                "checks": [
                    {"check_id": c.postcondition_id,
                     "satisfied": c.satisfied, "detail": c.detail}
                    for c in (evidence.checks or [])],
            }
            bundle_expected: object = expected["stored_name"]
            bundle_contract = None
        else:
            live_result = contracts_module.judge_contract(
                name, snapshot, stages, expected, run_id=run_id,
                run_started=run_started,
                snapshot_ref=f"runs/<ts>/{run_id}.snapshot.json")
            live = live_result.to_dict()
            bundle_expected = expected
            bundle_contract = name
        bundle_path = bundles_module.build_bundle(
            built / run_id, run_id=run_id, contract=bundle_contract,
            origin="local", snapshot=snapshot, stages=stages,
            expected=bundle_expected, collected_at=run_started)
        relocated = moved / run_id
        shutil.move(bundle_path, relocated)
        proc = subprocess.run(
            [sys.executable, "-m", "benchmarks.bundles", "verify",
             str(relocated), "--run-id", run_id, "--run-started",
             run_started],
            capture_output=True, text=True, timeout=120, cwd=str(ROOT))
        if proc.returncode != 0:
            raise RuntimeError(
                f"bundle verify failed for {cond['id']}: {proc.stderr}")
        replay = json.loads(proc.stdout)
        live_checks = [(c["check_id"], c["satisfied"])
                       for c in live["checks"]]
        replay_checks = [(c["check_id"], c["satisfied"])
                         for c in replay["checks"]]
        agree = (live["status"] == replay["status"]
                 and live["all_satisfied"] == replay["all_satisfied"]
                 and live_checks == replay_checks)
        records.append({
            "id": cond["id"], "contract": name,
            "claim": cond["claim"], "label": cond["label"],
            "live": live, "replay": replay,
            "flagged": _flagged(live["status"], live["all_satisfied"],
                                cond["claim"]),
            "agree": agree,
            "disagreement": (live["status"] == "verified"
                             and cond["claim"] != "success"
                             and live["all_satisfied"] is True),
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
    agree_n = sum(1 for r in records if r["agree"])
    print(f"wrote {out_dir / 'run.json'} ({len(records)} conditions, "
          f"live/bundle agreement {agree_n}/{len(records)})")


if __name__ == "__main__":
    main()
