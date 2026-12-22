from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from agentscope.adapters import external
from agentscope.benchmark import (
    BenchmarkConfig,
    build_portfolio_export,
    run_benchmark,
    write_export,
)
from agentscope.benchmark.portfolio_export import PORTFOLIO_DIRS, PORTFOLIO_FILES
from agentscope.cli import main
from agentscope.core.enums import Split
from agentscope.evaluators.scoring import score_triage
from agentscope.store import init_db, make_engine, make_session_factory, orm
from agentscope.store.db import session_scope
from agentscope.tasks import load_task_specs, register_task
from agentscope.tasks.generators import generate_cases, triage_severity
from tests.fakes import CyclingProvider
from tests.test_adapters import fake_spec

TASKS_DIR = Path(__file__).resolve().parent.parent / "tasks"
EXP = {"severity": "high", "layer": "network"}


def spec():  # type: ignore[no-untyped-def]
    return next(s for s in load_task_specs(TASKS_DIR) if s.id == "triage-log")


@pytest.mark.parametrize(
    ("scope", "recovered", "env", "expected"),
    [
        ("all", False, "prod", "critical"),
        ("all", True, "prod", "high"),
        ("some", False, "prod", "high"),
        ("some", True, "prod", "medium"),
        ("one", False, "prod", "medium"),
        ("one", True, "prod", "low"),
        ("all", False, "staging", "high"),
        ("all", False, "dev", "medium"),
        ("one", True, "dev", "low"),  # clamped, never below low
    ],
)
def test_severity_rule(scope: str, recovered: bool, env: str, expected: str) -> None:
    assert triage_severity(scope, recovered, env) == expected


def test_generator_is_deterministic_and_covers_every_severity() -> None:
    a, b = generate_cases(spec(), Split.TEST), generate_cases(spec(), Split.TEST)
    assert [c.input for c in a] == [c.input for c in b]
    assert {c.expected["severity"] for c in a} == {"low", "medium", "high", "critical"}
    assert {c.expected["layer"] for c in a} <= {
        "database", "network", "application", "cache", "external-api", "infrastructure"
    }  # fmt: skip
    dev = generate_cases(spec(), Split.DEV)
    assert not {c.input["prompt"] for c in dev} & {c.input["prompt"] for c in a}


def test_log_text_does_not_contain_the_label() -> None:
    for c in generate_cases(spec(), Split.TEST):
        text = c.input["prompt"].split("Log:\n", 1)[1].lower()
        assert f'"severity": "{c.expected["severity"]}"' not in text


def test_scoring() -> None:
    assert score_triage(EXP, json.dumps(EXP)).primary == 1.0
    one_off = score_triage(EXP, '{"severity": "medium", "layer": "network"}')
    assert one_off.primary == pytest.approx(0.7 * (2 / 3) + 0.3)
    wrong_layer = score_triage(EXP, '{"severity": "high", "layer": "cache"}')
    assert wrong_layer.primary == pytest.approx(0.7)
    far = score_triage(EXP, '{"severity": "low", "layer": "network"}')
    assert far.primary == pytest.approx(0.7 * (1 / 3) + 0.3)
    assert score_triage(EXP, '{"severity": " HIGH ", "layer": "Network"}').primary == 1.0
    assert score_triage(EXP, "nonsense").primary == 0.0
    assert score_triage(EXP, '{"severity": "urgent", "layer": "network"}').primary == pytest.approx(
        0.3
    )


# --- portfolio export ------------------------------------------------------------------------


@pytest.fixture
def factory(tmp_path: Path) -> sessionmaker[Session]:
    engine = make_engine(f"sqlite:///{(tmp_path / 'pf.db').as_posix()}")
    init_db(engine)
    f = make_session_factory(engine)
    with session_scope(f) as s:
        for t in load_task_specs(TASKS_DIR):
            register_task(s, t)
    return f


def cfg() -> BenchmarkConfig:
    return BenchmarkConfig.model_validate(
        {
            "name": "t-portfolio",
            "cases_per_task": 2,
            "repetitions": 1,
            "tasks": ["qa-knowledge-base", "triage-log"],
            "models": ["ollama/llama3.1"],
            "agents": [
                {
                    "label": "direct",
                    "strategy": "direct",
                    "temperature": 0.0,
                    "tasks": ["triage-log"],
                },
                {"label": "agentic-rag", "strategy": "external", "adapter": "agentic-rag"},
                {"label": "triagent", "strategy": "external", "adapter": "triagent"},
            ],
        }
    )


def run_portfolio(factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(external, "resolve_adapter", lambda name: fake_spec(name))
    asyncio.run(
        run_benchmark(
            factory,
            cfg(),
            provider_factory=lambda _m: CyclingProvider(["x"]),
            progress=lambda _s: None,
        )
    )


def test_portfolio_export(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    run_portfolio(factory, monkeypatch)
    with factory() as s:
        bid = s.scalar(select(orm.Benchmark.id))
        assert bid is not None
        files = build_portfolio_export(s, bid)
    data = files["portfolio.json"]
    own = {a["label"]: a for a in data["agents"]}
    assert own["agentic-rag"]["own_work"] and own["agentic-rag"]["commit"]
    assert own["agentic-rag"]["repo"].startswith("https://github.com/")
    assert not own["direct"]["own_work"] and own["direct"]["repo"] is None
    pairs = {(r["agent"], r["task"]) for r in data["rows"]}
    assert ("agentic-rag", "qa-knowledge-base") in pairs and ("triagent", "triage-log") in pairs
    assert ("triagent", "qa-knowledge-base") not in pairs
    assert any(k.startswith("portfolio/runs/") for k in files) and "portfolio/index.json" in files
    assert data["notes"]

    out = tmp_path / "data"
    (out / "runs").mkdir(parents=True)
    (out / "runs" / "keep.json").write_text("{}")  # belongs to the main export
    write_export(files, out, owned_files=PORTFOLIO_FILES, owned_dirs=PORTFOLIO_DIRS)
    assert (out / "portfolio.json").exists() and (out / "runs" / "keep.json").exists()


def test_portfolio_export_requires_adapter_agents(
    factory: sessionmaker[Session],
) -> None:
    plain = BenchmarkConfig.model_validate(
        {
            "name": "plain",
            "cases_per_task": 1,
            "repetitions": 1,
            "tasks": ["triage-log"],
            "models": ["ollama/m"],
            "agents": [{"label": "direct", "strategy": "direct"}],
        }
    )
    asyncio.run(
        run_benchmark(
            factory,
            plain,
            provider_factory=lambda _m: CyclingProvider(["x"]),
            progress=lambda _s: None,
        )
    )
    with factory() as s:
        bid = s.scalar(select(orm.Benchmark.id))
        assert bid is not None
        with pytest.raises(ValueError, match="no adapter"):
            build_portfolio_export(s, bid)


def test_cli_portfolio_flag(tmp_path: Path) -> None:
    db = f"sqlite:///{(tmp_path / 'c.db').as_posix()}"
    assert main(["--db", db, "bench-export", "--benchmark", "nope", "--portfolio"]) == 2
