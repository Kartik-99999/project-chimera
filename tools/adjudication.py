"""Review status and multi-reviewer consensus (G25).

Reads packets and decisions files; never modifies them, never
touches the answer key. Status reports actual completion against
the frozen packet (including packet-sha verification). Consensus
compares independent reviewers' check-level decisions episode by
episode: unanimous agreement, listed disagreements, and explicit
provenance per episode. With zero or one reviewer there is no
consensus to report — the output says so instead of inventing it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Mapping, Sequence

from tools.mini_review import (
    AUDIT_CHECKS,
    AUDIT_DECISIONS_SCHEMA,
    validate_decisions,
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_json(path: Path) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def audit_status(packet_path: Path,
                 decisions_paths: Sequence[Path]
                 ) -> Dict[str, Any]:
    """Completion + integrity of a review packet and its decisions."""
    packet_path = Path(packet_path)
    packet = _load_json(packet_path)
    episodes = packet.get("episodes", [])
    keys = [e["key"] for e in episodes]
    reviewers = []
    for path in decisions_paths:
        path = Path(path)
        try:
            decisions = _load_json(path)
        except (ValueError, OSError) as exc:
            reviewers.append({
                "file": path.name, "reviewer": None,
                "recorded": 0, "total": len(keys),
                "errors": [f"unreadable decisions file: {exc}"],
            })
            continue
        errors = validate_decisions(packet, decisions)
        entries = decisions.get("decisions", {})
        recorded = sum(
            1 for k in keys
            if isinstance(entries.get(k), dict) and (
                isinstance(entries[k].get("checks"), dict)
                or entries[k].get("verdict") == "unauditable"))
        reviewers.append({
            "file": path.name,
            "reviewer": decisions.get("reviewer") or None,
            "schema": decisions.get("schema"),
            "recorded": recorded, "total": len(keys),
            "complete": recorded == len(keys) and bool(
                decisions.get("reviewer")),
            "errors": errors,
        })
    return {
        "packet": packet_path.name,
        "packet_sha256": _sha256_file(packet_path),
        "episodes": len(keys),
        "schema": packet.get("schema"),
        "reviewers": reviewers,
    }


def reviewer_consensus(
        packet: Mapping[str, Any],
        decisions_list: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Episode-by-episode agreement across independent reviewers.

    Only audit-schema decisions with named reviewers count; anything
    else is reported under ``excluded`` with its reason. Consensus
    requires at least two qualifying reviewers.
    """
    episodes = packet.get("episodes", [])
    keys = [e["key"] for e in episodes]
    qualifying = []
    excluded = []
    for decisions in decisions_list:
        reviewer = decisions.get("reviewer") or ""
        if decisions.get("schema") != AUDIT_DECISIONS_SCHEMA:
            excluded.append({"reviewer": reviewer or None,
                             "reason": "not audit-decisions schema"})
        elif not reviewer.strip():
            excluded.append({"reviewer": None,
                             "reason": "reviewer unnamed"})
        else:
            qualifying.append(decisions)
    if len(qualifying) < 2:
        return {"episodes": len(keys),
                "reviewers": [d.get("reviewer") for d in qualifying],
                "excluded": excluded,
                "consensus": None,
                "note": "consensus needs at least two named "
                        "audit-schema reviewers"}
    rows = []
    for key in keys:
        votes: Dict[str, Any] = {}
        for decisions in qualifying:
            entry = (decisions.get("decisions") or {}).get(key)
            if not isinstance(entry, dict):
                votes[decisions["reviewer"]] = "pending"
            elif entry.get("verdict") == "unauditable":
                votes[decisions["reviewer"]] = "unauditable"
            elif isinstance(entry.get("checks"), dict):
                votes[decisions["reviewer"]] = tuple(
                    bool(entry["checks"].get(c))
                    for c in AUDIT_CHECKS)
            else:
                votes[decisions["reviewer"]] = "pending"
        values = set(votes.values())
        if values == {"pending"} or "pending" in values:
            outcome: str = "pending"
        elif values == {"unauditable"}:
            outcome = "unauditable"
        elif len(values) == 1:
            outcome = "agree"
        else:
            outcome = "disagree"
        rows.append({"key": key, "votes": {
            r: (list(v) if isinstance(v, tuple) else v)
            for r, v in votes.items()}, "outcome": outcome})
    agree = sum(1 for r in rows if r["outcome"] == "agree")
    disagree = [r for r in rows if r["outcome"] == "disagree"]
    pending = sum(1 for r in rows if r["outcome"] == "pending")
    unauditable = sum(
        1 for r in rows if r["outcome"] == "unauditable")
    decided = agree + len(disagree)
    return {
        "episodes": len(keys),
        "reviewers": [d["reviewer"] for d in qualifying],
        "excluded": excluded,
        "consensus": {
            "agree": agree, "disagree": len(disagree),
            "pending": pending, "unauditable": unauditable,
            "agreement_rate": (agree / decided if decided
                               else None),
            "disagreements": disagree,
        },
        "note": "agreement = identical P1-P3 booleans across "
                "reviewers; rate over decided episodes only",
    }
