from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from agentscope.core import FailureCategory, RunStatus, SpanKind, SpanStatus
from agentscope.core.limits import RunLimits
from agentscope.providers import LLMResponse, ProviderError
from agentscope.runner import RunJob, Runner
from agentscope.store import load_run, orm
from agentscope.store.catalog import ensure_adhoc_case, ensure_agent_version, ensure_model

from .fakes import ScriptedProvider


@pytest.fixture
def factory(session: Session) -> sessionmaker[Session]:
    return sessionmaker(session.get_bind(), expire_on_commit=False)


def _setup(
    factory: sessionmaker[Session],
    *,
    model_id: str = "ollama/test:1b",
    price_in: float = 0.0,
    price_out: float = 0.0,
    prompt: str = "What is 2+2?",
) -> RunJob:
    with factory() as s, s.begin():
        model = ensure_model(s, model_id, price_in_per_mtok=price_in, price_out_per_mtok=price_out)
        version = ensure_agent_version(
            s, agent_id="direct", version="v1", strategy="direct", system_prompt="Be brief."
        )
        case = ensure_adhoc_case(s, {"prompt": prompt})
        return RunJob(case_id=case.id, agent_version_id=version.id, model_id=model.id)


def _runner(factory: sessionmaker[Session], provider: ScriptedProvider, **kw: object) -> Runner:
    limits = kw.pop("limits", RunLimits())
    return Runner(factory, limits=limits, provider_factory=lambda _name: provider, **kw)  # type: ignore[arg-type]


def test_successful_run_stores_a_complete_trace(factory: sessionmaker[Session]) -> None:
    job = _setup(factory)
    provider = ScriptedProvider([LLMResponse("4", 20, 1)])

    record = asyncio.run(_runner(factory, provider).run_one(job))

    assert record is not None
    assert record.status is RunStatus.SUCCESS
    assert record.final_output == "4"
    assert (record.input_tokens, record.output_tokens) == (20, 1)
    assert record.cost_usd == 0.0
    kinds = [s.kind for s in record.spans]
    assert kinds == [SpanKind.STEP, SpanKind.LLM_CALL]
    assert record.spans[1].parent_id == record.spans[0].id  # llm call nested in the step
    assert provider.calls[0][0] == "test:1b"  # provider prefix stripped

    with factory() as s:
        stored = load_run(s, record.id)
    assert stored is not None
    assert stored.final_output == "4"
    assert len(stored.spans) == 2


def test_provider_error_is_recorded_not_raised(factory: sessionmaker[Session]) -> None:
    job = _setup(factory)
    provider = ScriptedProvider([ProviderError("model exploded")])

    record = asyncio.run(_runner(factory, provider).run_one(job))

    assert record is not None
    assert record.status is RunStatus.ERROR
    assert record.final_output is None
    assert record.failures[0].category is FailureCategory.OTHER
    assert "model exploded" in (record.failures[0].detail or "")
    llm = next(s for s in record.spans if s.kind is SpanKind.LLM_CALL)
    assert llm.status is SpanStatus.ERROR
    step = next(s for s in record.spans if s.kind is SpanKind.STEP)
    assert step.status is SpanStatus.ERROR


def test_timeout_is_enforced_and_recorded(factory: sessionmaker[Session]) -> None:
    job = _setup(factory)
    provider = ScriptedProvider(delay_s=5)

    record = asyncio.run(_runner(factory, provider, limits=RunLimits(timeout_s=0.1)).run_one(job))

    assert record is not None
    assert record.status is RunStatus.TIMEOUT
    assert record.failures[0].category is FailureCategory.TIMEOUT
    assert record.latency_ms is not None and record.latency_ms < 2000


def test_paid_model_refused_under_default_free_only_budget(
    factory: sessionmaker[Session],
) -> None:
    job = _setup(factory, model_id="groq/paid:1", price_in=1.0, price_out=2.0)
    provider = ScriptedProvider([LLMResponse("x", 1000, 1000)])

    record = asyncio.run(_runner(factory, provider).run_one(job))

    assert record is not None
    assert record.status is RunStatus.BUDGET_EXCEEDED
    assert provider.calls == []  # refused BEFORE spending anything
    assert record.cost_usd == 0.0


