"""Small, dependency-free statistics: percentiles and bootstrap confidence intervals."""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Mapping, Sequence

DEFAULT_RESAMPLES = 2000


def percentile(values: Sequence[float], q: float) -> float | None:
    """Linear-interpolated percentile (``q`` in 0..100). ``None`` for empty input."""
    if not values:
        return None
    if not 0 <= q <= 100:
        raise ValueError("q must be between 0 and 100")
    xs = sorted(values)
    pos = (len(xs) - 1) * q / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def seed_from(*parts: object) -> int:
    """Stable seed from a group's identity, so every export gives byte-identical intervals."""
    digest = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:8], "big")


def bootstrap_ci(
    values: Sequence[float],
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = 0.95,
) -> tuple[float, float] | None:
    """Percentile bootstrap CI for the mean. ``values`` should be one number per *case*.

    Returns ``None`` when there are fewer than 2 values, because one case says nothing about
    uncertainty and a zero-width interval would be a lie.
    """
    return stratified_bootstrap_ci({"all": list(values)}, seed=seed, resamples=resamples,
                                    confidence=confidence)  # fmt: skip


def stratified_bootstrap_ci(
    strata: Mapping[str, Sequence[float]],
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = 0.95,
) -> tuple[float, float] | None:
    """CI for the mean of per-stratum means, resampling cases within each stratum.

    Used for an agent's overall score: every task counts equally, and uncertainty comes from the
    cases inside each task.
    """
    groups = [list(v) for v in strata.values() if len(v) > 0]
    if not groups or any(len(g) < 2 for g in groups):
        return None
    rng = random.Random(seed)
    means = []
    for _ in range(resamples):
        stratum_means = []
        for g in groups:
            n = len(g)
            stratum_means.append(sum(g[rng.randrange(n)] for _ in range(n)) / n)
        means.append(sum(stratum_means) / len(stratum_means))
    alpha = (1 - confidence) / 2
    lo, hi = percentile(means, alpha * 100), percentile(means, (1 - alpha) * 100)
    assert lo is not None and hi is not None
    return lo, hi
