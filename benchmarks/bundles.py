"""Immutable versioned evidence bundles + offline verifier (G05).

A bundle is a self-contained directory naming everything one verdict
rested on: the captured observation payload, the stage/step evidence,
and the expected contract inputs — with digests, sizes, run identity,
origin, collection time, and producer. Moving the directory anywhere
changes nothing: all references are bundle-relative, and opening
re-verifies every digest.

:func:`build_bundle` assembles a bundle from the exact inputs a live
judgment consumed. :func:`verify_bundle` recomputes the verdict from
the bundle alone in a fresh process — no live model, no browser, no
database, no network — through the same judge code live evaluation
uses. Missing, corrupted, substituted, or misidentified evidence
yields ``unavailable``, never a verdict and never an exception (the
CLI exits 0 with the verdict in JSON; only CLI misuse exits 2).

Offline verdict recomputation is NOT action replay: nothing here
touches a browser or repeats side effects.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Mapping, Optional

from benchmarks import contracts as contracts_module

#: Bundle format version. Readers accept exactly this; a future v2
#: needs an explicit migration, never silent coercion.
BUNDLE_VERSION = 1

#: Required artifacts: every bundle carries all three (stages may be
#: an empty list). Unknown artifact kinds are rejected: a closed
#: bundle cannot smuggle decisive evidence past the reader.
REQUIRED_ARTIFACTS = ("snapshot", "stages", "expected")

#: Manifest size cap (it must stay a small descriptor, never a payload).
MAX_MANIFEST_BYTES = 1024 * 1024

#: Contract name recorded for legacy P1–P3 flows (no registry entry).
LEGACY_CONTRACT = "legacy-p1p3"


def _canonical(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")


def build_bundle(dest_dir: Any, *,
                 run_id: str,
                 contract: Optional[str],
                 origin: str,
                 snapshot: Optional[Dict[str, Any]],
                 stages: List[Any],
                 expected: Any,
                 collected_at: Optional[str] = None) -> str:
    """Assemble an evidence bundle from judged inputs; return its path.

    ``snapshot``/``stages``/``expected`` are the exact values the live
    judge consumed (snapshot may be None when nothing was captured).
    ``contract`` is the registry name, or None for legacy P1–P3 flows.
    Legacy string expectations normalize to ``{"stored_name": ...}``.
    Raises on unserializable input (a builder bug, never silent).
    """
    from workbench.store import utcnow

    if not isinstance(run_id, str) or not run_id:
        raise ValueError("bundle needs the run id")
    if not isinstance(origin, str) or not origin:
        raise ValueError("bundle needs the origin label")
    if not isinstance(stages, list):
        raise ValueError("bundle stages must be a list")
    name = contract if isinstance(contract, str) and contract \
        else LEGACY_CONTRACT
    if name == LEGACY_CONTRACT and not isinstance(expected, str):
        raise ValueError("legacy bundles need a string expectation")
    if name != LEGACY_CONTRACT and not isinstance(expected, Mapping):
        raise ValueError("contract bundles need a mapping expectation")
    if snapshot is not None and not isinstance(snapshot, dict):
        raise ValueError("bundle snapshot must be an object or null")

    root = Path(dest_dir)
    root.mkdir(parents=True, exist_ok=True)
    payloads = {
        "snapshot": snapshot,
        "stages": stages,
        "expected": ({"stored_name": expected}
                     if name == LEGACY_CONTRACT else dict(expected)),
    }
    artifacts = []
    for kind in REQUIRED_ARTIFACTS:
        data = _canonical(payloads[kind])
        filename = f"{kind}.json"
        tmp = root / (filename + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(root / filename)
        artifacts.append({
            "id": kind, "path": filename, "kind": kind,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "schema": ("chimera.snapshot/1" if kind == "snapshot"
                       else "chimera.stages/1" if kind == "stages"
                       else "chimera.expected/1"),
        })
    manifest = {
        "bundle_version": BUNDLE_VERSION,
        "run_id": run_id,
        "contract": name,
        "origin": origin,
        "collected_at": collected_at or utcnow(),
        "producer": {"tool": "chimera-workbench",
                     "contract_version":
                         contracts_module.CONTRACT_VERSION},
        "artifacts": artifacts,
    }
    tmp = root / "manifest.json.tmp"
    tmp.write_bytes(_canonical(manifest))
    tmp.replace(root / "manifest.json")
    return str(root)


def _read_manifest(bundle: Path) -> Dict[str, Any]:
    try:
        size = (bundle / "manifest.json").stat().st_size
    except OSError as exc:
        raise _BundleError(f"manifest unreadable: {exc}") from exc
    if size > MAX_MANIFEST_BYTES:
        raise _BundleError("manifest exceeds size cap")
    try:
        doc = json.loads((bundle / "manifest.json").read_text(
            encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise _BundleError(f"manifest malformed: {exc}") from exc
    if not isinstance(doc, dict):
        raise _BundleError("manifest is not an object")
    return doc


class _BundleError(Exception):
    """A bundle that cannot be trusted (maps to unavailable)."""


def _resolve_artifact(bundle: Path, ref: Any) -> Path:
    if not isinstance(ref, dict):
        raise _BundleError("artifact entry is not an object")
    rel = ref.get("path")
    if not isinstance(rel, str) or not rel:
        raise _BundleError("artifact path missing")
    parts = PurePosixPath(rel).parts
    if (PurePosixPath(rel).is_absolute() or ".." in parts
            or not parts):
        raise _BundleError(f"artifact path escapes bundle: {rel!r}")
    target = (bundle / PurePosixPath(rel)).resolve()
    root = bundle.resolve()
    try:
        contained = os.path.commonpath(
            [str(root), str(target)]) == str(root)
    except ValueError:
        contained = False
    if not contained:
        raise _BundleError(
            f"artifact path escapes bundle: {rel!r}")
    return target


def verify_bundle(bundle_path: Any, *,
                  run_id: Optional[str] = None,
                  run_started: Optional[str] = None
                  ) -> contracts_module.VerificationResult:
    """Recompute a bundle's verdict offline. Never raises: every
    integrity failure yields ``unavailable`` with the reason."""
    try:
        return _verify_bundle(bundle_path, run_id=run_id,
                              run_started=run_started)
    except _BundleError as exc:
        return contracts_module.VerificationResult(
            contract="?", contract_version=contracts_module.
            CONTRACT_VERSION, status="unavailable",
            all_satisfied=None, checks=(),
            unavailable_reason=str(exc),
            snapshot_ref=str(bundle_path))
    except Exception as exc:  # noqa: BLE001 — verify never raises
        return contracts_module.VerificationResult(
            contract="?", contract_version=contracts_module.
            CONTRACT_VERSION, status="unavailable",
            all_satisfied=None, checks=(),
            unavailable_reason=f"bundle unreadable: {exc}",
            snapshot_ref=str(bundle_path))


def _verify_bundle(bundle_path: Any, *,
                   run_id: Optional[str],
                   run_started: Optional[str]
                   ) -> contracts_module.VerificationResult:
    # A fresh process has an empty registry; the verifier brings its
    # own judges (idempotent, and custom test registrations with
    # other names are untouched).
    contracts_module.default_registry()
    bundle = Path(bundle_path)
    manifest = _read_manifest(bundle)
    version = manifest.get("bundle_version")
    if version != BUNDLE_VERSION:
        raise _BundleError(
            f"unsupported bundle version {version!r} "
            f"(this reader: {BUNDLE_VERSION})")
    name = manifest.get("contract")
    if not isinstance(name, str) or not name:
        raise _BundleError("manifest contract missing")
    manifest_run = manifest.get("run_id")
    if not isinstance(manifest_run, str) or not manifest_run:
        raise _BundleError("manifest run_id missing")
    if run_id is not None and run_id != manifest_run:
        raise _BundleError(
            f"bundle belongs to run {manifest_run!r}, asked for "
            f"run {run_id!r}")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise _BundleError("manifest artifacts missing")
    if len(artifacts) > 64:
        raise _BundleError("manifest lists too many artifacts")
    seen_ids = set()
    loaded: Dict[str, Any] = {}
    for ref in artifacts:
        if not isinstance(ref, dict):
            raise _BundleError("artifact entry is not an object")
        ident = ref.get("id")
        kind = ref.get("kind")
        if not isinstance(ident, str) or not ident:
            raise _BundleError("artifact id missing")
        if ident in seen_ids:
            raise _BundleError(f"duplicate artifact id {ident!r}")
        seen_ids.add(ident)
        if kind not in REQUIRED_ARTIFACTS or ident != kind:
            raise _BundleError(
                f"artifact id {ident!r} mismatched (kind {kind!r})")
        target = _resolve_artifact(bundle, ref)
        try:
            size = target.stat().st_size
        except OSError as exc:
            raise _BundleError(
                f"artifact {ident!r} unreadable: {exc}") from exc
        want_bytes = ref.get("bytes")
        if size != want_bytes or size > contracts_module.\
                MAX_EVIDENCE_BYTES:
            raise _BundleError(
                f"artifact {ident!r} size mismatch or oversized")
        try:
            data = target.read_bytes()
        except OSError as exc:
            raise _BundleError(
                f"artifact {ident!r} unreadable: {exc}") from exc
        digest = hashlib.sha256(data).hexdigest()
        if digest != ref.get("sha256"):
            raise _BundleError(
                f"artifact {ident!r} digest mismatch: file was "
                f"substituted or corrupted")
        try:
            loaded[ident] = json.loads(data.decode("utf-8"))
        except ValueError as exc:
            raise _BundleError(
                f"artifact {ident!r} is not JSON: {exc}") from exc
    missing = [k for k in REQUIRED_ARTIFACTS if k not in loaded]
    if missing:
        raise _BundleError(f"bundle lacks artifacts: {missing}")
    snapshot = loaded["snapshot"]
    if snapshot is not None and not isinstance(snapshot, dict):
        raise _BundleError("snapshot artifact is not an object/null")
    if snapshot is not None and snapshot.get("run_id") != manifest_run:
        raise _BundleError(
            "snapshot names run "
            f"{snapshot.get('run_id')!r}, bundle is run "
            f"{manifest_run!r}")
    snapshot_ref = f"bundle:{manifest_run}:snapshot"
    if name == LEGACY_CONTRACT:
        from benchmarks import verifier as verifier_module

        expected = loaded["expected"]
        stored = expected.get("stored_name") if isinstance(
            expected, dict) else None
        evidence = verifier_module.verify_postconditions(
            snapshot=snapshot, expected_stored_name=stored,
            snapshot_ref=snapshot_ref, run_id=manifest_run,
            run_started=run_started)
        checks = tuple(
            contracts_module.CheckResult(
                check_id=c.postcondition_id, satisfied=c.satisfied,
                detail=c.detail,
                evidence_reference=snapshot_ref)
            for c in (evidence.checks or ()))
        if evidence.status == "unavailable":
            return contracts_module.VerificationResult(
                contract=name, contract_version=contracts_module.
                CONTRACT_VERSION, status="unavailable",
                all_satisfied=None, checks=checks,
                unavailable_reason=evidence.unavailable_reason or "",
                snapshot_ref=snapshot_ref)
        return contracts_module.VerificationResult(
            contract=name, contract_version=contracts_module.
            CONTRACT_VERSION, status="verified",
            all_satisfied=evidence.all_satisfied, checks=checks,
            snapshot_ref=snapshot_ref)
    return contracts_module.judge_contract(
        name, snapshot, loaded["stages"], loaded["expected"],
        run_id=manifest_run, snapshot_ref=snapshot_ref,
        run_started=run_started)


def main(argv: Optional[List[str]] = None) -> int:
    """``python -m benchmarks.bundles verify <dir> [--run-id R]``."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Verify an evidence bundle offline")
    parser.add_argument("command", choices=["verify"])
    parser.add_argument("bundle")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--run-started", default=None)
    args = parser.parse_args(argv)
    result = verify_bundle(args.bundle, run_id=args.run_id,
                           run_started=args.run_started)
    print(json.dumps(result.to_dict(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
