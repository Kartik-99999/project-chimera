"""Portable execution and verification receipts (G09).

A receipt is a canonical, versioned JSON document attesting what the
workbench RECORDED about one run: task/run IDs, a non-sensitive
claim, execution state, contract/version, verifier result and
per-condition outcomes, the evidence manifest root + digests,
policy decisions, signer identity (if signed), code revision, and
timestamps. Receipts are self-contained: verification needs only
the receipt bytes plus (for signed receipts) the shared key.

Cryptography: HMAC-SHA256 from the standard library (established
primitive, no novel construction, zero new dependencies). The trust
model is operator-local: the signing key lives on the OPERATOR's
machine (env ``CHIMERA_SIGNING_KEY`` or a key file), is NEVER in
the repository or the agent worker, and is shared out-of-band with
whoever must verify. Workers emit UNSIGNED receipts; signing is a
separate operator step (``receipts sign``). Ed25519 is the
documented upgrade path when third-party public verification is
needed — the ``alg`` field versions the choice.

Key trust, rotation, revocation (operator runbook, enforced by
convention + verifier behavior):

- Trust: a key ID (``kid``) is trusted iff the verifier operator
  configured it. Unknown kids verify as UNVERIFIABLE, never valid.
- Rotation: mint ``kid-N+1``, sign new receipts with it, keep
  ``kid-N`` configured until its receipts age out, then remove it.
- Revocation: remove the kid from the verifier's key set; every
  receipt under it becomes UNVERIFIABLE (explicitly reported).

Redacted export drops human-readable details (check details, error
text) and records exactly what was withheld plus the resulting
limits: redacted receipts prove outcomes, not reasons.

A valid receipt attests the WORKBENCH's record — it says nothing
about the truth of any underlying external-world claim. The
verifier reports this scope on every validation.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

_KEY_FILE_CAP = 8192


def _atomic_write_text(path: str, text: str) -> None:
    """Write a receipt file atomically (tmp + rename).

    A crash mid-write must never leave a truncated receipt that
    verifies: readers see the old file or the new file, nothing
    in between.
    """
    target = Path(path)
    tmp = target.parent / (target.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)

#: Receipt schema version. Readers reject anything else.
RECEIPT_VERSION = 1

#: Signing algorithms this reader accepts.
SIGNING_ALGS = ("hmac-sha256",)

_SENSITIVE_DETAIL_KEYS = ("detail", "error")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_json(payload: Any) -> bytes:
    """Canonical bytes for signing/digesting (fixed forever)."""
    return json.dumps(payload, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":")).encode("utf-8")


class ReceiptError(ValueError):
    """A receipt cannot be built, signed, or parsed."""


def code_revision(root: Any = None) -> str:
    """Best-effort git HEAD, else \"unknown\" (never raises)."""
    import subprocess

    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(root or Path(__file__).resolve().parent.parent),
            check=True, capture_output=True, text=True,
            timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001 — recorded, not fatal
        return "unknown"


