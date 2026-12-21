from __future__ import annotations

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from agentscope.core import (
    EvalMethod,
    EvaluationRecord,
    FailureCategory,
    FailureRecord,
    RunRecord,
    RunStatus,
    SpanKind,
    SpanRecord,
    ToolCallRecord,
)
from agentscope.store import load_run, orm, save_run

from .conftest import T0


def _full_run(catalog: dict[str, int | str], run_id: str = "run-1", rep: int = 0) -> RunRecord:
    return RunRecord(
        id=run_id,
        case_id=int(catalog["case_id"]),
        agent_version_id=int(catalog["agent_version_id"]),
        model_id=str(catalog["model_id"]),
        repetition=rep,
        status=RunStatus.SUCCESS,
        final_output='{"total": 5}',
        started_at=T0,
        latency_ms=1200,
        input_tokens=300,
        output_tokens=80,
        spans=[
            SpanRecord(id=f"{run_id}-s0", seq=0, kind=SpanKind.STEP, name="plan", started_at=T0),
            SpanRecord(
                id=f"{run_id}-s1",
                seq=1,
                kind=SpanKind.LLM_CALL,
                name="llm",
                started_at=T0,
                parent_id=f"{run_id}-s0",
                input={"prompt": "hi"},
                output={"text": "ok"},
                input_tokens=300,
                output_tokens=80,
                duration_ms=900,
            ),
            SpanRecord(
                id=f"{run_id}-s2",
                seq=2,
                kind=SpanKind.TOOL_CALL,
                name="lookup",
                started_at=T0,
                parent_id=f"{run_id}-s0",
                tool_call=ToolCallRecord(
                    tool_name="lookup",
                    args={"q": "x"},
                    result={"hit": True},
                    was_valid_call=True,
                    was_expected=True,
                ),
            ),
        ],
        evaluations=[
            EvaluationRecord(
                metric="primary", score=0.9, passed=True, method=EvalMethod.DETERMINISTIC
            ),
        ],
        failures=[FailureRecord(category=FailureCategory.OTHER, step_seq=1, detail="demo")],
    )


def test_baseline_perturbation_is_seeded(session: Session) -> None:
    assert session.get(orm.Perturbation, "none") is not None


def test_run_round_trip(session: Session, catalog: dict[str, int | str]) -> None:
    original = _full_run(catalog)
    save_run(session, original)
    session.commit()
    session.expire_all()

    loaded = load_run(session, "run-1")
    assert loaded is not None
    assert loaded.model_dump() == original.model_dump()


def test_load_missing_run_returns_none(session: Session) -> None:
    assert load_run(session, "nope") is None


def test_deleting_run_cascades(session: Session, catalog: dict[str, int | str]) -> None:
    save_run(session, _full_run(catalog))
    session.commit()

    session.delete(session.get(orm.Run, "run-1"))
    session.commit()

    for table in ("span", "tool_call", "evaluation", "failure"):
        assert session.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one() == 0


def test_duplicate_run_identity_rejected(session: Session, catalog: dict[str, int | str]) -> None:
    # Uniqueness applies within a benchmark. (SQL treats NULLs as distinct, so ad-hoc
    # playground runs with no benchmark may repeat; that is intended.)
    bench = orm.Benchmark(name="weekly")
    session.add(bench)
    session.commit()

    save_run(session, _full_run(catalog, "a", rep=0).model_copy(update={"benchmark_id": bench.id}))
    session.commit()
    with pytest.raises(IntegrityError):
        save_run(
            session, _full_run(catalog, "b", rep=0).model_copy(update={"benchmark_id": bench.id})
        )
        session.commit()
    session.rollback()

    # A different repetition of the same configuration is allowed.
    save_run(session, _full_run(catalog, "c", rep=1).model_copy(update={"benchmark_id": bench.id}))
    session.commit()


def test_adhoc_runs_without_benchmark_may_repeat(
    session: Session, catalog: dict[str, int | str]
) -> None:
    save_run(session, _full_run(catalog, "x", rep=0))
    save_run(session, _full_run(catalog, "y", rep=0))
    session.commit()


def test_naive_datetime_rejected(session: Session, catalog: dict[str, int | str]) -> None:
    from datetime import datetime

    from sqlalchemy.exc import StatementError

    session.add(orm.Benchmark(name="naive", started_at=datetime(2026, 1, 1)))
    with pytest.raises(StatementError):
        session.commit()


def test_invalid_status_rejected_by_database(
    session: Session, catalog: dict[str, int | str]
) -> None:
    session.add(
        orm.Run(
            id="bad",
            case_id=int(catalog["case_id"]),
            agent_version_id=int(catalog["agent_version_id"]),
            model_id=str(catalog["model_id"]),
            status="not-a-status",
            started_at=T0,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_foreign_keys_enforced(session: Session) -> None:
    session.add(
        orm.Run(
            id="orphan",
            case_id=999,
            agent_version_id=999,
            model_id="nope",
            status="success",
            started_at=T0,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_leaderboard_view_aggregates_baseline_runs(
    session: Session, catalog: dict[str, int | str]
) -> None:
    ok = _full_run(catalog, "ok", rep=0)
    failed = _full_run(catalog, "bad", rep=1).model_copy(
        update={
            "status": RunStatus.FAILED,
            "evaluations": [
                EvaluationRecord(
                    metric="primary", score=0.1, passed=False, method=EvalMethod.DETERMINISTIC
                )
            ],
        }
    )
    save_run(session, ok)
    save_run(session, failed)
    session.commit()

    rows = session.execute(text("SELECT * FROM leaderboard")).mappings().all()
    assert len(rows) == 1
    row = rows[0]
    assert row["n_runs"] == 2
    assert row["completion_rate"] == pytest.approx(0.5)
    assert row["mean_quality"] == pytest.approx(0.5)  # (0.9 + 0.1) / 2
    assert row["task_type"] == "extract"


def test_leaderboard_excludes_perturbed_and_private_runs(
    session: Session, catalog: dict[str, int | str]
) -> None:
    session.add(orm.Perturbation(id="typo_noise@2", kind="typo_noise", severity=2))
    session.commit()

    save_run(session, _full_run(catalog, "clean"))
    save_run(
        session, _full_run(catalog, "noisy").model_copy(update={"perturbation_id": "typo_noise@2"})
    )
    save_run(session, _full_run(catalog, "private", rep=1).model_copy(update={"is_public": False}))
    session.commit()

    n = session.scalar(select(orm.Run.id).where(orm.Run.id == "noisy"))
    assert n == "noisy"  # stored...
    rows = session.execute(text("SELECT n_runs FROM leaderboard")).scalars().all()
    assert rows == [1]  # ...but only the clean public run is on the leaderboard
