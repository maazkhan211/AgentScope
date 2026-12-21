"""Persist and load runs (the pydantic <-> ORM boundary)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from agentscope.core.enums import (
    EvalMethod,
    FailureCategory,
    RunStatus,
    SpanKind,
    SpanStatus,
)
from agentscope.core.models import (
    EvaluationRecord,
    FailureRecord,
    RunRecord,
    SpanRecord,
    ToolCallRecord,
)
from agentscope.store import orm


def save_run(session: Session, record: RunRecord) -> None:
    """Insert a full run (spans, tool calls, evaluations, failures) in one transaction.

    Spans are flushed in ``seq`` order so parent rows exist before children.
    """
    run = orm.Run(
        id=record.id,
        benchmark_id=record.benchmark_id,
        case_id=record.case_id,
        agent_version_id=record.agent_version_id,
        model_id=record.model_id,
        perturbation_id=record.perturbation_id,
        repetition=record.repetition,
        status=record.status.value,
        final_output=record.final_output,
        started_at=record.started_at,
        ended_at=record.ended_at,
        latency_ms=record.latency_ms,
        input_tokens=record.input_tokens,
        output_tokens=record.output_tokens,
        cost_usd=record.cost_usd,
        step_count=record.step_count,
        is_public=record.is_public,
    )
    session.add(run)
    session.flush()

    for s in sorted(record.spans, key=lambda x: x.seq):
        span = orm.Span(
            id=s.id,
            run_id=record.id,
            parent_id=s.parent_id,
            seq=s.seq,
            kind=s.kind.value,
            name=s.name,
            input=s.input,
            output=s.output,
            started_at=s.started_at,
            duration_ms=s.duration_ms,
            input_tokens=s.input_tokens,
            output_tokens=s.output_tokens,
            cost_usd=s.cost_usd,
            status=s.status.value,
            error=s.error,
        )
        session.add(span)
        session.flush()
        if s.tool_call is not None:
            session.add(
                orm.ToolCall(
                    span_id=s.id,
                    run_id=record.id,
                    tool_name=s.tool_call.tool_name,
                    args=s.tool_call.args,
                    result=s.tool_call.result,
                    was_valid_call=s.tool_call.was_valid_call,
                    was_expected=s.tool_call.was_expected,
                    error=s.tool_call.error,
                )
            )

    for e in record.evaluations:
        session.add(
            orm.Evaluation(
                run_id=record.id,
                metric=e.metric,
                score=e.score,
                passed=e.passed,
                method=e.method.value,
                judge_model=e.judge_model,
                explanation=e.explanation,
            )
        )
    for f in record.failures:
        session.add(
            orm.Failure(
                run_id=record.id, category=f.category.value, step_seq=f.step_seq, detail=f.detail
            )
        )
    session.flush()


def load_run(session: Session, run_id: str) -> RunRecord | None:
    """Load a run and everything attached to it, or None if it does not exist."""
    run = session.scalar(
        select(orm.Run)
        .where(orm.Run.id == run_id)
        .options(
            selectinload(orm.Run.spans).selectinload(orm.Span.tool_call),
            selectinload(orm.Run.evaluations),
            selectinload(orm.Run.failures),
        )
    )
    if run is None:
        return None

    spans = [
        SpanRecord(
            id=s.id,
            parent_id=s.parent_id,
            seq=s.seq,
            kind=SpanKind(s.kind),
            name=s.name,
            input=s.input,
            output=s.output,
            started_at=s.started_at,
            duration_ms=s.duration_ms,
            input_tokens=s.input_tokens,
            output_tokens=s.output_tokens,
            cost_usd=s.cost_usd,
            status=SpanStatus(s.status),
            error=s.error,
            tool_call=(
                ToolCallRecord(
                    tool_name=s.tool_call.tool_name,
                    args=s.tool_call.args,
                    result=s.tool_call.result,
                    was_valid_call=s.tool_call.was_valid_call,
                    was_expected=s.tool_call.was_expected,
                    error=s.tool_call.error,
                )
                if s.tool_call is not None
                else None
            ),
        )
        for s in run.spans
    ]
    return RunRecord(
        id=run.id,
        benchmark_id=run.benchmark_id,
        case_id=run.case_id,
        agent_version_id=run.agent_version_id,
        model_id=run.model_id,
        perturbation_id=run.perturbation_id,
        repetition=run.repetition,
        status=RunStatus(run.status),
        final_output=run.final_output,
        started_at=run.started_at,
        ended_at=run.ended_at,
        latency_ms=run.latency_ms,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        cost_usd=run.cost_usd,
        is_public=run.is_public,
        spans=spans,
        evaluations=[
            EvaluationRecord(
                metric=e.metric,
                score=e.score,
                passed=e.passed,
                method=EvalMethod(e.method),
                judge_model=e.judge_model,
                explanation=e.explanation,
            )
            for e in run.evaluations
        ],
        failures=[
            FailureRecord(
                category=FailureCategory(f.category), step_seq=f.step_seq, detail=f.detail
            )
            for f in run.failures
        ],
    )
