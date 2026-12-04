"""Tamper-evident seals for workbench execution artifacts.

After an execution finishes, the executor hashes every artifact it
wrote (trace, snapshot, actions, screenshot) into a ``.seal.json``
sidecar. Readers re-hash and compare: any post-hoc modification,
truncation, or deletion shows up as a mismatch.

Trust assumptions (read before relying on this):

* The seal detects *accidental* modification and corruption. It is a
  plain sha256 manifest, NOT a signature: anyone with write access to
  the trace directory can rewrite the artifacts AND re-seal them.
  Against a malicious writer with the developer's permissions this
  proves nothing — see ``docs/threat_model.md`` T-12.
* The seal binds artifact bytes to paths, not to semantic meaning:
  it cannot tell a wrong-but-unchanged artifact from a right one.
  Correctness still comes from the verifiers, not the seal.
* Verification reads whatever paths the seal names, contained to the
  state root. A seal pointing outside the root is reported broken.

Status vocabulary: ``sealed`` (every listed file matches),
``unsealed`` (no seal file), ``broken`` (seal unreadable, or any
file mismatched/missing/unresolvable).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

SEAL_VERSION = 1
SEAL_SUFFIX = ".seal.json"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def seal_path_for(traces_dir: Path, exec_id: str) -> Path:
    """Where the seal sidecar for an execution lives."""
    return Path(traces_dir) / f"{exec_id}{SEAL_SUFFIX}"


def seal_artifacts(artifacts: Mapping[str, Any], dest: Path
                   ) -> Optional[str]:
    """Hash ``artifacts`` ({kind: path-or-None}) into ``dest``.

    Missing artifacts are recorded with a null digest (explicitly
    absent, not silently skipped). The write is atomic. Returns the
    seal path as a string, or ``None`` when nothing could be sealed
    (no artifact paths at all) — callers then leave the run unsealed.
    """
    from workbench.store import utcnow  # local import: no cycle

    files: Dict[str, Dict[str, Any]] = {}
    for kind in sorted(artifacts):
        raw = artifacts[kind]
        if not raw:
            files[kind] = {"path": None, "sha256": None}
            continue
        path = Path(raw)
        try:
            digest = _sha256_file(path)
        except OSError:
            files[kind] = {"path": str(path), "sha256": None,
                           "error": "unreadable at seal time"}
            continue
        files[kind] = {"path": str(path), "sha256": digest}
    if not any(info.get("sha256") for info in files.values()):
        return None
    dest = Path(dest)
    payload = {"seal_version": SEAL_VERSION,
               "sealed_at": utcnow(), "files": files}
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(dest)
    return str(dest)


def verify_seal(seal_path: Any, root: Any) -> Dict[str, Any]:
    """Re-hash a seal's files and report per-file integrity.

    ``root`` contains every read: entries resolving outside it are
    reported broken without being opened. Never raises on bad input;
    every failure mode becomes ``status: broken`` with a reason.
    """
    if not seal_path:
        return {"status": "unsealed", "reason": "no seal recorded",
                "files": {}}
    try:
        root_resolved = Path(root).resolve()
        seal_resolved = Path(seal_path).resolve()
        seal_resolved.relative_to(root_resolved)
        doc = json.loads(seal_resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"status": "broken",
                "reason": f"seal unreadable or outside state root: {exc}",
                "files": {}}
    if not isinstance(doc, dict) or doc.get("seal_version") != \
            SEAL_VERSION or not isinstance(doc.get("files"), dict):
        return {"status": "broken",
                "reason": "seal has unknown shape or version",
                "files": {}}
    files: Dict[str, Dict[str, Any]] = {}
    broken = False
    for kind in sorted(doc["files"]):
        entry = doc["files"][kind]
        if not isinstance(entry, dict):
            files[kind] = {"ok": False, "reason": "bad seal entry"}
            broken = True
            continue
        raw, want = entry.get("path"), entry.get("sha256")
        if raw is None and want is None:
            files[kind] = {"ok": True,
                           "reason": "absent at seal time"}
            continue
        if not isinstance(raw, str) or not isinstance(want, str):
            files[kind] = {"ok": False,
                           "reason": "bad seal entry"}
            broken = True
            continue
        try:
            target = Path(raw)
            if not target.is_absolute():
                target = root_resolved / target
            target.resolve().relative_to(root_resolved)
            got = _sha256_file(target)
        except (OSError, ValueError) as exc:
            files[kind] = {"ok": False,
                           "reason": f"unreadable or escaped root: {exc}"}
            broken = True
            continue
        if got != want:
            files[kind] = {"ok": False,
                           "reason": "content differs from seal"}
            broken = True
        else:
            files[kind] = {"ok": True}
    if broken:
        return {"status": "broken",
                "reason": "one or more artifacts failed verification",
                "files": files}
    return {"status": "sealed", "reason": "", "files": files}


__all__ = [
    "SEAL_SUFFIX",
    "SEAL_VERSION",
    "seal_artifacts",
    "seal_path_for",
    "verify_seal",
]
