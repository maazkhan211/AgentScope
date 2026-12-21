from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from agentscope.core import (
    EvalMethod,
    EvaluationRecord,
    RunRecord,
    RunStatus,
    SpanKind,
    SpanRecord,
    ToolCallRecord,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _span(
    id_: str, seq: int, kind: SpanKind = SpanKind.STEP, parent: str | None = None, **kw: object
) -> SpanRecord:
    return SpanRecord(id=id_, seq=seq, kind=kind, name=id_, started_at=T0, parent_id=parent, **kw)


def _run(**kw: object) -> RunRecord:
    base: dict[str, object] = {
        "id": "r1",
        "case_id": 1,
        "agent_version_id": 1,
        "model_id": "m",
        "status": RunStatus.SUCCESS,
        "started_at": T0,
    }
    base.update(kw)
    return RunRecord(**base)  # type: ignore[arg-type]


def test_score_must_be_between_zero_and_one() -> None:
    with pytest.raises(ValidationError):
        EvaluationRecord(metric="x", score=1.5, method=EvalMethod.DETERMINISTIC)


def test_llm_judge_requires_judge_model() -> None:
    with pytest.raises(ValidationError):
        EvaluationRecord(metric="x", score=0.5, method=EvalMethod.LLM_JUDGE)
    ok = EvaluationRecord(metric="x", score=0.5, method=EvalMethod.LLM_JUDGE, judge_model="j")
    assert ok.judge_model == "j"


def test_tool_call_only_on_tool_spans() -> None:
    with pytest.raises(ValidationError):
        _span("a", 0, SpanKind.LLM_CALL, tool_call=ToolCallRecord(tool_name="search"))
    assert _span("a", 0, SpanKind.TOOL_CALL, tool_call=ToolCallRecord(tool_name="search"))


def test_duplicate_span_ids_rejected() -> None:
    with pytest.raises(ValidationError):
        _run(spans=[_span("a", 0), _span("a", 1)])


def test_unknown_parent_rejected() -> None:
    with pytest.raises(ValidationError):
        _run(spans=[_span("a", 0, parent="missing")])


def test_step_count_counts_only_steps() -> None:
    run = _run(
        spans=[_span("s1", 0), _span("l1", 1, SpanKind.LLM_CALL, parent="s1"), _span("s2", 2)]
    )
    assert run.step_count == 2


def test_extra_fields_forbidden() -> None:
    with pytest.raises(ValidationError):
        _run(unexpected=1)
