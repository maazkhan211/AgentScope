"""Executes runs: builds the agent, enforces limits, records a trace, persists it."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from agentscope.agents.base import AgentContext, AgentFailure
from agentscope.agents.registry import build_agent
from agentscope.core.enums import (
    BASELINE_PERTURBATION_ID,
    FailureCategory,
    RunStatus,
)
from agentscope.core.limits import BudgetExceeded, RunLimits
from agentscope.core.models import FailureRecord, RunRecord
from agentscope.evaluators.persist import evaluate_stored_run
from agentscope.providers.base import LLMProvider, ProviderError
from agentscope.providers.registry import get_provider, split_model_id
from agentscope.store import orm
from agentscope.store.db import session_scope
from agentscope.store.repository import load_run, save_run
from agentscope.tools import CassetteMode, CassetteStore, build_toolset
from agentscope.tracing import TraceBuilder

ProviderFactory = Callable[[str], LLMProvider]


@dataclass(frozen=True)
class RunJob:
    """One unit of work: a case, run by one agent version on one model."""

    case_id: int
    agent_version_id: int
    model_id: str
    benchmark_id: int | None = None
    repetition: int = 0
    perturbation_id: str = BASELINE_PERTURBATION_ID
    is_public: bool = True
    # Perturbed input to use instead of the stored case input (Break mode). Scoring still uses
    # the case's expected answer, which perturbations are designed not to change.
    input_override: dict[str, Any] | None = None


class Runner:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        limits: RunLimits | None = None,
        provider_factory: ProviderFactory = get_provider,
        concurrency: int = 2,
        cassette_dir: Path | None = None,
        cassette_mode: CassetteMode = CassetteMode.LIVE,
        auto_evaluate: bool = True,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        self._sessions = session_factory
        self._limits = limits or RunLimits()
        self._provider_factory = provider_factory
        self._semaphore = asyncio.Semaphore(concurrency)
        self._cassette_dir = cassette_dir
        self._cassette_mode = cassette_mode
        self._auto_evaluate = auto_evaluate

    # -- public API -------------------------------------------------------------------------

    async def run_one(self, job: RunJob) -> RunRecord | None:
        """Run a job and persist it. Returns ``None`` if it was already done (resume)."""
        async with self._semaphore:
            return await self._run_one(job)

    async def run_many(self, jobs: Sequence[RunJob]) -> list[RunRecord]:
        """Run jobs concurrently (bounded). Already-completed jobs are skipped."""
        results = await asyncio.gather(*(self.run_one(j) for j in jobs))
        return [r for r in results if r is not None]

    # -- internals --------------------------------------------------------------------------

    def _already_done(self, session: Session, job: RunJob) -> bool:
        # Resume only applies inside a benchmark. Ad-hoc runs (no benchmark) always run.
        if job.benchmark_id is None:
            return False
        return (
            session.scalar(
                select(orm.Run.id).where(
                    orm.Run.benchmark_id == job.benchmark_id,
                    orm.Run.case_id == job.case_id,
                    orm.Run.agent_version_id == job.agent_version_id,
                    orm.Run.model_id == job.model_id,
                    orm.Run.perturbation_id == job.perturbation_id,
                    orm.Run.repetition == job.repetition,
                )
            )
            is not None
        )

    async def _run_one(self, job: RunJob) -> RunRecord | None:
        with session_scope(self._sessions) as session:
            if self._already_done(session, job):
                return None
            case = session.get(orm.TaskCase, job.case_id)
            version = session.get(orm.AgentVersion, job.agent_version_id)
            model = session.get(orm.Model, job.model_id)
            if case is None or version is None or model is None:
                raise LookupError(
                    f"missing catalog row for job: case={case is not None} "
                    f"agent_version={version is not None} model={model is not None}"
                )
            agent = build_agent(version.agent.strategy, version.system_prompt, version.config)
            case_input: dict[str, Any] = dict(
                job.input_override if job.input_override is not None else case.input
            )
            tool_names: list[str] = list((version.config or {}).get("tools", []))
            cassette_name = case.content_hash[:16]
            prices = (model.price_in_per_mtok, model.price_out_per_mtok)

        cassette = (
            CassetteStore(self._cassette_dir / f"{cassette_name}.json", self._cassette_mode)
            if self._cassette_dir is not None
            else None
        )
        tools = build_toolset(tool_names, case_input, cassette=cassette)
        provider_name, model_name = split_model_id(job.model_id)
        trace = TraceBuilder(price_in_per_mtok=prices[0], price_out_per_mtok=prices[1])
        started_at = datetime.now(UTC)
        t0 = time.perf_counter()
        status = RunStatus.SUCCESS
        output: str | None = None
        failures: list[FailureRecord] = []

        try:
            provider = self._provider_factory(provider_name)
            ctx = AgentContext(
                provider=provider,
                model_name=model_name,
                trace=trace,
                case_input=case_input,
                limits=self._limits,
                tools=tools,
            )
            async with asyncio.timeout(self._limits.timeout_s):
                output = await agent.run(ctx)
        except TimeoutError:
            status = RunStatus.TIMEOUT
            failures.append(
                FailureRecord(
                    category=FailureCategory.TIMEOUT,
                    detail=f"run exceeded {self._limits.timeout_s:g}s",
                )
            )
        except AgentFailure as exc:
            status = RunStatus.FAILED
            failures.append(FailureRecord(category=exc.category, detail=exc.detail))
        except BudgetExceeded as exc:
            status = RunStatus.BUDGET_EXCEEDED
            failures.append(FailureRecord(category=FailureCategory.OTHER, detail=str(exc)))
        except ProviderError as exc:
            status = RunStatus.ERROR
            failures.append(FailureRecord(category=FailureCategory.OTHER, detail=str(exc)))
        except Exception as exc:  # an agent bug must not kill a whole benchmark
            status = RunStatus.ERROR
            failures.append(
                FailureRecord(
                    category=FailureCategory.OTHER, detail=f"{type(exc).__name__}: {exc}"[:500]
                )
            )

        record = RunRecord(
            id=uuid.uuid4().hex,
            case_id=job.case_id,
            agent_version_id=job.agent_version_id,
            model_id=job.model_id,
            benchmark_id=job.benchmark_id,
            repetition=job.repetition,
            perturbation_id=job.perturbation_id,
            status=status,
            final_output=output,
            started_at=started_at,
            ended_at=datetime.now(UTC),
            latency_ms=int((time.perf_counter() - t0) * 1000),
            input_tokens=trace.input_tokens,
            output_tokens=trace.output_tokens,
            cost_usd=trace.cost_usd,
            is_public=job.is_public,
            spans=trace.spans,
            failures=failures,
        )
        with session_scope(self._sessions) as session:
            save_run(session, record)
            evaluated = self._auto_evaluate and evaluate_stored_run(session, record.id) is not None
            if evaluated:  # return the run with its scores and classified failure attached
                record = load_run(session, record.id) or record
        return record