def test_budget_exceeded_after_a_call_is_flagged(factory: sessionmaker[Session]) -> None:
    job = _setup(factory, model_id="groq/paid:1", price_in=1.0, price_out=1.0)
    provider = ScriptedProvider([LLMResponse("x", 1_000_000, 0)])  # costs $1.00

    record = asyncio.run(
        _runner(factory, provider, limits=RunLimits(max_cost_usd=0.5)).run_one(job)
    )

    assert record is not None
    assert record.status is RunStatus.BUDGET_EXCEEDED
    assert record.cost_usd == pytest.approx(1.0)  # the spend is still recorded honestly


def test_unlimited_budget_allows_paid_model_and_computes_cost(
    factory: sessionmaker[Session],
) -> None:
    job = _setup(factory, model_id="groq/paid:1", price_in=0.5, price_out=1.5)
    provider = ScriptedProvider([LLMResponse("x", 1_000_000, 1_000_000)])

    record = asyncio.run(
        _runner(factory, provider, limits=RunLimits(max_cost_usd=None)).run_one(job)
    )

    assert record is not None
    assert record.status is RunStatus.SUCCESS
    assert record.cost_usd == pytest.approx(2.0)


def test_resume_skips_completed_jobs_within_a_benchmark(
    factory: sessionmaker[Session],
) -> None:
    base = _setup(factory)
    with factory() as s, s.begin():
        bench = orm.Benchmark(name="b")
        s.add(bench)
        s.flush()
        bench_id = bench.id
    job = RunJob(**{**base.__dict__, "benchmark_id": bench_id})
    provider = ScriptedProvider()
    runner = _runner(factory, provider)

    first = asyncio.run(runner.run_one(job))
    second = asyncio.run(runner.run_one(job))  # same identity -> skipped

    assert first is not None
    assert second is None
    assert len(provider.calls) == 1
    with factory() as s:
        assert len(s.scalars(select(orm.Run)).all()) == 1


def test_missing_catalog_row_is_a_clear_error(factory: sessionmaker[Session]) -> None:
    job = RunJob(case_id=999, agent_version_id=999, model_id="ollama/none:1")
    with pytest.raises(LookupError):
        asyncio.run(_runner(factory, ScriptedProvider()).run_one(job))


def test_concurrency_is_bounded(factory: sessionmaker[Session]) -> None:
    jobs = [_setup(factory, prompt=f"q{i}") for i in range(6)]
    provider = ScriptedProvider(delay_s=0.05)

    records = asyncio.run(_runner(factory, provider, concurrency=2).run_many(jobs))

    assert len(records) == 6
    assert provider.max_in_flight == 2


def test_playground_runs_stay_off_the_leaderboard(
    factory: sessionmaker[Session], session: Session
) -> None:
    base = _setup(factory)
    job = RunJob(**{**base.__dict__, "is_public": False})
    asyncio.run(_runner(factory, ScriptedProvider()).run_one(job))

    from sqlalchemy import text

    session.expire_all()
    assert session.execute(text("SELECT COUNT(*) FROM leaderboard")).scalar_one() == 0


def test_unimplemented_strategy_fails_loudly(factory: sessionmaker[Session]) -> None:
    with factory() as s, s.begin():
        ensure_model(s, "ollama/test:1b")
        version = ensure_agent_version(
            s, agent_id="pe", version="v1", strategy="plan_execute", system_prompt="x"
        )
        case = ensure_adhoc_case(s, {"prompt": "hi"})
        job = RunJob(case_id=case.id, agent_version_id=version.id, model_id="ollama/test:1b")
    with pytest.raises(NotImplementedError):
        asyncio.run(_runner(factory, ScriptedProvider()).run_one(job))
