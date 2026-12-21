from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from agentscope.cli import main
from agentscope.core import RunStatus
from agentscope.core.limits import RunLimits
from agentscope.evaluators import evaluate_stored_run
from agentscope.providers import LLMResponse
from agentscope.runner import RunJob, Runner
from agentscope.store import orm
from agentscope.store.catalog import ensure_adhoc_case, ensure_agent_version, ensure_model
from agentscope.tasks import load_task_specs, register_task

from .fakes import ScriptedProvider

TASKS_DIR = Path(__file__).resolve().parents[1] / "tasks"


@pytest.fixture
def factory(session: Session) -> sessionmaker[Session]:
    return sessionmaker(session.get_bind(), expire_on_commit=False)


def _setup(
    factory: sessionmaker[Session], task_id: str, *, strategy: str = "direct",
    config: dict | None = None, case_index: int = 0, version: str = "v1",
) -> RunJob:  # fmt: skip
    spec = next(s for s in load_task_specs(TASKS_DIR) if s.id == task_id)
    with factory() as s, s.begin():
        register_task(s, spec)
        case = s.scalars(
            select(orm.TaskCase).where(orm.TaskCase.task_id == task_id).order_by(orm.TaskCase.id)
        ).all()[case_index]
        model = ensure_model(s, "ollama/test:1b")
        version = ensure_agent_version(
            s, agent_id=strategy, version=version, strategy=strategy,
            system_prompt=spec.system_prompt, config=config or {},
        )  # fmt: skip
        return RunJob(case_id=case.id, agent_version_id=version.id, model_id=model.id)


def _expected(factory: sessionmaker[Session], case_id: int) -> dict:
    with factory() as s:
        return dict(s.get(orm.TaskCase, case_id).expected)  # type: ignore[union-attr]


def _run(factory: sessionmaker[Session], job: RunJob, reply: str):
    provider = ScriptedProvider([LLMResponse(reply, 40, 10)])
    runner = Runner(factory, limits=RunLimits(), provider_factory=lambda _n: provider)
    record = asyncio.run(runner.run_one(job))
    assert record is not None
    return record


def test_runner_scores_a_correct_run_and_it_reaches_the_leaderboard(
    factory: sessionmaker[Session], session: Session
) -> None:
    job = _setup(factory, "extract-invoice")
    rec = _run(factory, job, json.dumps(_expected(factory, job.case_id)))

    assert rec.status is RunStatus.SUCCESS
    primary = next(e for e in rec.evaluations if e.metric == "primary")
    assert primary.score == 1.0 and primary.passed is True
    assert rec.failures == []

    session.expire_all()
    row = session.execute(text("SELECT mean_quality, completion_rate FROM leaderboard")).one()
    assert row.mean_quality == 1.0 and row.completion_rate == 1.0


def test_runner_scores_a_wrong_run_and_classifies_the_failure(
    factory: sessionmaker[Session],
) -> None:
    job = _setup(factory, "extract-invoice")
    rec = _run(factory, job, "sorry, no idea")

    assert next(e for e in rec.evaluations if e.metric == "primary").score == 0.0
    assert [f.category.value for f in rec.failures] == ["invalid_json"]


def test_incomplete_run_scores_zero_on_the_leaderboard(
    factory: sessionmaker[Session], session: Session
) -> None:
    from agentscope.providers import ProviderError

    job = _setup(factory, "extract-invoice")
    provider = ScriptedProvider([ProviderError("down")])
    rec = asyncio.run(
        Runner(factory, limits=RunLimits(), provider_factory=lambda _n: provider).run_one(job)
    )
    assert rec is not None and rec.status is RunStatus.ERROR
    assert next(e for e in rec.evaluations if e.metric == "primary").score == 0.0
    session.expire_all()
    assert session.execute(text("SELECT mean_quality FROM leaderboard")).scalar_one() == 0.0


def test_evaluate_stored_run_is_idempotent(
    factory: sessionmaker[Session], session: Session
) -> None:
    job = _setup(factory, "extract-invoice")
    rec = _run(factory, job, "garbage")

    for _ in range(3):
        with factory() as s, s.begin():
            evaluate_stored_run(s, rec.id)
    session.expire_all()
    n_primary = session.scalar(
        select(orm.Evaluation).where(
            orm.Evaluation.run_id == rec.id, orm.Evaluation.metric == "primary"
        )
    )
    assert n_primary is not None
    assert (
        len(
            session.scalars(
                select(orm.Evaluation).where(
                    orm.Evaluation.run_id == rec.id, orm.Evaluation.metric == "primary"
                )
            ).all()
        )
        == 1
    )
    assert len(session.scalars(select(orm.Failure).where(orm.Failure.run_id == rec.id)).all()) == 1


def test_rescoring_picks_up_a_fixed_scorer_without_rerunning_the_model(
    factory: sessionmaker[Session], session: Session
) -> None:
    job = _setup(factory, "extract-invoice")
    rec = _run(factory, job, json.dumps(_expected(factory, job.case_id)))
    # Corrupt the stored score, then re-evaluate from the stored output.
    session.execute(text("UPDATE evaluation SET score = 0 WHERE run_id = :r"), {"r": rec.id})
    session.commit()
    with factory() as s, s.begin():
        evaluate_stored_run(s, rec.id)
    session.expire_all()
    score = session.scalar(
        select(orm.Evaluation.score).where(
            orm.Evaluation.run_id == rec.id, orm.Evaluation.metric == "primary"
        )
    )
    assert score == 1.0