def build_receipt(*, task_id: str, run_id: str, claim: str,
                  status: str, verdict: str,
                  error_type: Optional[str] = None,
                  error: Optional[str] = None,
                  contract: Optional[str] = None,
                  contract_version: Optional[int] = None,
                  checks: Optional[List[Mapping[str, Any]]] = None,
                  all_satisfied: Optional[bool] = None,
                  evidence_root: Optional[str] = None,
                  evidence_digests: Optional[Mapping[str, str]] = None,
                  policy_decisions: Optional[List[Mapping[str, Any]]] = None,
                  started_at: Optional[str] = None,
                  completed_at: Optional[str] = None,
                  origin: Optional[str] = None,
                  redact: bool = False) -> Dict[str, Any]:
    """Build an UNSIGNED receipt from a finished run's record.

    ``claim`` must already be non-sensitive (callers pass verdict
    summaries, never raw input). With ``redact=True``, check
    details and error text are withheld and listed as such.
    Raises ReceiptError on malformed inputs (never silently).
    """
    for name, value in (("task_id", task_id), ("run_id", run_id),
                        ("claim", claim), ("status", status),
                        ("verdict", verdict)):
        if not isinstance(value, str) or not value:
            raise ReceiptError(f"receipt needs a {name}")
    if contract is not None and not isinstance(contract, str):
        raise ReceiptError("contract must be a string or null")
    normalized_checks = []
    for check in checks or []:
        if not isinstance(check, Mapping):
            raise ReceiptError("checks must be objects")
        check_id = check.get("check_id")
        satisfied = check.get("satisfied")
        if not isinstance(check_id, str) or not check_id:
            raise ReceiptError("checks need string check_ids")
        if satisfied not in (True, False, None):
            raise ReceiptError("check satisfied must be bool/null")
        entry: Dict[str, Any] = {"check_id": check_id,
                                 "satisfied": satisfied}
        if not redact:
            detail = check.get("detail", "")
            entry["detail"] = detail if isinstance(detail, str) \
                else str(detail)
        normalized_checks.append(entry)
    withheld: List[str] = []
    if redact:
        withheld = ["check details", "error text"]
    receipt = {
        "receipt_version": RECEIPT_VERSION,
        "task_id": task_id,
        "run_id": run_id,
        "claim": claim,
        "execution": {
            "status": status,
            "error_type": error_type,
            "error": None if redact else error,
        },
        "contract": {"name": contract, "version": contract_version},
        "verification": {
            "verdict": verdict,
            "all_satisfied": all_satisfied,
            "checks": normalized_checks,
        },
        "evidence": {
            "manifest_root": evidence_root,
            "digests": dict(evidence_digests or {}),
        },
        "policy_decisions": [dict(d) for d in (policy_decisions or [])],
        "origin": origin,
        "code_revision": code_revision(),
        "started_at": started_at,
        "completed_at": completed_at,
        "issued_at": utcnow(),
        "redacted": redact,
        "withheld": withheld,
        "limits": ("redacted receipts prove outcomes, not reasons"
                   if redact else ""),
        "signer": None,
        "signature": None,
    }
    return receipt


def sign_receipt(receipt: Mapping[str, Any], key: bytes,
                 key_id: str) -> Dict[str, Any]:
    """Sign an unsigned receipt with an operator HMAC key.

    Returns a NEW receipt (input untouched). Refuses to re-sign or
    to sign receipts that already carry a signature.
    """
    if not isinstance(receipt, Mapping):
        raise ReceiptError("receipt must be an object")
    if receipt.get("signature") is not None:
        raise ReceiptError("receipt is already signed")
    if not isinstance(key, (bytes, bytearray)) or len(key) < 16:
        raise ReceiptError("signing key must be >= 128 bits")
    if not isinstance(key_id, str) or not key_id:
        raise ReceiptError("signer needs a key id")
    signed = dict(receipt)
    signed["signer"] = {"alg": "hmac-sha256", "kid": key_id}
    signed["signature"] = None
    mac = hmac.new(bytes(key), canonical_json(signed),
                   hashlib.sha256).hexdigest()
    signed["signature"] = mac
    return signed


def redact_receipt(receipt: Mapping[str, Any]) -> Dict[str, Any]:
    """Derive a redacted export: outcomes without reasons.

    Drops check details and error text, records exactly what was
    withheld plus the resulting limits, and STRIPS any signature
    (content changed — re-sign explicitly if needed). The redacted
    copy names the original signature so holders can correlate.
    """
    if not isinstance(receipt, Mapping):
        raise ReceiptError("receipt must be an object")
    if receipt.get("receipt_version") != RECEIPT_VERSION:
        raise ReceiptError(
            f"unsupported receipt version "
            f"{receipt.get('receipt_version')!r}")
    redacted = json.loads(json.dumps(dict(receipt)))
    for check in redacted.get("verification", {}).get("checks", []):
        if isinstance(check, dict):
            check.pop("detail", None)
    execution = redacted.get("execution")
    if isinstance(execution, dict):
        execution.pop("error", None)
    redacted["redacted"] = True
    redacted["withheld"] = sorted(set(
        redacted.get("withheld", [])
        + ["check details", "error text"]))
    redacted["limits"] = ("redacted receipts prove outcomes, "
                          "not reasons")
    redacted["redacted_from"] = redacted.get("signature")
    redacted["signer"] = None
    redacted["signature"] = None
    return redacted


