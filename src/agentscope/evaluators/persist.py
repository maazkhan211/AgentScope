"""Evaluate runs that are already stored, and write the results back."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from agentscope.core.enums import EvalMethod
from agentscope.core.models import EvaluationRecord
from agentscope.evaluators.evaluate import evaluate
from agentscope.store import load_run, orm


def evaluate_stored_run(session: Session, run_id: str) -> list[EvaluationRecord] | None:
    """Score a stored run against its task's ground truth and persist the result.

    Idempotent: deterministic evaluations are replaced, and a classified failure is only added if
    the run does not already carry the same category. Returns ``None`` for runs that are not part
    of a benchmark task (for example ad-hoc playground prompts).
    """
    run = load_run(session, run_id)
    if run is None:
        raise LookupError(f"no run {run_id!r}")
    case = session.get(orm.TaskCase, run.case_id)
    task = session.get(orm.Task, case.task_id) if case else None
    if case is None or task is None or not (task.metrics or {}).get("primary"):
        return None

    expected = dict(case.expected or {})
    version = session.get(orm.AgentVersion, run.agent_version_id)
    available = set((version.config or {}).get("tools", [])) if version else None
    rows, failure = evaluate(task.type, dict(task.metrics), expected, run, available)

    session.execute(
        delete(orm.Evaluation).where(
            orm.Evaluation.run_id == run_id,
            orm.Evaluation.method == EvalMethod.DETERMINISTIC.value,
        )
    )
    for r in rows:
        session.add(
            orm.Evaluation(
                run_id=run_id,
                metric=r.metric,
                score=r.score,
                passed=r.passed,
                method=r.method.value,
                judge_model=r.judge_model,
                explanation=r.explanation,
            )
        )

    if failure is not None:
        have = set(
            session.scalars(select(orm.Failure.category).where(orm.Failure.run_id == run_id))
        )
        if failure.category.value not in have:
            session.add(
                orm.Failure(
                    run_id=run_id,
                    category=failure.category.value,
                    step_seq=failure.step_seq,
                    detail=failure.detail,
                )
            )

    # Mark which tool calls were the ones the task expected.
    wanted = set(expected.get("expected_tools", []))
    if wanted:
        for tc in session.scalars(select(orm.ToolCall).where(orm.ToolCall.run_id == run_id)):
            tc.was_expected = tc.tool_name in wanted

    session.flush()
    return rows
