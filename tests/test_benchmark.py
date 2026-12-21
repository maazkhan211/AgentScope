from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from agentscope.benchmark import (
    DEFAULT_WEIGHTS,
    BenchmarkConfig,
    agreement,
    bootstrap_ci,
    build_export,
    load_benchmark_config,
    percentile,
    plan_jobs,
    reliability_score,
    run_benchmark,
    write_export,
)
from agentscope.benchmark.plan import get_or_create_benchmark
from agentscope.benchmark.reliability import mean_severity, severity_of
from agentscope.benchmark.stats import mean, seed_from, stratified_bootstrap_ci
from agentscope.cli import main
from agentscope.store import init_db, make_engine, make_session_factory, orm
from agentscope.store.db import session_scope
from agentscope.tasks import load_task_specs, register_task
from tests.fakes import CyclingProvider

TASKS_DIR = Path(__file__).resolve().parent.parent / "tasks"


def cfg_dict(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "name": "t-bench",
        "cases_per_task": 2,
        "repetitions": 2,
        "tasks": ["extract-invoice", "qa-knowledge-base"],
        "models": ["ollama/fake"],
        "agents": [
            {"label": "direct", "strategy": "direct"},
            {
                "label": "direct+inline",
                "strategy": "direct",
                "inline_documents": True,
                "tasks": ["qa-knowledge-base"],
            },
        ],
    }
    base.update(over)
    return base


@pytest.fixture
def factory(tmp_path: Path) -> sessionmaker[Session]:
    engine = make_engine(f"sqlite:///{(tmp_path / 'b.db').as_posix()}")
    init_db(engine)
    f = make_session_factory(engine)
    with session_scope(f) as s:
        for spec in load_task_specs(TASKS_DIR):
            register_task(s, spec)
    return f


def run(factory: sessionmaker[Session], cfg: BenchmarkConfig, **kw: object):  # type: ignore[no-untyped-def]
    kw.setdefault("provider_factory", lambda _m: CyclingProvider(["a", "b"]))
    kw.setdefault("progress", lambda _s: None)
    return asyncio.run(run_benchmark(factory, cfg, **kw))  # type: ignore[arg-type]


# --- config -----------------------------------------------------------------


def test_config_valid_and_defaults() -> None:
    c = BenchmarkConfig.model_validate(cfg_dict())
    assert c.split == "test" and c.limits.timeout_s == 120


