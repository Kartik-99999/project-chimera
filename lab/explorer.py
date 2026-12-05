"""Evidence explorer: which exact evidence supports a claim.

Builds the ordered chain claim -> support locations -> artifact
contents -> recomputation, so a numerical claim can always answer
"from what?". Chains quote values, never paraphrase them, and say
plainly where the trail ends (missing file, unparsed format,
human judgment required).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from lab import checks as checks_module
from lab.ledger import Claim


def _read_snippet(root: Path, location: str,
                  limit: int = 12) -> Dict[str, Any]:
    if "://" in location:
        return {"location": location, "kind": "url",
                "note": "external source; verify by visiting"}
    if location.startswith("/") or ".." in Path(location).parts:
        return {"location": location, "kind": "escape",
                "note": "path escapes the repository"}
    target = checks_module.resolve_artifact(root, location)
    if target is None:
        return {"location": location, "kind": "missing",
                "note": "file does not exist"}
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {"location": location, "kind": "unreadable",
                "note": str(exc)}
    lines = text.splitlines()
    node: Dict[str, Any] = {
        "location": location, "kind": "file",
        "lines": len(lines),
        "head": lines[:limit],
    }
    if target.suffix == ".json":
        try:
            data = json.loads(text)
            node["json_keys"] = sorted(data.keys())[:20] \
                if isinstance(data, dict) else type(data).__name__
        except ValueError:
            node["json_keys"] = "unparseable"
    return node


def build_chain(claim: Claim, root: Path) -> Dict[str, Any]:
    """Ordered evidence nodes behind one claim."""
    nodes = []
    for location in list(claim.support) + list(claim.artifacts):
        if any(n["location"] == location for n in nodes):
            continue
        nodes.append(_read_snippet(root, location))
    findings = checks_module.verify_claim(claim, root)
    trail_end = "complete"
    for node in nodes:
        if node["kind"] in ("missing", "escape", "unreadable"):
            trail_end = f"ends at {node['location']} ({node['kind']})"
            break
    else:
        if claim.type == "subjective-interpretation":
            trail_end = "ends at human judgment (interpretation)"
        elif any("://" in loc for loc in
                 list(claim.support) + list(claim.artifacts)):
            trail_end = "ends at external source (visit to verify)"
    return {
        "claim": {"id": claim.id, "text": claim.text,
                  "type": claim.type, "status": claim.status,
                  "method": claim.method,
                  "limitations": claim.limitations,
                  "example": claim.example,
                  "detail": claim.detail},
        "nodes": nodes,
        "findings": findings,
        "trail_end": trail_end,
    }
