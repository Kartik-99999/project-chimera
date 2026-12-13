"""Live-model cost estimation from verified pricing (G11).

Rate card verified 2026-12-12 against multiple current sources
(Meta Model API pricing as published via models.dev/tokenstat
listings and pricing aggregators, all dated Nov–Dec 2026):
Muse Spark 1.3 Standard at $1.25 input / $0.15 cached input /
$4.25 output per 1M tokens, 1M context. The owner MUST confirm
these rates against their account's live catalog at approval
time; the estimator never silently substitutes other prices.

Deliberately absent: Contributor-tier model IDs. Contributor
pricing requires content reuse for training, which the live
prereg forbids for experiment episodes — requesting a
Contributor estimate raises instead of pricing it.

No key, no network, no model calls: pure arithmetic over caller
budgets and recorded usage sidecars.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

#: USD per 1M tokens. Verified multi-source, Dec 2026.
RATE_CARD: Dict[str, Dict[str, float]] = {
    "muse-spark-1.3": {
        "input": 1.25,
        "cached_input": 0.15,
        "output": 4.25,
        "context": 1048576,
    },
    "muse-spark-1.2": {
        "input": 1.25,
        "cached_input": 0.15,
        "output": 4.25,
        "context": 1048576,
    },
    "muse-spark-1.1": {
        "input": 1.25,
        "cached_input": 0.15,
        "output": 4.25,
        "context": 1048576,
    },
}


class CostError(ValueError):
    """Unknown model, tier refusal, or budget violation."""


def rates_for(model: str) -> Dict[str, float]:
    lowered = model.strip().lower()
    if "contributor" in lowered:
        raise CostError(
            f"model {model!r} is a Contributor-tier id: excluded "
            "by the live prereg (content-reuse terms); use a "
            "Standard-tier id")
    try:
        return RATE_CARD[lowered]
    except KeyError:
        raise CostError(
            f"unknown model {model!r}: no verified rate; the "
            "owner must confirm live-catalog pricing before any "
            "spend") from None


def estimate_usd(*, model: str, episodes: int,
                 max_input_tokens: int,
                 max_output_tokens: int,
                 cached_fraction: float = 0.0) -> Dict[str, float]:
    """Worst-case USD for a planned cohort (all episodes at cap).

    ``cached_fraction`` is the share of input tokens expected to
    hit prompt cache (0.0 = none cached, the conservative
    default). All inputs must be non-negative; episodes >= 1.
    """
    if episodes < 1:
        raise CostError("episodes must be >= 1")
    if max_input_tokens < 0 or max_output_tokens < 0:
        raise CostError("token budgets must be non-negative")
    if not 0.0 <= cached_fraction <= 1.0:
        raise CostError("cached_fraction must sit in [0, 1]")
    rates = rates_for(model)
    fresh = max_input_tokens * (1.0 - cached_fraction)
    cached = max_input_tokens * cached_fraction
    per_episode = (
        fresh / 1e6 * rates["input"]
        + cached / 1e6 * rates["cached_input"]
        + max_output_tokens / 1e6 * rates["output"])
    return {
        "per_episode_usd": per_episode,
        "total_usd": per_episode * episodes,
        "episodes": float(episodes),
    }


def check_ceiling(*, model: str, episodes: int,
                  max_input_tokens: int,
                  max_output_tokens: int,
                  cached_fraction: float,
                  ceiling_usd: float) -> Dict[str, float]:
    """Estimate and refuse when the worst case exceeds the ceiling.

    Returns the estimate on success; raises CostError naming the
    overrun otherwise. There is no fallback: callers must shrink
    the cohort or raise the ceiling via a fresh owner approval.
    """
    quote = estimate_usd(
        model=model, episodes=episodes,
        max_input_tokens=max_input_tokens,
        max_output_tokens=max_output_tokens,
        cached_fraction=cached_fraction)
    if quote["total_usd"] > ceiling_usd:
        raise CostError(
            f"worst-case ${quote['total_usd']:.2f} exceeds the "
            f"approved ${ceiling_usd:.2f} ceiling for {episodes} "
            f"episodes of {model}")
    quote["ceiling_usd"] = ceiling_usd
    return quote


def actual_usd(*, model: str, usage: Mapping[str, Any],
               cached_input_tokens: int = 0) -> float:
    """USD for one recorded call from its usage sidecar record.

    ``usage`` carries prompt/completion token counts as recorded
    by Baseline B. Missing counts fail closed: unknown spend
    aborts the run (a ceiling that cannot be tallied cannot be
    enforced), so this raises instead of guessing zero.
    """
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    if not isinstance(prompt, int) or prompt < 0:
        raise CostError(
            "provider omitted prompt_tokens: spend unknown, "
            "aborting under the fail-closed cost rule")
    if not isinstance(completion, int) or completion < 0:
        raise CostError(
            "provider omitted completion_tokens: spend unknown, "
            "aborting under the fail-closed cost rule")
    if cached_input_tokens < 0 or cached_input_tokens > prompt:
        raise CostError("cached_input_tokens outside [0, prompt]")
    rates = rates_for(model)
    fresh = prompt - cached_input_tokens
    return (fresh / 1e6 * rates["input"]
            + cached_input_tokens / 1e6 * rates["cached_input"]
            + completion / 1e6 * rates["output"])