@pytest.mark.parametrize(
    "over",
    [
        {"name": "Bad Name!"},
        {"repetitions": 0},
        {"repetitions": 99},
        {"models": ["ollama/a", "ollama/a"]},
        {"models": ["noslash"]},
        {"agents": [{"label": "x", "strategy": "plan_execute"}]},
        {"agents": []},
    ],
)
def test_config_rejects(over: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        BenchmarkConfig.model_validate(cfg_dict(**over))


def test_shipped_benchmark_config_loads() -> None:
    root = Path(__file__).resolve().parent.parent
    cfg = load_benchmark_config(root / "benchmarks" / "m4-first-benchmark.yaml")
    assert cfg.repetitions >= 3


def test_config_file_must_be_mapping(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text("- a\n- b\n")
    with pytest.raises(ValueError):
        load_benchmark_config(p)


# --- planning ---------------------------------------------------------------


def test_plan_counts_and_order(factory: sessionmaker[Session]) -> None:
    cfg = BenchmarkConfig.model_validate(cfg_dict())
    with session_scope(factory) as s:
        b = get_or_create_benchmark(s, cfg)
        jobs = plan_jobs(s, cfg, b.id)
    # extract: 1 agent, qa: 2 agents -> 3 (task, agent) pairs * 2 cases * 2 reps
    assert len(jobs) == 12
    reps = [j.repetition for j in jobs]
    assert reps == sorted(reps)  # repetition-major: a stop leaves every cell sampled
    assert {j.agent_label for j in jobs if j.task_id == "extract-invoice"} == {"direct"}


def test_changed_config_is_refused(factory: sessionmaker[Session]) -> None:
    with session_scope(factory) as s:
        get_or_create_benchmark(s, BenchmarkConfig.model_validate(cfg_dict()))
    with session_scope(factory) as s, pytest.raises(ValueError, match="different configuration"):
        get_or_create_benchmark(s, BenchmarkConfig.model_validate(cfg_dict(repetitions=3)))


def test_unknown_task_is_refused(factory: sessionmaker[Session]) -> None:
    cfg = BenchmarkConfig.model_validate(cfg_dict(tasks=["nope"]))
    with session_scope(factory) as s:
        b = get_or_create_benchmark(s, cfg)
        with pytest.raises(ValueError):
            plan_jobs(s, cfg, b.id)


# --- execution --------------------------------------------------------------


def count_runs(factory: sessionmaker[Session]) -> int:
    with factory() as s:
        return int(s.scalar(select(func.count()).select_from(orm.Run)) or 0)


def test_full_run_then_resume_is_noop(factory: sessionmaker[Session]) -> None:
    cfg = BenchmarkConfig.model_validate(cfg_dict())
    out = run(factory, cfg)
    assert out.executed == 12 and out.complete and out.stopped_because is None
    assert count_runs(factory) == 12
    again = run(factory, cfg)
    assert again.executed == 0 and again.already_done == 12
    assert count_runs(factory) == 12
    with factory() as s:
        assert s.scalar(select(orm.Benchmark.finished_at)) is not None


def test_deadline_stops_and_resumes(factory: sessionmaker[Session]) -> None:
    cfg = BenchmarkConfig.model_validate(cfg_dict())
    out = run(factory, cfg, max_minutes=1e-9)
    assert out.executed <= 1 and out.remaining >= 11 and out.stopped_because  # clock is coarse
    with factory() as s:
        assert s.scalar(select(orm.Benchmark.finished_at)) is None
    assert run(factory, cfg).executed == 12 - out.executed


def test_unreachable_provider_aborts_early(factory: sessionmaker[Session]) -> None:
    cfg = BenchmarkConfig.model_validate(cfg_dict())
    out = run(factory, cfg, provider_factory=lambda _m: CyclingProvider(fail=True))
    assert out.stopped_because and "unreachable" in out.stopped_because
    assert out.executed == 5  # not 12


def test_retry_errors_replaces_errored_runs(factory: sessionmaker[Session]) -> None:
    cfg = BenchmarkConfig.model_validate(cfg_dict())
    run(factory, cfg, provider_factory=lambda _m: CyclingProvider(fail=True))
    out = run(factory, cfg, retry_errors=True)
    assert out.complete
    with factory() as s:
        statuses = set(s.scalars(select(orm.Run.status)))
    assert "error" not in statuses


def test_benchmark_runs_are_free_only(factory: sessionmaker[Session]) -> None:
    cfg = BenchmarkConfig.model_validate(cfg_dict(models=["openai/gpt-4o"]))
    out = run(factory, cfg)
    assert out.executed > 0
    with factory() as s:
        assert float(s.scalar(select(func.sum(orm.Run.cost_usd))) or 0.0) == 0.0


# --- stats ------------------------------------------------------------------


def test_percentile_basics() -> None:
    assert percentile([], 50) is None
    assert percentile([5.0], 95) == 5.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.5
    assert percentile([1.0, 2.0, 3.0, 4.0], 100) == 4.0


def test_mean_empty_is_none() -> None:
    assert mean([]) is None and mean([1.0, 3.0]) == 2.0


def test_bootstrap_deterministic_and_bracketing() -> None:
    vals = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]
    a = bootstrap_ci(vals, seed=1)
    assert a == bootstrap_ci(vals, seed=1)
    assert a is not None and a[0] <= mean(vals) <= a[1]  # type: ignore[operator]
    wide = [i / 17 for i in range(18)]
    assert bootstrap_ci(wide, seed=1) != bootstrap_ci(wide, seed=2)


def test_bootstrap_needs_data_and_constant_is_degenerate() -> None:
    assert bootstrap_ci([0.5], seed=1) is None
    assert bootstrap_ci([], seed=1) is None
    assert bootstrap_ci([0.5, 0.5, 0.5], seed=1) == (0.5, 0.5)


def test_more_data_narrows_interval() -> None:
    small = bootstrap_ci([0.0, 1.0] * 3, seed=3)
    large = bootstrap_ci([0.0, 1.0] * 60, seed=3)
    assert small and large and (large[1] - large[0]) < (small[1] - small[0])


def test_stratified_requires_two_per_stratum() -> None:
    assert stratified_bootstrap_ci({"a": [1.0, 0.0], "b": [1.0]}, seed=1) is None
    ci = stratified_bootstrap_ci({"a": [1.0, 0.0, 1.0], "b": [0.5, 0.5]}, seed=1)
    assert ci is not None and 0 <= ci[0] <= ci[1] <= 1


def test_seed_from_is_stable() -> None:
    assert seed_from("a", "b") == seed_from("a", "b") != seed_from("b", "a")


# --- consistency / reliability ---------------------------------------------


def test_agreement() -> None:
    assert agreement(["Paris", " paris ", "PARIS"]) == 1.0
    assert agreement(["a", "a", "b"]) == pytest.approx(2 / 3)
    assert agreement(["a", "b", "c"]) == pytest.approx(1 / 3)


def test_reliability_formula() -> None:
    assert reliability_score(1, 1, 1, 0) == pytest.approx(1.0)
    assert reliability_score(0, 0, 0, 1) == pytest.approx(0.0)
    expected = 0.5 * 0.8 + 0.2 * 0.5 + 0.2 * 0.6 + 0.1 * (1 - 0.4)
    assert reliability_score(0.8, 0.5, 0.6, 0.4) == pytest.approx(expected)
    assert math.isclose(sum(DEFAULT_WEIGHTS.values()), 1.0)


def test_reliability_validates() -> None:
    with pytest.raises(ValueError):
        reliability_score(1.5, 1, 1, 0)
    with pytest.raises(ValueError):
        reliability_score(1, 1, 1, 0, weights={"quality": 1.0})


def test_severity() -> None:
    assert severity_of("hallucination") == 1.0
    assert mean_severity([None, None]) == 0.0  # passes count as zero severity
    assert mean_severity(["hallucination", None]) == 0.5


# --- export -----------------------------------------------------------------


@pytest.fixture
def finished(factory: sessionmaker[Session]) -> Callable[[], tuple[int, sessionmaker[Session]]]:
    cfg = BenchmarkConfig.model_validate(cfg_dict())
    run(factory, cfg)

    def get() -> tuple[int, sessionmaker[Session]]:
        with factory() as s:
            return int(s.scalar(select(orm.Benchmark.id)) or 0), factory

    return get


def test_export_structure(finished, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    bid, factory = finished()
    with factory() as s:
        files = build_export(s, bid)
    out = tmp_path / "data"
    write_export(files, out)
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["schema_version"] == 1 and manifest["benchmark"]["complete"] is True
    board = json.loads((out / "leaderboard.json").read_text())
    assert board["overall"] and board["by_task"]
    for row in board["overall"]:
        # direct+inline only covers one of two tasks, so it must not be ranked as comparable
        assert row["comparable"] == (row["agent"] == "direct")
    index = json.loads((out / "runs" / "index.json").read_text())
    assert len(index) == 12
    first = json.loads((out / "runs" / f"{index[0]['id']}.json").read_text())
    assert first["spans"] and "scores" in first
    assert (out / "cases" / f"{index[0]['case']}.json").exists()


def test_export_is_byte_identical(finished, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    bid, factory = finished()
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        with factory() as s:
            write_export(build_export(s, bid), d)
    names = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    assert names == sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    for n in names:
        assert (a / n).read_bytes() == (b / n).read_bytes()


def test_export_excludes_private_runs(finished, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    bid, factory = finished()
    with session_scope(factory) as s:
        victim = s.scalars(select(orm.Run)).first()
        assert victim is not None
        victim.is_public = False
        vid = victim.id
    with factory() as s:
        files = build_export(s, bid)
    assert f"runs/{vid}.json" not in files
    assert len(files["runs/index.json"]) == 11


def test_write_export_removes_stale_and_stays_inside(tmp_path: Path) -> None:
    out = tmp_path / "data"
    (out / "runs").mkdir(parents=True)
    (out / "runs" / "stale.json").write_text("{}")
    (out / "keep.txt").write_text("mine")
    write_export({"manifest.json": {"a": 1}}, out)
    assert not (out / "runs" / "stale.json").exists()
    assert (out / "keep.txt").read_text() == "mine"  # files it doesn't own are untouched
    with pytest.raises(ValueError, match="outside"):
        write_export({"../escape.json": {}}, out)


def test_export_without_runs_is_an_error(factory: sessionmaker[Session]) -> None:
    with session_scope(factory) as s:
        b = get_or_create_benchmark(s, BenchmarkConfig.model_validate(cfg_dict()))
        bid = b.id
    with factory() as s, pytest.raises(ValueError, match="no public runs"):
        build_export(s, bid)
    with factory() as s, pytest.raises(LookupError):
        build_export(s, 999)


def test_export_truncates_long_text() -> None:
    from agentscope.benchmark.export import MAX_TEXT, clip

    out = clip({"x": "a" * (MAX_TEXT + 50), "y": list(range(100))})
    assert "truncated 50 characters" in out["x"]
    assert len(out["y"]) == 61


# --- CLI --------------------------------------------------------------------


def test_cli_bench_flow(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg = tmp_path / "c.yaml"
    cfg.write_text(
        "name: cli-bench\ncases_per_task: 1\nrepetitions: 2\ntasks: [extract-invoice]\n"
        "models: [ollama/none]\nagents:\n  - {label: direct, strategy: direct}\n"
    )
    db = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"
    base = ["--db", db]
    assert main([*base, "bench-run", str(cfg), "--tasks-dir", str(TASKS_DIR), "--dry-run"]) == 0
    assert "2 runs planned" in capsys.readouterr().out
    assert main([*base, "bench-status"]) == 0
    assert "cli-bench" in capsys.readouterr().out
    out_dir = tmp_path / "data"
    assert main([*base, "bench-export", "--benchmark", "cli-bench", "--out", str(out_dir)]) == 2
    assert main([*base, "bench-export", "--benchmark", "missing", "--out", str(out_dir)]) == 2
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: BAD NAME\n")
    assert main([*base, "bench-run", str(bad)]) == 2
