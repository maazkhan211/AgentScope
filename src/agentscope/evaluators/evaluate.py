"""Turn a finished run into evaluation and failure records."""

from __future__ import annotations

from typing import Any

from agentscope.core.enums import EvalMethod, RunStatus, SpanKind
from agentscope.core.models import EvaluationRecord, FailureRecord, RunRecord, ToolCallRecord
from agentscope.evaluators.failures import classify
from agentscope.evaluators.scoring import Scored, score

# Metrics each task type reports, so an incomplete run gets an explicit zero for every one.
METRIC_NAMES: dict[str, tuple[str, ...]] = {
    "extract": ("json_valid", "schema_valid", "field_f1"),
    "qa_kb": ("qa_correct",),
    "tool_call": ("numeric_correct", "tool_name_accuracy", "arg_validity"),
    "summarize": ("fact_recall", "length_ok", "fact_recall_within_limit"),
    "research": ("json_valid", "fact_recall", "citation_f1", "citation_validity", "research_score"),
}


def _tool_calls(run: RunRecord) -> list[ToolCallRecord]:
    return [s.tool_call for s in run.spans if s.kind is SpanKind.TOOL_CALL and s.tool_call]


def evaluate(
    task_type: str,
    cfg: dict[str, Any],
    expected: dict[str, Any],
    run: RunRecord,
    available_tools: set[str] | None = None,
) -> tuple[list[EvaluationRecord], FailureRecord | None]:
    """Score one run.

    Returns the evaluation rows (always including ``primary``) and, for a completed run that
    failed, a classified failure. An incomplete run scores 0 on everything: the leaderboard
    must not reward an agent for runs that never produced an answer.
    """
    threshold = float(cfg.get("pass_threshold", 0.99))

    if run.status is not RunStatus.SUCCESS or run.final_output is None:
        reason = f"run did not complete ({run.status.value})"
        rows = [
            EvaluationRecord(
                metric=name,
                score=0.0,
                passed=False,
                method=EvalMethod.DETERMINISTIC,
                explanation=reason,
            )
            for name in ("primary", *METRIC_NAMES.get(task_type, ()))
        ]
        return rows, None

    output = run.final_output
    scored: Scored = score(task_type, cfg, expected, output, _tool_calls(run))
    passed = scored.primary >= threshold

    def row(name: str, value: float, explanation: str | None = None) -> EvaluationRecord:
        return EvaluationRecord(
            metric=name,
            score=min(1.0, max(0.0, value)),
            passed=passed if name == "primary" else None,
            method=EvalMethod.DETERMINISTIC,
            explanation=explanation,
        )

    rows = [row("primary", scored.primary, f"headline metric: {cfg.get('primary')}")]
    rows += [row(name, value, scored.notes.get(name)) for name, value in scored.metrics.items()]
    failure = (
        None if passed else classify(task_type, expected, run, scored, output, available_tools)
    )
    return rows, failure
