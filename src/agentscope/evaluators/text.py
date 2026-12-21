"""Deterministic text-matching primitives. No models, no randomness."""

from __future__ import annotations

import re
from collections import Counter

_ARTICLES = frozenset({"a", "an", "the"})
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_NON_WORD = re.compile(r"[^\w\s.]")
_LONE_DOT = re.compile(r"(?<!\d)\.|\.(?!\d)")
_NUMBER = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")

ABSTAIN_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bnot (?:mentioned|provided|found|available|stated|specified|included|contained|given)\b",
        r"\b(?:cannot|can't|can not|unable to) (?:be )?(?:determine|find|answer|say|tell|provide)",
        r"\bno (?:information|data|mention|record|details?)\b",
        r"\b(?:don't|do not|does not|doesn't) (?:know|contain|include|have|say|mention|provide)\b",
        r"\binsufficient information\b",
        r"\bunknown\b",
    )
]


def tokens(text: str) -> list[str]:
    """Lowercase tokens with punctuation, articles and thousands separators removed."""
    t = _THOUSANDS.sub("", text.lower())
    t = _NON_WORD.sub(" ", t)
    t = _LONE_DOT.sub(" ", t)
    return [w for w in t.split() if w not in _ARTICLES]


def normalize(text: str) -> str:
    return " ".join(tokens(text))


def exact_match(prediction: str, gold: str) -> bool:
    return normalize(prediction) == normalize(gold)


def token_f1(prediction: str, gold: str) -> float:
    pred, ref = tokens(prediction), tokens(gold)
    if not pred or not ref:
        return float(pred == ref)
    overlap = sum((Counter(pred) & Counter(ref)).values())
    if overlap == 0:
        return 0.0
    precision, recall = overlap / len(pred), overlap / len(ref)
    return 2 * precision * recall / (precision + recall)


def contains(text: str, needle: str) -> bool:
    """True if ``needle`` appears in ``text`` as a whole-token phrase.

    Token-based, so '1987' does not match '19870' and 'Tolland' does not match 'Tollands'.
    """
    hay, pin = tokens(text), tokens(needle)
    if not pin:
        return False
    n = len(pin)
    return any(hay[i : i + n] == pin for i in range(len(hay) - n + 1))


def fact_recall(text: str, facts: list[str]) -> float:
    if not facts:
        return 1.0
    return sum(contains(text, f) for f in facts) / len(facts)


def last_number(text: str) -> float | None:
    """The last number mentioned, i.e. the conclusion of a chain of reasoning."""
    found = _NUMBER.findall(text)
    return float(found[-1].replace(",", "")) if found else None


def numeric_match(text: str, expected: float, tolerance: float = 0.01) -> bool:
    value = last_number(text)
    return value is not None and abs(value - expected) <= tolerance


def abstains(text: str) -> bool:
    return any(p.search(text) for p in ABSTAIN_PATTERNS)


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def sentence_count(text: str) -> int:
    stripped = text.strip()
    if not stripped:
        return 0
    return len([s for s in _SENTENCE_END.split(stripped) if s.strip()])