def verify_receipt(receipt: Any,
                   keys: Optional[Mapping[str, bytes]] = None
                   ) -> Dict[str, Any]:
    """Validate a receipt offline. Never raises; returns a report::

        {"valid": bool, "status": signed-valid | signed-invalid |
                   unsigned | unverifiable | malformed,
         "reason": str, "receipt": <normalized or None>}

    - malformed: not a receipt at all (bad shape/version).
    - unsigned: structurally sound, no signature. Integrity rests
      on the evidence digests alone; ORIGIN IS UNAUTHENTICATED —
      reported explicitly and never valid.
    - signed-valid: signature verifies under a configured key.
      The ONLY valid outcome.
    - signed-invalid: well-formed signature that does NOT verify
      (mutated content or wrong key).
    - unverifiable: signed under an unknown key id or algorithm.

    A valid report attests the workbench's record ONLY — never the
    truth of an underlying external-world claim (repeated in every
    reason so CLI/SDK/UI surfaces all carry it).
    """
    scope = ("scope: this attests the workbench's record, not the "
             "truth of any external-world claim")
    if not isinstance(receipt, Mapping):
        return _report(False, "malformed",
                       f"receipt is not an object; {scope}", None)
    version = receipt.get("receipt_version")
    if version != RECEIPT_VERSION:
        return _report(False, "malformed",
                       f"unsupported receipt version {version!r}; "
                       f"this reader: {RECEIPT_VERSION}; {scope}",
                       None)
    for key in ("task_id", "run_id", "claim", "execution",
                "verification", "evidence"):
        if key not in receipt:
            return _report(False, "malformed",
                           f"receipt lacks {key!r}; {scope}", None)
    signature = receipt.get("signature")
    signer = receipt.get("signer")
    if signature is None:
        if signer is not None:
            return _report(False, "malformed",
                           f"signer without signature; {scope}",
                           None)
        return _report(False, "unsigned",
                       "unsigned receipt: structure sound, origin "
                       f"unauthenticated (no signature was checked, "
                       f"because none exists); {scope}",
                       dict(receipt))
    if not isinstance(signer, Mapping):
        return _report(False, "malformed",
                       f"signature without signer; {scope}", None)
    alg = signer.get("alg")
    kid = signer.get("kid")
    if alg not in SIGNING_ALGS:
        return _report(False, "unverifiable",
                       f"unsupported signing algorithm {alg!r}; "
                       f"{scope}", None)
    if not isinstance(kid, str) or not kid:
        return _report(False, "malformed",
                       f"signer lacks key id; {scope}", None)
    key = (keys or {}).get(kid)
    if key is None:
        return _report(False, "unverifiable",
                       f"unknown signing key {kid!r} (untrusted, "
                       f"rotated, or revoked); {scope}", None)
    if not isinstance(key, (bytes, bytearray)):
        return _report(False, "unverifiable",
                       f"key {kid!r} is malformed; {scope}", None)
    unsigned = dict(receipt)
    unsigned["signature"] = None
    expect = hmac.new(bytes(key), canonical_json(unsigned),
                      hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expect, signature):
        return _report(False, "signed-invalid",
                       "signature does not verify: content mutated "
                       f"or wrong key; {scope}", None)
    return _report(True, "signed-valid",
                   f"signed by {kid} ({alg}); {scope}",
                   dict(receipt))