def test_adhoc_runs_are_not_scored(factory: sessionmaker[Session]) -> None:
    with factory() as s, s.begin():
        model = ensure_model(s, "ollama/test:1b")
        version = ensure_agent_version(s, agent_id="direct", version="v1", strategy="direct",
                                       system_prompt="x")  # fmt: skip
        case = ensure_adhoc_case(s, {"prompt": "hi"})
        job = RunJob(case_id=case.id, agent_version_id=version.id, model_id=model.id,
                     is_public=False)  # fmt: skip
    rec = _run(factory, job, "hello")
    assert rec.evaluations == []
    with factory() as s, s.begin():
        assert evaluate_stored_run(s, rec.id) is None
        with pytest.raises(LookupError):
            evaluate_stored_run(s, "does-not-exist")


def test_tool_calls_are_marked_expected_after_scoring(factory: sessionmaker[Session]) -> None:
    job = _setup(factory, "tool-shopping-total", strategy="react", config={"tools": ["calculator"]})
    provider = ScriptedProvider([
        LLMResponse(json.dumps({"action": "calculator", "args": {"expression": "1+1"}}), 10, 5),
        LLMResponse(json.dumps({"final_answer": "0"}), 10, 5),
    ])  # fmt: skip
    rec = asyncio.run(
        Runner(factory, limits=RunLimits(), provider_factory=lambda _n: provider).run_one(job)
    )
    assert rec is not None
    with factory() as s:
        flags = s.scalars(
            select(orm.ToolCall.was_expected).where(orm.ToolCall.run_id == rec.id)
        ).all()
    assert flags == [True]


def test_inline_documents_baseline_puts_documents_in_the_prompt(
    factory: sessionmaker[Session],
) -> None:
    job = _setup(factory, "qa-knowledge-base", config={"inline_documents": True})
    provider = ScriptedProvider([LLMResponse("whatever", 5, 5)])
    asyncio.run(
        Runner(factory, limits=RunLimits(), provider_factory=lambda _n: provider).run_one(job)
    )
    prompt = provider.calls[0][1][1].content
    assert prompt.startswith("Documents:\n[") and "Answer using only the knowledge base" in prompt

    plain = _setup(factory, "qa-knowledge-base", config={}, version="v2")
    provider2 = ScriptedProvider([LLMResponse("whatever", 5, 5)])
    asyncio.run(
        Runner(factory, limits=RunLimits(), provider_factory=lambda _n: provider2).run_one(plain)
    )
    assert "Documents:" not in provider2.calls[0][1][1].content  # default: docs not pasted


# -- CLI -------------------------------------------------------------------------------------


def test_cli_selfcheck_passes_on_the_real_tasks(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["selfcheck", "--tasks-dir", str(TASKS_DIR)]) == 0
    out = capsys.readouterr().out
    assert "all canaries behave" in out and "FAIL" not in out


def test_cli_tasks_load_list_and_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = f"sqlite:///{(tmp_path / 't.db').as_posix()}"
    assert main(["--db", db, "tasks-load", "--tasks-dir", str(TASKS_DIR)]) == 0
    capsys.readouterr()
    assert main(["--db", db, "tasks-load", "--tasks-dir", str(TASKS_DIR)]) == 0
    assert "+0 new" in capsys.readouterr().out  # second load changes nothing

    assert main(["--db", db, "tasks-list"]) == 0
    assert "extract-invoice" in capsys.readouterr().out

    assert main(["--db", db, "tasks-load", "--tasks-dir", str(tmp_path / "empty")]) == 2
    assert main(["selfcheck", "--tasks-dir", str(tmp_path / "empty")]) == 2


def test_cli_run_task_offline_records_errors_and_scores_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")
    db = f"sqlite:///{(tmp_path / 'rt.db').as_posix()}"
    main(["--db", db, "tasks-load", "--tasks-dir", str(TASKS_DIR)])
    capsys.readouterr()

    code = main(["--db", db, "run-task", "--task", "extract-invoice", "--model", "ollama/x:1b",
                 "--limit", "2", "--timeout", "5"])  # fmt: skip
    out = capsys.readouterr().out
    assert code == 0
    assert "mean score 0.000" in out and "completed 0/2" in out

    assert main(["--db", db, "run-task", "--task", "nope", "--model", "ollama/x:1b"]) == 2
    assert main(["--db", db, "run-task", "--task", "extract-invoice", "--model", "ollama/x:1b",
                 "--tools", "rm_rf"]) == 2  # fmt: skip


def test_cli_eval_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")
    db = f"sqlite:///{(tmp_path / 'ev.db').as_posix()}"
    main(["--db", db, "tasks-load", "--tasks-dir", str(TASKS_DIR)])
    main(["--db", db, "run-task", "--task", "extract-invoice", "--model", "ollama/x:1b",
          "--limit", "1", "--timeout", "5"])  # fmt: skip
    capsys.readouterr()
    run_id = _first_run_id(db)

    assert main(["--db", db, "eval", run_id]) == 0
    assert "primary" in capsys.readouterr().out
    assert main(["--db", db, "eval", "missing"]) == 2

    main(["--db", db, "run", "--model", "ollama/x:1b", "--prompt", "hi", "--timeout", "5"])
    adhoc = capsys.readouterr().out.splitlines()[0].split()[1]
    assert main(["--db", db, "eval", adhoc]) == 2
    assert "nothing to score" in capsys.readouterr().out


def _first_run_id(db_url: str) -> str:
    from agentscope.store import make_engine

    engine = make_engine(db_url)
    try:
        with engine.connect() as c:
            return str(c.execute(text("SELECT id FROM run LIMIT 1")).scalar_one())
    finally:
        engine.dispose()
