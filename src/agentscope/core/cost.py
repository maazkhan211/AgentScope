"""Token cost calculation.

Prices are USD per 1,000,000 tokens. Local models have price 0, so a local run
always costs exactly $0.
"""

from __future__ import annotations

from decimal import Decimal

_MILLION = Decimal(1_000_000)


def compute_cost_usd(
    input_tokens: int,
    output_tokens: int,
    price_in_per_mtok: float,
    price_out_per_mtok: float,
) -> float:
    """Return the cost in USD for one call.

    Uses Decimal internally so repeated sums do not drift, then returns a float
    for storage. Negative token counts or prices are programming errors.
    """
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("token counts must be non-negative")
    if price_in_per_mtok < 0 or price_out_per_mtok < 0:
        raise ValueError("prices must be non-negative")

    cost = (
        Decimal(input_tokens) * Decimal(str(price_in_per_mtok))
        + Decimal(output_tokens) * Decimal(str(price_out_per_mtok))
    ) / _MILLION
    return float(cost)