def _report(valid: bool, status: str, reason: str,
            receipt: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return {"valid": valid, "status": status, "reason": reason,
            "receipt": receipt}


def load_key(source: str) -> Tuple[str, bytes]:
    """Load an operator key from ``kid:hex`` or ``@/path`` (hex file).

    Keys never live in the repo or the worker: the operator passes
    them to the signing/verify CLI only.
    """
    if source.startswith("@"):
        try:
            with open(source[1:], "rb") as handle:
                blob = handle.read(_KEY_FILE_CAP + 1)
        except OSError as exc:
            raise ReceiptError(
                f"cannot read key file: {exc}") from exc
        if len(blob) > _KEY_FILE_CAP:
            raise ReceiptError("key file exceeds size cap")
        try:
            text = blob.decode("utf-8").strip()
        except ValueError as exc:
            raise ReceiptError(
                "key file is not UTF-8 text") from exc
        if ":" not in text:
            raise ReceiptError("key file must contain kid:hex")
        kid, _, hexkey = text.partition(":")
    else:
        if ":" not in source:
            raise ReceiptError("key must be kid:hex or @/path")
        kid, _, hexkey = source.partition(":")
    kid, hexkey = kid.strip(), hexkey.strip()
    if not kid:
        raise ReceiptError("key needs an id")
    try:
        key = bytes.fromhex(hexkey)
    except ValueError as exc:
        raise ReceiptError("key is not hex") from exc
    if len(key) < 16:
        raise ReceiptError("key must be >= 128 bits")
    return kid, key


def main(argv: Any = None) -> int:
    """``receipts show|sign|redact|verify``. Exit 0 ok / 1 invalid /
    2 usage / 3 error (verify exits 1 unless signed-valid)."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="receipts",
        description="Build-free receipt tools: the worker emits "
                    "unsigned receipts; operators sign and verify.")
    sub = parser.add_subparsers(dest="command", required=True)
    p_show = sub.add_parser("show", help="render a receipt readably")
    p_show.add_argument("receipt")
    p_sign = sub.add_parser("sign", help="sign with an operator key")
    p_sign.add_argument("receipt")
    p_sign.add_argument("--key", required=True,
                        help="kid:hex or @/path/to/keyfile")
    p_sign.add_argument("-o", "--output", default=None)
    p_redact = sub.add_parser("redact",
                              help="export a redacted copy "
                                   "(unsigned; re-sign after)")
    p_redact.add_argument("receipt")
    p_redact.add_argument("-o", "--output", default=None)
    p_verify = sub.add_parser("verify",
                              help="validate offline (fresh verifier)")
    p_verify.add_argument("receipt")
    p_verify.add_argument("--key", action="append", default=[],
                          help="trusted kid:hex or @path "
                               "(repeatable)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code == 2 else int(exc.code or 0)

    def _read(path: str) -> Any:
        try:
            with open(path, "rb") as fh:
                data = fh.read(8 * 1024 * 1024 + 1)
        except OSError as exc:
            print(f"receipts: error: cannot read {path}: {exc}")
            raise SystemExit(3) from exc
        if len(data) > 8 * 1024 * 1024:
            print(f"receipts: error: {path} exceeds size cap")
            raise SystemExit(3)
        try:
            return json.loads(data.decode("utf-8"))
        except ValueError as exc:
            print(f"receipts: error: {path} is not JSON: {exc}")
            raise SystemExit(3)

    if args.command == "show":
        doc = _read(args.receipt)
        print(json.dumps(doc, indent=2, sort_keys=True))
        return 0
    if args.command == "redact":
        doc = _read(args.receipt)
        try:
            out = redact_receipt(doc)
        except ReceiptError as exc:
            print(f"receipts: error: {exc}")
            return 3
        text = json.dumps(out, indent=2, sort_keys=True)
        if args.output:
            _atomic_write_text(args.output, text)
        else:
            print(text)
        return 0
    if args.command == "sign":
        doc = _read(args.receipt)
        try:
            kid, key = load_key(args.key)
            signed = sign_receipt(doc, key, kid)
        except ReceiptError as exc:
            print(f"receipts: error: {exc}")
            return 3
        out = json.dumps(signed, indent=2, sort_keys=True)
        if args.output:
            _atomic_write_text(args.output, out)
        else:
            print(out)
        return 0
    doc = _read(args.receipt)
    keys = {}
    for source in args.key:
        try:
            kid, key = load_key(source)
        except ReceiptError as exc:
            print(f"receipts: error: bad key: {exc}")
            return 3
        keys[kid] = key
    report = verify_receipt(doc, keys)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
