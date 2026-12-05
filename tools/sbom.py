"""Minimal SBOM generator: installed distributions as JSON.

Reads importlib.metadata (no network, no new dependencies) and
emits name/version/license/requires per distribution. Used by the
packaging CI job and runnable locally for the same output.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from importlib import metadata as _metadata


def build_sbom() -> dict:
    packages = []
    for dist in sorted(_metadata.distributions(),
                       key=lambda d: (d.metadata["Name"] or "").lower()):
        name = dist.metadata["Name"] or "unknown"
        try:
            version = dist.version
        except Exception:  # noqa: BLE001 — metadata gaps noted
            version = "unknown"
        license_text = (
            dist.metadata.get("License-Expression")
            or dist.metadata.get("License") or "")
        if not license_text or license_text.strip().lower() in (
                "unknown", "none"):
            classifiers = dist.metadata.get_all("Classifier") or []
            license_text = "; ".join(
                c for c in classifiers if "License" in c)
        requires = sorted(set(dist.requires or []))
        packages.append({"name": name, "version": version,
                         "license": license_text or "unknown",
                         "requires": requires})
    return {
        "tool": "tools/sbom.py",
        "generated_at": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "python": ".".join(str(v) for v in sys.version_info[:3]),
        "packages": packages,
    }


def main() -> int:
    print(json.dumps(build_sbom(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
