"""Run a planned benchmark: resumable, time-boxed, and honest about what did not finish."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from agentscope.benchmark.config import BenchmarkConfig
from agentscope.benchmark.consistency import compute_consistency
from agentscope.benchmark.plan import PlannedJob, get_or_create_benchmark, plan_jobs
from agentscope.core.enums import RunStatus
from agentscope.core.limits import RunLimits
from agentscope.core.models import RunRecord
from agentscope.providers.base import LLMProvider
from agentscope.providers.registry import get_provider
from agentscope.runner import Runner
from agentscope.store import orm
from agentscope.store.db import session_scope
from agentscope.tools import CassetteMode

ABORT_AFTER_UNREACHABLE = 5  # consecutive "cannot reach provider" errors


@dataclass
class BenchmarkOutcome:
    benchmark_id: int
    planned: int = 0
    already_done: int = 0
    executed: int = 0
    remaining: int = 0
    stopped_because: str | None = None  # None = finished everything
    seconds: float = 0.0
    statuses: dict[str, int] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        return self.remaining == 0


def _unreachable(rec: RunRecord) -> bool:
    return rec.status is RunStatus.ERROR and any(
        "Cannot reach" in (f.detail or "") or "No API key" in (f.detail or "") for f in rec.failures
    )


def delete_errored_runs(session: Session, benchmark_id: int) -> int:
    """Remove runs that ended in ``error`` so a re-run retries them. Returns how many."""
    n = session.scalar(
        select(func.count())
        .select_from(orm.Run)
        .where(orm.Run.benchmark_id == benchmark_id, orm.Run.status == RunStatus.ERROR.value)
    )
    session.execute(
        delete(orm.Run).where(
            orm.Run.benchmark_id == benchmark_id, orm.Run.status == RunStatus.ERROR.value
        )
    )
    return int(n or 0)


async def run_benchmark(
    factory: sessionmaker[Session],
    cfg: BenchmarkConfig,
    *,
    max_minutes: float | None = None,
    retry_errors: bool = False,
    provider_factory: Callable[[str], LLMProvider] = get_provider,
    progress: Callable[[str], None] = print,
    cassette_dir: Path | None = None,
    cassette_mode: CassetteMode = CassetteMode.LIVE,
) -> BenchmarkOutcome:
    with session_scope(factory) as session:
        bench = get_or_create_benchmark(session, cfg)
        if retry_errors:
            removed = delete_errored_runs(session, bench.id)
            if removed:
                progress(f"retrying {removed} previously errored run(s)")
        if bench.started_at is None:
            bench.started_at = datetime.now(UTC)
        bench_id = bench.id
        plan = plan_jobs(session, cfg, bench_id)

    outcome = BenchmarkOutcome(benchmark_id=bench_id, planned=len(plan))
    limits = RunLimits(
        timeout_s=cfg.limits.timeout_s,
        max_steps=cfg.limits.max_steps,
        max_output_tokens=cfg.limits.max_output_tokens,
        max_cost_usd=0.0,  # benchmarks are free-only by construction
    )
    runner = Runner(
        factory,
        limits=limits,
        provider_factory=provider_factory,
        concurrency=1,  # one at a time so latency numbers are comparable
        cassette_dir=cassette_dir,
        cassette_mode=cassette_mode,
    )

    from agentscope.adapters import prewarm, shutdown_workers

    adapter_of = {a.label: a.adapter for a in cfg.agents if a.adapter is not None}
    wanted = {
        (adapter_of[pj.agent_label], pj.model_id) for pj in plan if pj.agent_label in adapter_of
    }
    try:
        for name, model in sorted(wanted):
            progress(f"starting adapter {name} (loads its models once; can take a minute)")
            await prewarm(name, model.split("/", 1)[1])
        return await _loop(factory, cfg, plan, bench_id, outcome, runner, max_minutes, progress)
    finally:
        await shutdown_workers()


async def _loop(
    factory: sessionmaker[Session],
    cfg: BenchmarkConfig,
    plan: list[PlannedJob],
    bench_id: int,
    outcome: BenchmarkOutcome,
    runner: Runner,
    max_minutes: float | None,
    progress: Callable[[str], None],
) -> BenchmarkOutcome:
    started = time.monotonic()
    deadline = started + max_minutes * 60 if max_minutes else None
    unreachable_in_a_row = 0
    durations: list[float] = []
    todo: list[PlannedJob] = plan

    for n, pj in enumerate(todo, start=1):
        if deadline is not None and time.monotonic() >= deadline:
            outcome.stopped_because = f"time limit of {max_minutes:g} minutes reached"
            break
        t0 = time.monotonic()
        rec = await runner.run_one(pj.job)
        if rec is None:
            outcome.already_done += 1
            continue
        durations.append(time.monotonic() - t0)
        outcome.executed += 1
        outcome.statuses[rec.status.value] = outcome.statuses.get(rec.status.value, 0) + 1

        score = next((e.score for e in rec.evaluations if e.metric == "primary"), 0.0)
        left = len(todo) - n
        eta = (sum(durations) / len(durations)) * left / 60
        progress(
            f"[{n}/{len(todo)}] {pj.model_id} {pj.agent_label:<14} {pj.task_id:<22} "
            f"case{pj.case_index} rep{pj.repetition} {pj.perturbation_id:<20} "
            f"-> {rec.status.value:<9} "
            f"{score:.2f} ({durations[-1]:.1f}s, ~{eta:.0f} min left)"
        )

        unreachable_in_a_row = unreachable_in_a_row + 1 if _unreachable(rec) else 0
        if unreachable_in_a_row >= ABORT_AFTER_UNREACHABLE:
            outcome.stopped_because = (
                f"provider unreachable {ABORT_AFTER_UNREACHABLE} times in a row "
                "(is Ollama running?); stopped instead of recording thousands of errors"
            )
            break

    outcome.seconds = time.monotonic() - started
    with session_scope(factory) as session:
        done = int(
            session.scalar(
                select(func.count()).select_from(orm.Run).where(orm.Run.benchmark_id == bench_id)
            )
            or 0
        )
        outcome.remaining = max(0, len(plan) - done)
        final = session.get(orm.Benchmark, bench_id)
        assert final is not None
        if outcome.remaining == 0:
            final.finished_at = datetime.now(UTC)
        compute_consistency(session, bench_id)
    return outcome
