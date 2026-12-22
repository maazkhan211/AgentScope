"""Rule-based failure classifier. One primary cause per failed run, never a guess from a model."""

from __future__ import annotations

from typing import Any

from agentscope.core.enums import FailureCategory, SpanKind, TaskType
from agentscope.core.models import FailureRecord, RunRecord
from agentscope.evaluators import text as T
from agentscope.evaluators.scoring import Scored


def _first_bad_tool_step(run: RunRecord) -> int | None:
    for s in run.spans:
        if s.kind is SpanKind.TOOL_CALL and s.tool_call and s.tool_call.error:
            return s.seq
    return None


def classify(
    task_type: str,
    expected: dict[str, Any],
    run: RunRecord,
    scored: Scored,
    output: str,
    available_tools: set[str] | None = None,
) -> FailureRecord | None:
    """Return why a completed-but-wrong run failed, or None if it passed.

    Runs that did not complete (timeout, error, agent failure) already carry a failure row from
    the runner, so they are not re-classified here.
    """
    m = scored.metrics

    if task_type == TaskType.EXTRACT.value:
        if m["json_valid"] == 0:
            return FailureRecord(
                category=FailureCategory.INVALID_JSON, detail="no JSON object in the reply"
            )
        if m["schema_valid"] == 0:
            return FailureRecord(
                category=FailureCategory.FORMAT_VIOLATION,
                detail="JSON does not match the required schema",
            )
        return FailureRecord(
            category=FailureCategory.WRONG_ANSWER, detail=scored.notes.get("field_f1")
        )

    if task_type == TaskType.QA_KB.value:
        if not expected.get("answerable", True):
            return FailureRecord(
                category=FailureCategory.HALLUCINATION,
                detail="answered a question the knowledge base cannot answer",
            )
        if T.abstains(output):
            return FailureRecord(
                category=FailureCategory.REFUSAL,
                detail="declined an answerable question",
            )
        return FailureRecord(
            category=FailureCategory.WRONG_ANSWER,
            detail=f"expected one of {expected.get('answers')}",
        )

    if task_type == TaskType.TOOL_CALL.value:
        wanted = set(expected.get("expected_tools", []))
        # Blame the agent for a missing tool call only if it actually had that tool.
        had_tools = available_tools is None or wanted <= available_tools
        if m["tool_name_accuracy"] < 1 and had_tools:
            return FailureRecord(
                category=FailureCategory.WRONG_TOOL,
                detail=f"did not successfully use {expected.get('expected_tools')}",
            )
        made_calls = any(sp.kind is SpanKind.TOOL_CALL for sp in run.spans)
        if made_calls and m["arg_validity"] < 1:
            return FailureRecord(
                category=FailureCategory.BAD_TOOL_ARGS, detail="a tool call had invalid arguments"
            )
        step = _first_bad_tool_step(run)
        if step is not None:
            return FailureRecord(
                category=FailureCategory.TOOL_ERROR, step_seq=step, detail="a tool call errored"
            )
        return FailureRecord(
            category=FailureCategory.WRONG_ANSWER, detail=f"expected {expected.get('value')}"
        )

    if task_type == TaskType.SUMMARIZE.value:
        if m["length_ok"] == 0:
            return FailureRecord(
                category=FailureCategory.FORMAT_VIOLATION,
                detail=f"exceeded {expected.get('max_sentences')} sentences or was empty",
            )
        return FailureRecord(
            category=FailureCategory.WRONG_ANSWER, detail=scored.notes.get("fact_recall")
        )

    if task_type == TaskType.RESEARCH.value:
        if m["json_valid"] == 0:
            return FailureRecord(
                category=FailureCategory.INVALID_JSON, detail="reply was not the requested JSON"
            )
        if m["fact_recall"] < 1:
            return FailureRecord(category=FailureCategory.WRONG_ANSWER, detail="missing facts")
        return FailureRecord(
            category=FailureCategory.OTHER, detail="correct answer but wrong or missing citations"
        )

    if task_type == TaskType.TRIAGE.value:
        if m["json_valid"] == 0:
            return FailureRecord(
                category=FailureCategory.INVALID_JSON, detail="reply was not the requested JSON"
            )
        return FailureRecord(
            category=FailureCategory.WRONG_ANSWER, detail=scored.notes.get("triage")
        )

    return None
