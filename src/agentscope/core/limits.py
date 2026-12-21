"""Per-run safety limits. Defaults are deliberately strict: free to run, bounded in time."""

from __future__ import annotations

from dataclasses import dataclass


class BudgetExceeded(Exception):
    """Raised when a run would exceed its cost budget."""


@dataclass(frozen=True)
class RunLimits:
    """Hard limits applied to every run.

    ``max_cost_usd``: ``0.0`` means "free only": any model with a non-zero price is refused
    before its first call. ``None`` means unlimited (opt-in, e.g. your own API key).
    """

    timeout_s: float = 120.0
    max_steps: int = 12
    max_cost_usd: float | None = 0.0
    max_output_tokens: int | None = 1024

    def __post_init__(self) -> None:
        if self.timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        if self.max_steps < 1:
            raise ValueError("max_steps must be at least 1")
        if self.max_cost_usd is not None and self.max_cost_usd < 0:
            raise ValueError("max_cost_usd must be non-negative or None")
