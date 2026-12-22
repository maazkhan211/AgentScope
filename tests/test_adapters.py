from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from agentscope.adapters import external
from agentscope.adapters.external import AdapterSpec, parse_result
from agentscope.agents.base import AgentFailure
from agentscope.benchmark import BenchmarkConfig, plan_jobs
from agentscope.benchmark.plan import get_or_create_benchmark
from agentscope.core import FailureCategory, RunStatus, SpanKind
from agentscope.core.limits import RunLimits
from agentscope.runner import RunJob, Runner
from agentscope.store import make_session_factory, orm
from agentscope.store.catalog import ensure_adhoc_case, ensure_agent_version, ensure_model
from agentscope.store.db import session_scope
from agentscope.tasks import load_task_specs, register_task
from tests.fakes import ScriptedProvider

FAKE = Path(__file__).resolve().parent / "fake_adapter.py"
TASKS_DIR = Path(__file__).resolve().parent.parent / "tasks"


def fake_spec(name: str, fixed_model: str | None = None) -> AdapterSpec:
    return AdapterSpec(
        name=name,
        command=[sys.executable, str(FAKE)],
        cwd=FAKE.parent,
        tasks=["qa-knowledge-base"],
        fixed_model=fixed_model,
        commit="abc1234",
    )


@pytest.fixture
def fake_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(external, "resolve_adapter", lambda name: fake_spec(name))


@pytest.fixture
def factory(session: Session) -> sessionmaker[Session]:
    return make_session_factory(session.get_bind())  # type: ignore[arg-type]


def run_prompts(
    factory: sessionmaker[Session],
    prompts: list[str],
    *,
    timeout_s: float = 30.0,
    model: str = "ollama/m1",
) -> list[Any]:
    with factory() as s, s.begin():
        m = ensure_model(s, model)
        version = ensure_agent_version(
            s,
            agent_id="fake-app",
            version="v1",
            strategy="external",
            system_prompt="",
            config={"adapter": "fake", "task": "qa-knowledge-base", "protocol": "external/1"},
        )
        jobs = []
        for p in prompts:
            c = ensure_adhoc_case(s, {"prompt": p})
            jobs.append(
                RunJob(case_id=c.id, agent_version_id=version.id, model_id=m.id, is_public=False)
            )

    async def go() -> list[Any]:
        runner = Runner(
            factory,
            limits=RunLimits(timeout_s=timeout_s),
            provider_factory=lambda _n: ScriptedProvider(),
            concurrency=1,
        )
        try:
            return [await runner.run_one(j) for j in jobs]
        finally:
            await external.shutdown_workers()

    return asyncio.run(go())


def test_answer_steps_and_stray_output(fake_adapter: None, factory: sessionmaker[Session]) -> None:
    (rec,) = run_prompts(factory, ["hello"])
    assert rec.status is RunStatus.SUCCESS
    assert rec.final_output.startswith("echo:hello|model=m1")  # stray prints did not corrupt it
    kinds = [s.kind for s in rec.spans]
    assert SpanKind.RETRIEVAL in kinds and SpanKind.LLM_CALL in kinds
    assert rec.input_tokens == 11 and rec.output_tokens == 3
    assert rec.cost_usd == 0.0


def test_one_worker_serves_many_runs(fake_adapter: None, factory: sessionmaker[Session]) -> None:
    recs = run_prompts(factory, ["a", "b", "c"])
    pids = {re.search(r"pid=(\d+)", r.final_output).group(1) for r in recs}  # type: ignore[union-attr]
    assert len(pids) == 1  # started once, not once per run


def test_app_reported_failure_is_a_failed_run(
    fake_adapter: None, factory: sessionmaker[Session]
) -> None:
    (rec,) = run_prompts(factory, ["FAIL"])
    assert rec.status is RunStatus.FAILED
    assert rec.failures[0].category is FailureCategory.OTHER
    assert "app said no" in (rec.failures[0].detail or "")


def test_crash_is_contained_and_the_next_run_gets_a_fresh_worker(
    fake_adapter: None, factory: sessionmaker[Session]
) -> None:
    first, crash, after = run_prompts(factory, ["x", "CRASH", "y"])
    assert crash.status is RunStatus.FAILED and "exited" in (crash.failures[0].detail or "")
    assert after.status is RunStatus.SUCCESS
    pid = lambda r: re.search(r"pid=(\d+)", r.final_output).group(1)  # noqa: E731
    assert pid(first) != pid(after)


def test_timeout_kills_the_worker(fake_adapter: None, factory: sessionmaker[Session]) -> None:
    hang, after = run_prompts(factory, ["HANG", "ok"], timeout_s=2.0)
    assert hang.status is RunStatus.TIMEOUT
    assert after.status is RunStatus.SUCCESS


