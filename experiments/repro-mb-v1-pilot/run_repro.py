"""Re-run the frozen matched-budget pilot manifest, all 5 arms.

Outputs go to runs/<utc-timestamp>/ under THIS directory; the frozen
experiment directory is only read, never written.
"""

import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
FROZEN_MANIFEST = (ROOT / "experiments" / "matched-budget-v1"
                   / "manifest-mb-v1-pilot.json")
sys.path.insert(0, str(ROOT))

from benchmarks.baseline_a import REPLAY_ACTION_TIMEOUT_ENV_VAR  # noqa: E402
from benchmarks.runner import run_manifest  # noqa: E402

ARMS = [
    ("repro-pilot-chimera", "chimera", None),
    ("repro-pilot-replay-100", "baseline-a", 100),
    ("repro-pilot-replay-1000", "baseline-a", 1000),
    ("repro-pilot-replay-2500", "baseline-a", 2500),
    ("repro-pilot-replay-5000", "baseline-a", 5000),
]


def _sha256(path):
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _revision():
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
            capture_output=True, text=True).stdout.strip()
    except Exception:  # noqa: BLE001 — recorded, not fatal
        return "unknown"


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = HERE / "runs" / stamp
    (out_dir / "traces").mkdir(parents=True, exist_ok=True)
    try:
        from importlib import metadata as _metadata

        playwright_version = _metadata.version("playwright")
    except Exception:  # noqa: BLE001 — recorded, not fatal
        playwright_version = "unknown"
    meta = {
        "experiment": "repro-mb-v1-pilot",
        "frozen_manifest": str(FROZEN_MANIFEST.relative_to(ROOT)),
        "frozen_manifest_sha256": _sha256(FROZEN_MANIFEST),
        "code_revision": _revision(),
        "started_at": stamp,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "playwright": playwright_version,
        },
        "arms": {},
    }
    for arm, baseline, budget in ARMS:
        out = out_dir / f"{arm}.json"
        traces = out_dir / "traces" / arm
        if budget is None:
            os.environ.pop(REPLAY_ACTION_TIMEOUT_ENV_VAR, None)
        else:
            os.environ[REPLAY_ACTION_TIMEOUT_ENV_VAR] = str(budget)
        result = run_manifest(
            FROZEN_MANIFEST, out, trace_dir=traces, baseline=baseline,
            run_id=f"{stamp}-{arm}")
        meta["arms"][arm] = {
            "baseline": baseline, "budget_ms": budget,
            "episodes": len(result.episodes),
            "file": f"{arm}.json",
        }
        print(f"{arm}: {len(result.episodes)} episodes", flush=True)
    os.environ.pop(REPLAY_ACTION_TIMEOUT_ENV_VAR, None)
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2),
                                       encoding="utf-8")
    print(f"wrote {out_dir}")


if __name__ == "__main__":
    main()
