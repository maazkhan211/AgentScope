"""Pydantic domain models for traces.

These are the in-memory objects the runner produces and the store persists.
They are deliberately independent of SQLAlchemy.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agentscope.core.enums import (
    BASELINE_PERTURBATION_ID,
    EvalMethod,
    FailureCategory,
    RunStatus,
    SpanKind,
    SpanStatus,
)


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolCallRecord(_Frozen):
    tool_name: str = Field(min_length=1)
    args: dict[str, Any] | None = None
    result: Any | None = None
    was_valid_call: bool | None = None
    was_expected: bool | None = None
    error: str | None = None


class SpanRecord(_Frozen):
    id: str = Field(min_length=1)
    parent_id: str | None = None
    seq: int = Field(ge=0)
    kind: SpanKind
    name: str = Field(min_length=1)
    input: Any | None = None
    output: Any | None = None
    started_at: datetime
    duration_ms: int | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)
    status: SpanStatus = SpanStatus.OK
    error: str | None = None
    tool_call: ToolCallRecord | None = None

    @model_validator(mode="after")
    def _tool_call_only_on_tool_spans(self) -> SpanRecord:
        if self.tool_call is not None and self.kind is not SpanKind.TOOL_CALL:
            raise ValueError("tool_call is only allowed on spans of kind 'tool_call'")
        return self


class EvaluationRecord(_Frozen):
    metric: str = Field(min_length=1)
    score: float = Field(ge=0.0, le=1.0)
    passed: bool | None = None
    method: EvalMethod
    judge_model: str | None = None
    explanation: str | None = None

    @model_validator(mode="after")
    def _judge_needs_model(self) -> EvaluationRecord:
        if self.method is EvalMethod.LLM_JUDGE and not self.judge_model:
            raise ValueError("llm_judge evaluations must record judge_model")
        return self


class FailureRecord(_Frozen):
    category: FailureCategory
    step_seq: int | None = Field(default=None, ge=0)
    detail: str | None = None


class RunRecord(_Frozen):
    id: str = Field(min_length=1)
    case_id: int
    agent_version_id: int
    model_id: str = Field(min_length=1)
    benchmark_id: int | None = None
    repetition: int = Field(default=0, ge=0)
    perturbation_id: str = BASELINE_PERTURBATION_ID
    status: RunStatus
    final_output: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    latency_ms: int | None = Field(default=None, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)
    is_public: bool = True
    spans: list[SpanRecord] = Field(default_factory=list)
    evaluations: list[EvaluationRecord] = Field(default_factory=list)
    failures: list[FailureRecord] = Field(default_factory=list)

    @property
    def step_count(self) -> int:
        return sum(1 for s in self.spans if s.kind is SpanKind.STEP)

    @model_validator(mode="after")
    def _unique_span_ids(self) -> RunRecord:
        ids = [s.id for s in self.spans]
        if len(ids) != len(set(ids)):
            raise ValueError("span ids must be unique within a run")
        known = set(ids)
        for s in self.spans:
            if s.parent_id is not None and s.parent_id not in known:
                raise ValueError(f"span {s.id!r} has unknown parent {s.parent_id!r}")
        return self