def test_the_app_never_sees_our_secrets(
    fake_adapter: None, factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MY_SECRET_API_KEY", "hunter2")
    (rec,) = run_prompts(factory, ["ENV"])
    assert rec.final_output == ""


def test_fixed_model_apps_refuse_to_be_mislabelled(
    monkeypatch: pytest.MonkeyPatch, factory: sessionmaker[Session]
) -> None:
    monkeypatch.setattr(
        external, "resolve_adapter", lambda name: fake_spec(name, fixed_model="ollama/llama3.1")
    )
    (rec,) = run_prompts(factory, ["x"], model="ollama/qwen2.5:3b")
    assert rec.status is RunStatus.FAILED and "always uses" in (rec.failures[0].detail or "")


def test_unset_adapter_gives_setup_instructions(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(external, "ROOT", tmp_path)
    (tmp_path / "adapters").mkdir()
    (tmp_path / "adapters" / "registry.json").write_text(
        '{"fake": {"tasks": [], "commit": "x", "fixed_model": null}}'
    )
    (rec,) = run_prompts(factory, ["x"])
    assert rec.status is RunStatus.FAILED
    assert "setup_adapters.py fake" in (rec.failures[0].detail or "")


def test_parse_result_validation() -> None:
    assert parse_result('@@AGENTSCOPE_RESULT@@{"answer": "a"}')["answer"] == "a"
    for bad in (
        "@@AGENTSCOPE_RESULT@@{nope",
        '@@AGENTSCOPE_RESULT@@{"x": 1}',
        "@@AGENTSCOPE_RESULT@@[]",
    ):
        with pytest.raises(AgentFailure):
            parse_result(bad)


def test_unknown_adapter_name() -> None:
    with pytest.raises(ValueError, match="unknown adapter"):
        external.resolve_adapter("does-not-exist")


# --- config and planning ------------------------------------------------------------------


def cfg(**over: Any) -> BenchmarkConfig:
    base: dict[str, Any] = {
        "name": "t-portfolio",
        "cases_per_task": 2,
        "repetitions": 1,
        "tasks": ["qa-knowledge-base", "triage-log"],
        "models": ["ollama/llama3.1", "ollama/qwen2.5:3b"],
        "agents": [
            {"label": "direct", "strategy": "direct", "temperature": 0.0},
            {
                "label": "agentic-rag",
                "strategy": "external",
                "adapter": "agentic-rag",
                "models": ["ollama/llama3.1"],
            },
            {
                "label": "triagent",
                "strategy": "external",
                "adapter": "triagent",
                "models": ["ollama/llama3.1"],
            },
        ],
    }
    base.update(over)
    return BenchmarkConfig.model_validate(base)


def test_external_needs_an_adapter_and_vice_versa() -> None:
    with pytest.raises(ValueError, match="adapter"):
        cfg(agents=[{"label": "x", "strategy": "external"}])
    with pytest.raises(ValueError, match="adapter"):
        cfg(agents=[{"label": "x", "strategy": "direct", "adapter": "triagent"}])
    with pytest.raises(ValueError, match="unknown adapter"):
        cfg(agents=[{"label": "x", "strategy": "external", "adapter": "nope"}])


def test_agent_models_must_be_benchmark_models() -> None:
    with pytest.raises(ValueError, match="not in 'models'"):
        cfg(agents=[{"label": "d", "strategy": "direct", "models": ["ollama/other"]}])


def test_plan_gives_each_adapter_only_its_tasks_and_models(tmp_path: Path) -> None:
    from agentscope.store import init_db, make_engine

    engine = make_engine(f"sqlite:///{(tmp_path / 'p.db').as_posix()}")
    init_db(engine)
    f = make_session_factory(engine)
    with session_scope(f) as s:
        for spec in load_task_specs(TASKS_DIR):
            register_task(s, spec)
    c = cfg()
    with session_scope(f) as s:
        b = get_or_create_benchmark(s, c)
        jobs = plan_jobs(s, c, b.id)
        by = {(j.agent_label, j.task_id, j.model_id) for j in jobs}
        cfgs = {v.agent_id: v.config for v in s.query(orm.AgentVersion)}
    assert ("agentic-rag", "qa-knowledge-base", "ollama/llama3.1") in by
    assert not any(a == "agentic-rag" and t == "triage-log" for a, t, _ in by)
    assert not any(a == "triagent" and t == "qa-knowledge-base" for a, t, _ in by)
    assert not any(a in ("agentic-rag", "triagent") and m == "ollama/qwen2.5:3b" for a, _, m in by)
    assert {m for a, _, m in by if a == "direct"} == {"ollama/llama3.1", "ollama/qwen2.5:3b"}
    assert (
        cfgs["agentic-rag"]["adapter_commit"] and cfgs["agentic-rag"]["task"] == "qa-knowledge-base"
    )
    engine.dispose()


def test_fixed_model_adapter_rejects_other_models() -> None:
    from agentscope.benchmark.plan import _models_for

    c = cfg(
        models=["ollama/qwen2.5:3b"],
        agents=[{"label": "agentic-rag", "strategy": "external", "adapter": "agentic-rag"}],
    )
    with pytest.raises(ValueError, match="only runs on"):
        _models_for(c.agents[0], c)


def test_portfolio_export_end_to_end_includes_consistency(
    fake_adapter: None, tmp_path: Path
) -> None:
    """A real (fake-adapter) run through the portfolio exporter: own-work label, pinned commit, and
    consistency filled in (it was once silently blank)."""
    from agentscope.benchmark import build_portfolio_export, run_benchmark
    from agentscope.store import init_db, make_engine

    engine = make_engine(f"sqlite:///{(tmp_path / 'e.db').as_posix()}")
    init_db(engine)
    f = make_session_factory(engine)
    with session_scope(f) as s:
        for spec in load_task_specs(TASKS_DIR):
            register_task(s, spec)
    c = cfg(
        tasks=["qa-knowledge-base"],
        models=["ollama/llama3.1"],
        repetitions=2,
        agents=[{"label": "agentic-rag", "strategy": "external", "adapter": "agentic-rag"}],
    )
    out = asyncio.run(run_benchmark(f, c, progress=lambda _s: None))
    assert out.remaining == 0
    with f() as s:
        bid = s.scalar(select(orm.Benchmark.id))
        assert bid is not None
        data = build_portfolio_export(s, bid)["portfolio.json"]
    (row,) = data["rows"]
    assert row["own_work"] is True and row["agent"] == "agentic-rag"
    assert row["consistency"] is not None
    assert any(a["label"] == "agentic-rag" and a["commit"] for a in data["agents"])
    engine.dispose()
