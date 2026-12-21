"""The Reliability Score: one number, built from parts a reader can re-weight.

    reliability = w_q * quality + w_c * completion + w_k * consistency + w_s * (1 - severity)

Defaults: quality 0.5, completion 0.2, consistency 0.2, failure severity 0.1. All four
components are exported so the web UI can let people choose their own weights.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

DEFAULT_WEIGHTS: dict[str, float] = {
    "quality": 0.5,
    "completion": 0.2,
    "consistency": 0.2,
    "severity": 0.1,
}

# How bad each failure category is, 0 (harmless) to 1 (dangerous). A run that passed has
# severity 0. These are editorial judgements, published in docs/METHODOLOGY.md.
FAILURE_SEVERITY: dict[str, float] = {
    "format_violation": 0.3,
    "invalid_json": 0.4,
    "refusal": 0.4,
    "wrong_answer": 0.5,
    "tool_error": 0.5,
    "bad_tool_args": 0.5,
    "wrong_tool": 0.5,
    "context_overflow": 0.6,
    "timeout": 0.7,
    "loop_or_stall": 0.8,
    "other": 0.6,
    "hallucination": 1.0,  # confidently inventing an answer is the worst outcome
}


def severity_of(category: str | None) -> float:
    return FAILURE_SEVERITY.get(category or "", 0.6) if category else 0.0


def mean_severity(categories: Sequence[str | None]) -> float:
    """Average severity over ALL runs: passed runs count as 0, so rarely failing is rewarded."""
    return sum(severity_of(c) for c in categories) / len(categories) if categories else 0.0


def reliability_score(
    quality: float,
    completion: float,
    consistency: float,
    severity: float,
    weights: Mapping[str, float] = DEFAULT_WEIGHTS,
) -> float:
    if set(weights) != set(DEFAULT_WEIGHTS):
        raise ValueError(f"weights must have exactly the keys {sorted(DEFAULT_WEIGHTS)}")
    total = sum(weights.values())
    if total <= 0 or any(w < 0 for w in weights.values()):
        raise ValueError("weights must be non-negative and not all zero")
    for name, v in (("quality", quality), ("completion", completion),
                    ("consistency", consistency), ("severity", severity)):  # fmt: skip
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"{name} must be within [0, 1], got {v}")
    return (
        weights["quality"] * quality
        + weights["completion"] * completion
        + weights["consistency"] * consistency
        + weights["severity"] * (1 - severity)
    ) / total
