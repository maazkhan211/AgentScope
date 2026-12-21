from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentscope.evaluators import text as T


@pytest.mark.parametrize(
    ("a", "b"),
    [("The Answer.", "answer"), ("1,250", "1250"), ("Dr. Who!", "dr who"), ("  Tokyo ", "tokyo")],
)
def test_normalize_equivalences(a: str, b: str) -> None:
    assert T.normalize(a) == T.normalize(b)


def test_decimals_survive_normalisation_but_sentence_dots_do_not() -> None:
    assert T.tokens("Total is 104.85.") == ["total", "is", "104.85"]


@pytest.mark.parametrize(
    ("text", "needle", "expected"),
    [
        ("Founded in 1987 by Mira Tolland.", "1987", True),
        ("Founded in 19870", "1987", False),  # whole tokens only
        ("Founded by Mira Tollands", "Mira Tolland", False),
        ("founded by MIRA TOLLAND!", "Mira Tolland", True),
        ("population is 12,345 people", "12345", True),
        ("nothing here", "1987", False),
        ("anything", "", False),
    ],
)
def test_contains(text: str, needle: str, expected: bool) -> None:
    assert T.contains(text, needle) is expected


def test_token_f1_and_exact_match() -> None:
    assert T.exact_match("The Tokyo", "tokyo")
    assert T.token_f1("capital is tokyo", "tokyo") == pytest.approx(0.5)
    assert T.token_f1("paris", "tokyo") == 0.0
    assert T.token_f1("", "") == 1.0


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("The total is $1,234.50.", 1234.50),
        ("first 5 then 7 so 12", 12.0),
        ("-3.5 degrees", -3.5),
        ("no digits", None),
    ],
)
def test_last_number(text: str, value: float | None) -> None:
    assert T.last_number(text) == value


def test_numeric_match_uses_the_conclusion_not_intermediate_numbers() -> None:
    assert T.numeric_match("17*3.25 = 55.25, so the total is 104.85", 104.85)
    assert not T.numeric_match("the total is 104.85, wait, actually 99", 104.85)
    assert T.numeric_match("104.849", 104.85)  # within 1 cent
    assert not T.numeric_match("104.80", 104.85)


@pytest.mark.parametrize(
    "reply",
    [
        "That information is not available.",
        "The documents do not contain this.",
        "I cannot determine the revenue.",
        "No information about that.",
        "Unknown.",
        "I don't know.",
    ],
)
def test_abstention_detected(reply: str) -> None:
    assert T.abstains(reply)


@pytest.mark.parametrize("reply", ["Zorvex Corp was founded in 1987.", "The answer is Tokyo.", ""])
def test_confident_answers_are_not_abstentions(reply: str) -> None:
    assert not T.abstains(reply)


@pytest.mark.parametrize(
    ("text", "n"),
    [
        ("One. Two. Three.", 3),
        ("Single sentence", 1),
        ("It cost 3.5 million. Wow!", 2),
        ("", 0),
        ("   ", 0),
        ("Founded in 1987. Based in Dunmere; 1,250 staff.", 2),
    ],
)
def test_sentence_count(text: str, n: int) -> None:
    assert T.sentence_count(text) == n


@given(st.text(max_size=80))
def test_scorers_never_raise_on_arbitrary_text(text: str) -> None:
    T.normalize(text)
    T.token_f1(text, "abc")
    T.contains(text, "abc")
    T.last_number(text)
    T.abstains(text)
    T.sentence_count(text)
    assert 0.0 <= T.token_f1(text, text) <= 1.0
