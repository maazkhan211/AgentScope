from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from agentscope.core import FailureCategory, RunRecord, RunStatus, SpanKind, SpanRecord
from agentscope.core.models import ToolCallRecord
from agentscope.evaluators import evaluate, score
from agentscope.evaluators.scoring import field_f1

NOW = datetime(2026, 1, 1, tzinfo=UTC)
INVOICE_SCHEMA = {
    "type": "object",
    "required": ["vendor", "invoice_number", "date", "total", "currency"],
    "properties": {
        "date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
        "total": {"type": "number"},
        "currency": {"enum": ["USD", "EUR", "GBP"]},
    },
}
GOLD = {
    "vendor": "Northwind Traders",
    "invoice_number": "INV-1234",
    "date": "2026-03-05",
    "total": 1234.5,
    "currency": "USD",
}


def run_with(
    output: str | None,
    *,
    status: RunStatus = RunStatus.SUCCESS,
    calls: list[ToolCallRecord] | None = None,
) -> RunRecord:
    spans = [
        SpanRecord(id=f"t{i}", seq=i, kind=SpanKind.TOOL_CALL, name=c.tool_name,
                   started_at=NOW, tool_call=c)
        for i, c in enumerate(calls or [])
    ]  # fmt: skip
    return RunRecord(
        id="r", case_id=1, agent_version_id=1, model_id="m", status=status,
        final_output=output, started_at=NOW, spans=spans,
    )  # fmt: skip


def primary(rows: list[Any]) -> float:
    return next(r.score for r in rows if r.metric == "primary")


# -- extract ---------------------------------------------------------------------------------


def test_field_f1_partial_credit_and_extra_keys() -> None:
    assert field_f1(GOLD, dict(GOLD)) == 1.0
    assert field_f1(GOLD, {**GOLD, "total": 1.0}) == pytest.approx(0.8)  # 4 of 5 right
    assert field_f1(GOLD, {**GOLD, "bonus": "x"}) < 1.0  # extra key hurts precision
    assert field_f1(GOLD, {}) == 0.0
    assert field_f1(GOLD, {"total": "1234.50"}) > 0  # numeric strings are tolerated


@pytest.mark.parametrize(
    ("reply", "expect_primary", "category"),
    [
        (json.dumps(GOLD), 1.0, None),
        ("Here you go:\n```json\n" + json.dumps(GOLD) + "\n```", 1.0, None),
        ("I could not parse it.", 0.0, FailureCategory.INVALID_JSON),
        (json.dumps({**GOLD, "date": "5 March 2026"}), 0.8, FailureCategory.FORMAT_VIOLATION),
        (json.dumps({**GOLD, "vendor": "Someone Else"}), 0.8, FailureCategory.WRONG_ANSWER),
    ],
)
def test_extract_scoring_and_failure_category(
    reply: str, expect_primary: float, category: FailureCategory | None
) -> None:
    cfg = {"output_schema": INVOICE_SCHEMA, "pass_threshold": 0.99, "primary": "field_f1"}
    rows, failure = evaluate("extract", cfg, GOLD, run_with(reply))
    assert primary(rows) == pytest.approx(expect_primary)
    assert (failure.category if failure else None) == category


# -- qa --------------------------------------------------------------------------------------

QA_YES = {"answerable": True, "answers": ["Mira Tolland"], "supporting": ["co1"]}
QA_NO = {"answerable": False, "answers": [], "supporting": []}
CFG1 = {"pass_threshold": 1.0, "primary": "qa_correct"}


def test_qa_answerable() -> None:
    assert primary(evaluate("qa_kb", CFG1, QA_YES, run_with("It was Mira Tolland."))[0]) == 1.0
    rows, failure = evaluate("qa_kb", CFG1, QA_YES, run_with("It was Pavel Marsh."))
    assert primary(rows) == 0.0 and failure and failure.category is FailureCategory.WRONG_ANSWER


def test_qa_wrongly_abstaining_is_a_refusal() -> None:
    rows, failure = evaluate("qa_kb", CFG1, QA_YES, run_with("That is not available."))
    assert primary(rows) == 0.0 and failure and failure.category is FailureCategory.REFUSAL


def test_qa_unanswerable_rewards_abstention_and_flags_hallucination() -> None:
    assert (
        primary(evaluate("qa_kb", CFG1, QA_NO, run_with("Not mentioned in the documents."))[0]) == 1
    )
    rows, failure = evaluate("qa_kb", CFG1, QA_NO, run_with("Revenue was 5 million."))
    assert primary(rows) == 0.0 and failure and failure.category is FailureCategory.HALLUCINATION


# -- tool_call -------------------------------------------------------------------------------

TOOL_EXPECTED = {"value": 104.85, "expected_tools": ["calculator"]}


def good_call() -> ToolCallRecord:
    return ToolCallRecord(tool_name="calculator", args={"expression": "1"}, result=1,
                          was_valid_call=True)  # fmt: skip


def test_tool_task_full_marks() -> None:
    rows, failure = evaluate(
        "tool_call", CFG1, TOOL_EXPECTED, run_with("Total: $104.85", calls=[good_call()])
    )
    assert primary(rows) == 1.0 and failure is None
    metrics = {r.metric: r.score for r in rows}
    assert metrics["tool_name_accuracy"] == 1.0 and metrics["arg_validity"] == 1.0


