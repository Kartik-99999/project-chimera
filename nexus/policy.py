"""Model selection, budgets, and change attribution.

A run pins one provider; an ordered fallback chain may replace it
on provider failure — every change is logged with its reason, and
measured (frozen) runs forbid fallback outright instead of
silently swapping the model under the measurement. Budgets bound
steps, wall time, tokens, and cost; exhaustion is a deterministic
terminal state, never a hang or an overrun.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from nexus.providers import ProviderAdapter


class BudgetExhaustedError(Exception):
    """A run budget ran out (deterministic terminal state)."""


class FallbackRefusedError(Exception):
    """A frozen run may not change models (loud, never silent)."""


@dataclass
class Budget:
    max_steps: int = 25
    max_time_s: float = 600.0
    max_tokens: int = 100000
    max_cost_usd: float = 1.0
    cost_per_1k_tokens: float = 0.001

    def __post_init__(self) -> None:
        if not isinstance(self.max_steps, int) or self.max_steps < 1:
            raise BudgetExhaustedError("max_steps must be >= 1")
        for name in ("max_time_s", "max_tokens", "max_cost_usd",
                     "cost_per_1k_tokens"):
            if float(getattr(self, name)) < 0:
                raise BudgetExhaustedError(f"{name} must be >= 0")


@dataclass
class UsageLedger:
    steps: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    elapsed_s: float = 0.0
    calls: List[Dict[str, Any]] = field(default_factory=list)

    def record_call(self, provider: str, model: str,
                    prompt_tokens: Optional[int],
                    completion_tokens: Optional[int],
                    cost_per_1k: float, elapsed_s: float) -> None:
        used = (prompt_tokens or 0) + (completion_tokens or 0)
        self.tokens += used
        self.cost_usd += used / 1000.0 * cost_per_1k
        self.elapsed_s += elapsed_s
        self.calls.append({
            "provider": provider, "model": model,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "elapsed_s": round(elapsed_s, 3)})

    def check(self, budget: Budget) -> None:
        if self.steps >= budget.max_steps:
            raise BudgetExhaustedError(
                f"step budget exhausted ({self.steps}/"
                f"{budget.max_steps})")
        if self.elapsed_s >= budget.max_time_s:
            raise BudgetExhaustedError(
                f"time budget exhausted ({self.elapsed_s:.1f}s/"
                f"{budget.max_time_s}s)")
        if self.tokens >= budget.max_tokens:
            raise BudgetExhaustedError(
                f"token budget exhausted ({self.tokens}/"
                f"{budget.max_tokens})")
        if self.cost_usd >= budget.max_cost_usd:
            raise BudgetExhaustedError(
                f"cost budget exhausted (${self.cost_usd:.4f}/"
                f"${budget.max_cost_usd:.2f})")


@dataclass
class SelectionPolicy:
    """Pinned provider + ordered fallback + change log.

    ``frozen=True`` marks a measured run: fallback is refused with
    FallbackRefusedError so no measurement ever silently changes
    model or prompt mid-run.
    """

    primary: ProviderAdapter
    fallbacks: List[ProviderAdapter] = field(default_factory=list)
    frozen: bool = False

    def __post_init__(self) -> None:
        self._index = 0
        self._chain = [self.primary] + list(self.fallbacks)
        self.changes: List[Dict[str, Any]] = [{
            "from": None, "to": self._describe(self.primary),
            "reason": "run pinned", "step": 0}]

    @staticmethod
    def _describe(adapter: ProviderAdapter) -> str:
        return f"{adapter.name}/{adapter.model}"

    @property
    def current(self) -> ProviderAdapter:
        return self._chain[self._index]

    def failover(self, reason: str, step: int) -> ProviderAdapter:
        if self.frozen:
            raise FallbackRefusedError(
                f"frozen run may not fail over ({reason})")
        if self._index + 1 >= len(self._chain):
            raise FallbackRefusedError(
                f"no fallback left ({reason})")
        left = self._describe(self._chain[self._index])
        self._index += 1
        arrived = self._describe(self._chain[self._index])
        self.changes.append({"from": left, "to": arrived,
                             "reason": reason, "step": step})
        return self._chain[self._index]
