"""Approval-gated live-model experiment runner (G11, BLOCKED path).

Nothing here runs without BOTH an owner approval file AND a
``MODEL_API_KEY`` in the process environment. There is no
``--api-key`` flag, no key-in-file, no model fallback, and no
ceiling override: any gap refuses before the first browser
launches or the first token is bought.

Usage:
  python3 run_live.py --approval APPROVAL.json --estimate-only
  python3 run_live.py --approval APPROVAL.json --execute

``--estimate-only`` needs no key and buys nothing: it validates
the approval and prints the worst-case quote. ``--execute``
additionally requires the key and re-checks the ceiling, then
STOPS at the prepared-path boundary: cell execution will be
wired here only after owner approval (Baseline B cells with
per-episode token budgets and a running spend tally from
recorded usage; missing usage aborts under the fail-closed cost
rule; a projected ceiling breach cancels the rest, with spend
already incurred reported, never hidden). Today ``--execute``
proves the gate chain and exits; it creates no client and buys
no tokens.

Episode flow per cell reuses the production path: Baseline B
(``benchmarks.baseline_b.run_model``) drives, the harness
captures an independent snapshot, the contract judges, and the
oracle labels. Model versions, exact prompts, response metadata,
usage, failures, and computed spend land in meta.json.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Mapping

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import cost as cost_module  # noqa: E402


class ApprovalError(ValueError):
    """The approval file is missing, malformed, or insufficient."""


REQUIRED_FIELDS = (
    "provider",
    "model",
    "spend_ceiling_usd",
    "max_episodes",
    "max_input_tokens_per_episode",
    "max_output_tokens_per_episode",
    "cached_fraction_assumed",
    "data_scope",
    "stop_conditions",
    "approved_by",
    "approved_at",
    "rates_confirmed_from",
)


def load_approval(path: Path) -> Dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        raise ApprovalError(
            f"approval file not readable: {path}") from None
    try:
        approval = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ApprovalError(
            f"approval file is not JSON: {exc}") from None
    if not isinstance(approval, dict):
        raise ApprovalError("approval file must hold one JSON object")
    missing = [f for f in REQUIRED_FIELDS if f not in approval]
    if missing:
        raise ApprovalError(
            f"approval file misses required fields: "
            f"{', '.join(missing)}")
    # The approval must never carry the key itself.
    blob = raw.lower()
    if "model_api_key" in blob or "api_key" in blob:
        raise ApprovalError(
            "approval file must not contain API key material")
    if not isinstance(approval["spend_ceiling_usd"], (int, float)) \
            or approval["spend_ceiling_usd"] <= 0:
        raise ApprovalError("spend_ceiling_usd must be positive")
    if not isinstance(approval["max_episodes"], int) \
            or approval["max_episodes"] < 1:
        raise ApprovalError("max_episodes must be an int >= 1")
    for field in ("max_input_tokens_per_episode",
                  "max_output_tokens_per_episode"):
        if not isinstance(approval[field], int) \
                or approval[field] < 1:
            raise ApprovalError(f"{field} must be an int >= 1")
    frac = approval["cached_fraction_assumed"]
    if not isinstance(frac, (int, float)) \
            or not 0.0 <= frac <= 1.0:
        raise ApprovalError(
            "cached_fraction_assumed must sit in [0, 1]")
    if approval["provider"] != "meta-model-api":
        raise ApprovalError(
            f"unsupported provider {approval['provider']!r}: this "
            "runner only drives the Meta Model API path")
    # Unknown model / Contributor tier refusal surfaces here, so
    # --estimate-only needs no key to reject a bad model id.
    cost_module.rates_for(approval["model"])
    return approval


def approval_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def quote_for(approval: Mapping[str, Any]) -> Dict[str, float]:
    return cost_module.check_ceiling(
        model=approval["model"],
        episodes=approval["max_episodes"],
        max_input_tokens=approval["max_input_tokens_per_episode"],
        max_output_tokens=approval["max_output_tokens_per_episode"],
        cached_fraction=float(approval["cached_fraction_assumed"]),
        ceiling_usd=float(approval["spend_ceiling_usd"]))


def require_key(env: Mapping[str, str]) -> None:
    if not (env.get("MODEL_API_KEY") or "").strip():
        raise ApprovalError(
            "MODEL_API_KEY absent from the process environment: "
            "live execution is BLOCKED until the owner provides "
            "credentials (never pass a key on the command line)")


def tally_spend(model: str, calls: Any) -> float:
    """Sum recorded-call spend; fail closed on missing usage."""
    total = 0.0
    for call in calls:
        total += cost_module.actual_usd(
            model=model, usage=call,
            cached_input_tokens=int(
                call.get("cached_input_tokens", 0) or 0))
    return total


def main(argv: Any) -> int:
    args = list(argv)
    approval_path: Path | None = None
    estimate_only = False
    execute = False
    rest = []
    i = 0
    while i < len(args):
        if args[i] == "--approval" and i + 1 < len(args):
            approval_path = Path(args[i + 1])
            i += 2
        elif args[i] == "--estimate-only":
            estimate_only = True
            i += 1
        elif args[i] == "--execute":
            execute = True
            i += 1
        else:
            rest.append(args[i])
            i += 1
    if rest or approval_path is None or estimate_only == execute:
        print("usage: run_live.py --approval APPROVAL.json "
              "(--estimate-only | --execute)",
              file=sys.stderr)
        return 2
    try:
        approval = load_approval(approval_path)
        quote = quote_for(approval)
    except (ApprovalError, cost_module.CostError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({
        "approval_sha256": approval_sha256(approval_path),
        "model": approval["model"],
        "quote_usd": quote,
    }, indent=2, sort_keys=True))
    if estimate_only:
        return 0
    try:
        require_key(os.environ)
    except ApprovalError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print("credential present; live execution would start here "
          "under the approved ceilings (no mock execution is "
          "performed by this path).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
