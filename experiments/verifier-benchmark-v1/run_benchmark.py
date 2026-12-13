"""Run a G10 benchmark manifest: fresh timestamped directory.

Usage: python3 run_benchmark.py manifest-dev.json
Refuses to run twice into the same directory (fresh timestamp per
invocation), verifies the manifest hash before executing a single
cell, and records revision + environment + manifest hash.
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


def _canonical_sha256(manifest):
    canonical = json.dumps(
        {"name": manifest["name"], "cells": manifest["cells"]},
        sort_keys=True, indent=2).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _revision():
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
            capture_output=True, text=True).stdout.strip()
    except Exception:  # noqa: BLE001 — recorded, not fatal
        return "unknown"


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: run_benchmark.py <manifest.json>")
    manifest_path = Path(sys.argv[1])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if _canonical_sha256(manifest) != manifest.get("sha256"):
        raise SystemExit(
            "manifest hash mismatch: refusing to measure off-prereg")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = HERE / "runs" / manifest["name"] / stamp
    out_dir.mkdir(parents=True, exist_ok=False)
    try:
        from importlib import metadata as _metadata

        playwright_version = _metadata.version("playwright")
    except Exception:  # noqa: BLE001 — recorded, not fatal
        playwright_version = "unknown"
    with sync_playwright() as pw:
        probe = pw.chromium.launch()
        chromium = probe.version
        probe.close()
        run = runner_module.run_manifest(pw, manifest, out_dir)
    meta = {
        "experiment": "verifier-benchmark-v1",
        "manifest": manifest["name"],
        "manifest_sha256": manifest["sha256"],
        "order_seed": manifest.get("order_seed"),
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
