"""Run arena-pilot-v1: frozen manifest, fresh timestamped directory.

Usage: python3 run_pilot.py
Refuses to run twice into the same directory (fresh timestamp per
invocation) and records revision + environment + manifest hash.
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

from arena import runner as runner_module  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _revision():
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
            capture_output=True, text=True).stdout.strip()
    except Exception:  # noqa: BLE001 — recorded, not fatal
        return "unknown"


def main():
    manifest_path = HERE / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = HERE / "runs" / stamp
    out_dir.mkdir(parents=True, exist_ok=False)
    try:
        from importlib import metadata as _metadata

        playwright_version = _metadata.version("playwright")
    except Exception:  # noqa: BLE001 — recorded, not fatal
        playwright_version = "unknown"
    with sync_playwright() as pw:
        # Record the build from a probe launch, then close it: the
        # runner launches a fresh browser per cell instead, so no
        # cell shares browser state with another.
        probe = pw.chromium.launch()
        chromium = probe.version
        probe.close()
        run = runner_module.run_manifest(pw, manifest, out_dir)
    meta = {
        "experiment": manifest["name"],
        "manifest_sha256": manifest["sha256"],
        "code_revision": _revision(),
        "started_at": stamp,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "playwright": playwright_version,
            "chromium": chromium,
        },
        "episodes": len(run["episodes"]),
    }
    (out_dir / "meta.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8")
    print(f"wrote {out_dir} ({len(run['episodes'])} episodes)")


if __name__ == "__main__":
    main()