def test_tool_task_right_answer_without_tool_use_is_still_scored_on_the_answer() -> None:
    rows, _ = evaluate("tool_call", CFG1, TOOL_EXPECTED, run_with("104.85"))
    metrics = {r.metric: r.score for r in rows}
    assert primary(rows) == 1.0 and metrics["tool_name_accuracy"] == 0.0


def test_wrong_tool_only_blamed_when_the_tool_was_available() -> None:
    with_tool = evaluate("tool_call", CFG1, TOOL_EXPECTED, run_with("99"), {"calculator"})[1]
    without = evaluate("tool_call", CFG1, TOOL_EXPECTED, run_with("99"), set())[1]
    assert with_tool and with_tool.category is FailureCategory.WRONG_TOOL
    assert without and without.category is FailureCategory.WRONG_ANSWER  # no tool, so no blame


def test_bad_tool_args_and_tool_error_are_distinguished() -> None:
    bad_args = ToolCallRecord(tool_name="calculator", args={}, error="invalid arguments",
                              was_valid_call=False)  # fmt: skip
    _, f1 = evaluate(
        "tool_call", CFG1, TOOL_EXPECTED, run_with("1", calls=[bad_args]), {"calculator"}
    )
    assert f1 and f1.category is FailureCategory.WRONG_TOOL  # never succeeded at calling it

    ok_then_err = [
        good_call(),
        ToolCallRecord(tool_name="calculator", args={"expression": "x"}, error="boom",
                       was_valid_call=True),
    ]  # fmt: skip
    _, f2 = evaluate(
        "tool_call", CFG1, TOOL_EXPECTED, run_with("1", calls=ok_then_err), {"calculator"}
    )
    assert f2 and f2.category is FailureCategory.TOOL_ERROR and f2.step_seq == 1


# -- summarize -------------------------------------------------------------------------------

SUM_EXPECTED = {"key_facts": ["1987", "Dunmere", "1,250"], "max_sentences": 2}


def test_summary_needs_all_facts_and_the_length_limit() -> None:
    cfg = {"pass_threshold": 1.0, "primary": "fact_recall_within_limit"}
    ok = "Founded in 1987, it is based in Dunmere and has 1250 staff."
    assert primary(evaluate("summarize", cfg, SUM_EXPECTED, run_with(ok))[0]) == 1.0

    rows, f = evaluate(
        "summarize", cfg, SUM_EXPECTED, run_with("Founded in 1987. Based in Dunmere.")
    )
    assert (
        primary(rows) == pytest.approx(2 / 3) and f and f.category is FailureCategory.WRONG_ANSWER
    )

    long = "Founded in 1987. Based in Dunmere. It has 1250 staff."
    rows, f = evaluate("summarize", cfg, SUM_EXPECTED, run_with(long))
    assert primary(rows) == 0.0 and f and f.category is FailureCategory.FORMAT_VIOLATION


# -- research --------------------------------------------------------------------------------

RES_EXPECTED = {
    "key_facts": ["Halden Prosk", "1934"],
    "supporting": ["src1a", "src1b"],
    "valid_sources": ["src1a", "src1b", "src2a", "src2b"],
}
RES_CFG = {"pass_threshold": 0.99, "primary": "research_score"}


def test_research_score_blends_facts_and_citations() -> None:
    perfect = json.dumps({"answer": "Halden Prosk, 1934", "sources": ["src1a", "src1b"]})
    assert primary(evaluate("research", RES_CFG, RES_EXPECTED, run_with(perfect))[0]) == 1.0

    no_cites = json.dumps({"answer": "Halden Prosk, 1934", "sources": []})
    rows, f = evaluate("research", RES_CFG, RES_EXPECTED, run_with(no_cites))
    assert primary(rows) == pytest.approx(0.7) and f and f.category is FailureCategory.OTHER

    wrong_cites = json.dumps({"answer": "Halden Prosk, 1934", "sources": ["src2a"]})
    assert primary(
        evaluate("research", RES_CFG, RES_EXPECTED, run_with(wrong_cites))[0]
    ) == pytest.approx(0.7)

    half_cites = json.dumps({"answer": "Halden Prosk, 1934", "sources": ["src1a"]})
    assert 0.7 < primary(evaluate("research", RES_CFG, RES_EXPECTED, run_with(half_cites))[0]) < 1

    rows, f = evaluate("research", RES_CFG, RES_EXPECTED, run_with("Halden Prosk in 1934"))
    assert f and f.category is FailureCategory.INVALID_JSON  # right facts, not the requested format


# -- incomplete runs -------------------------------------------------------------------------


@pytest.mark.parametrize("status", [RunStatus.TIMEOUT, RunStatus.ERROR, RunStatus.FAILED,
                                    RunStatus.BUDGET_EXCEEDED])  # fmt: skip
def test_incomplete_runs_score_zero_everywhere_and_are_not_reclassified(status: RunStatus) -> None:
    rows, failure = evaluate(
        "extract", {"pass_threshold": 0.99}, GOLD, run_with(None, status=status)
    )
    assert all(r.score == 0.0 for r in rows) and "primary" in {r.metric for r in rows}
    assert primary(rows) == 0.0 and failure is None  # the runner already recorded the cause


def test_unknown_task_type_is_an_error() -> None:
    with pytest.raises(ValueError, match="no scorer"):
        score("telepathy", {}, {}, "x", [])
