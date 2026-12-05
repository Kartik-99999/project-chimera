"""Claim ledger: structured records, validated, file-backed.

Claim types separate what a claim is ABOUT: software-behavior
(code does X), experimental-data (run R measured Y),
external-literature (source S states Z), subjective-interpretation
(a judgment call). Statuses separate what SUPPORTS it:
SUPPORTED / CONTRADICTED / PARTIAL / UNVERIFIED / UNAVAILABLE.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

TYPES = ("software-behavior", "experimental-data",
         "external-literature", "subjective-interpretation")
STATUSES = ("SUPPORTED", "CONTRADICTED", "PARTIAL", "UNVERIFIED",
            "UNAVAILABLE")


@dataclass(frozen=True)
class Claim:
    id: str
    text: str
    type: str
    source: str
    support: List[str]  # repo-relative locations / URLs
    method: str
    artifacts: List[str]  # repo-relative artifact paths
    provenance: Dict[str, str]  # revision, date, producer...
    limitations: str
    status: str
    example: bool = False  # deliberately (in)consistent fixture
    recompute: Optional[Dict[str, Any]] = None  # safe re-exec spec
    detail: str = ""  # latest verification detail


REQUIRED = ("id", "text", "type", "source", "support", "method",
            "artifacts", "provenance", "limitations", "status")


def validate_claim(raw: Mapping[str, Any]) -> Claim:
    """Strict validation (ledger entries are untrusted input)."""
    if not isinstance(raw, Mapping):
        raise ValueError("claim must be an object")
    unknown = set(raw) - set(REQUIRED) - {
        "example", "recompute", "detail"}
    if unknown:
        raise ValueError(f"claim has unknown keys {sorted(unknown)}")
    for key in REQUIRED:
        if key not in raw:
            raise ValueError(f"claim missing {key!r}")
    if not isinstance(raw["id"], str) or not raw["id"].strip():
        raise ValueError("claim id must be non-empty text")
    if not isinstance(raw["text"], str) or not raw["text"].strip():
        raise ValueError("claim text must be non-empty")
    if raw["type"] not in TYPES:
        raise ValueError(f"claim type must be one of {TYPES}")
    if raw["status"] not in STATUSES:
        raise ValueError(f"claim status must be one of {STATUSES}")
    if not isinstance(raw["source"], str) or not raw["source"]:
        raise ValueError("claim source must be non-empty text")
    for key in ("support", "artifacts"):
        values = raw[key]
        if not isinstance(values, list) or not all(
                isinstance(v, str) and v for v in values):
            raise ValueError(f"claim {key} must be a list of text")
    if not isinstance(raw["method"], str) or not raw["method"]:
        raise ValueError("claim method must be non-empty text")
    if not isinstance(raw["provenance"], dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in raw["provenance"].items()):
        raise ValueError("claim provenance must map text to text")
    if not isinstance(raw["limitations"], str):
        raise ValueError("claim limitations must be text")
    recompute = raw.get("recompute")
    if recompute is not None:
        if not isinstance(recompute, dict):
            raise ValueError("recompute must be an object")
        unknown_r = set(recompute) - {"script", "args", "expect"}
        if unknown_r:
            raise ValueError(
                f"recompute has unknown keys {sorted(unknown_r)}")
        if not isinstance(recompute.get("script"), str) \
                or not recompute.get("script"):
            raise ValueError("recompute.script must be text")
        if not isinstance(recompute.get("args"), list) or not all(
                isinstance(a, str) for a in recompute["args"]):
            raise ValueError("recompute.args must be a list of text")
        if not isinstance(recompute.get("expect"), dict):
            raise ValueError("recompute.expect must be an object")
    return Claim(
        id=raw["id"].strip(), text=raw["text"],
        type=raw["type"], source=raw["source"],
        support=list(raw["support"]), method=raw["method"],
        artifacts=list(raw["artifacts"]),
        provenance=dict(raw["provenance"]),
        limitations=raw["limitations"], status=raw["status"],
        example=bool(raw.get("example", False)),
        recompute=(dict(recompute) if recompute else None),
        detail=str(raw.get("detail", "")))


class Ledger:
    """File-backed claim store (one JSON object per id)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._claims: Dict[str, Claim] = {}
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("ledger file must hold an object")
            for claim_id, record in raw.items():
                claim = validate_claim(record)
                if claim.id != claim_id:
                    raise ValueError(
                        f"ledger key {claim_id!r} != id "
                        f"{claim.id!r}")
                self._claims[claim_id] = claim

    def seed(self, records: List[Mapping[str, Any]]) -> List[str]:
        """Load seed claims (ids must be new); returns added ids."""
        with self._lock:
            added = []
            for record in records:
                claim = validate_claim(record)
                if claim.id in self._claims:
                    raise ValueError(
                        f"seed claim {claim.id!r} already present")
                self._claims[claim.id] = claim
                added.append(claim.id)
            self._save_locked()
            return added

    def save(self) -> None:
        with self._lock:
            self._save_locked()

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        blob = {cid: asdict(c) for cid, c in sorted(
            self._claims.items())}
        data = json.dumps(blob, indent=2, sort_keys=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=".claims.",
            suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(data)
            os.replace(tmp_name, self.path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def get(self, claim_id: str) -> Optional[Claim]:
        with self._lock:
            return self._claims.get(claim_id)

    def list(self, status: Optional[str] = None,
             claim_type: Optional[str] = None) -> List[Claim]:
        with self._lock:
            rows = list(self._claims.values())
        if status is not None:
            rows = [c for c in rows if c.status == status]
        if claim_type is not None:
            rows = [c for c in rows if c.type == claim_type]
        return sorted(rows, key=lambda c: c.id)

    def register(self, raw: Mapping[str, Any]) -> Claim:
        """Register a new claim (always UNVERIFIED at birth)."""
        claim = validate_claim(raw)
        with self._lock:
            if claim.id in self._claims:
                raise ValueError(
                    f"claim {claim.id!r} already registered")
            if claim.status != "UNVERIFIED":
                raise ValueError(
                    "new claims register as UNVERIFIED; verification "
                    "moves them")
            self._claims[claim.id] = claim
            self._save_locked()
            return claim

    def set_status(self, claim_id: str, status: str,
                   detail: str) -> Claim:
        """Move a claim (records the reason in `detail`)."""
        with self._lock:
            current = self._claims.get(claim_id)
            if current is None:
                raise KeyError(f"unknown claim {claim_id!r}")
            if status not in STATUSES:
                raise ValueError(f"bad status {status!r}")
            updated = Claim(
                **{**asdict(current), "status": status,
                   "detail": detail})
            self._claims[claim_id] = updated
            self._save_locked()
            return updated
