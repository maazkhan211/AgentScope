"""Turn a benchmark config into an ordered list of jobs."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentscope.agents.registry import versioned_config
from agentscope.benchmark.config import AgentSpec, BenchmarkConfig
from agentscope.runner import RunJob
from agentscope.store import orm
from agentscope.store.catalog import content_hash, ensure_agent_version, ensure_model
from agentscope.tools import KNOWN_TOOLS


@dataclass(frozen=True)
class PlannedJob:
    job: RunJob
    task_id: str
    agent_label: str
    model_id: str
    case_index: int  # position of the case within its task's selected cases
    repetition: int


def git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, check=True
        )
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def get_or_create_benchmark(session: Session, cfg: BenchmarkConfig) -> orm.Benchmark:
    """Reuse the benchmark with this name (so a stopped run can resume), else create it."""
    existing = session.scalar(select(orm.Benchmark).where(orm.Benchmark.name == cfg.name))
    if existing is not None:
        if existing.notes and existing.notes != cfg.model_dump_json():
            raise ValueError(
                f"benchmark {cfg.name!r} already exists with a different configuration; "
                "choose a new name instead of editing a benchmark that has results"
            )
        return existing
    row = orm.Benchmark(
        name=cfg.name, git_sha=git_sha(), seed=cfg.seed, notes=cfg.model_dump_json()
    )
    session.add(row)
    session.flush()
    return row


def _task_ids(session: Session, cfg: BenchmarkConfig) -> list[str]:
    available = [
        t.id
        for t in session.scalars(select(orm.Task).order_by(orm.Task.id))
        if (t.metrics or {}).get("primary")
    ]
    if cfg.tasks == "all":
        return available
    unknown = sorted(set(cfg.tasks) - set(available))
    if unknown:
        raise ValueError(f"unknown task(s): {', '.join(unknown)}; run `agentscope tasks-load`")
    return list(cfg.tasks)


def _agent_tools(spec: AgentSpec, recommended: list[str]) -> list[str]:
    if spec.strategy == "direct":
        return []
    tools = recommended if spec.tools == "auto" else list(spec.tools)
    unknown = sorted(set(tools) - set(KNOWN_TOOLS))
    if unknown:
        raise ValueError(f"agent {spec.label!r}: unknown tool(s) {', '.join(unknown)}")
    return tools


def plan_jobs(session: Session, cfg: BenchmarkConfig, benchmark_id: int) -> list[PlannedJob]:
    """Build every (task, case, agent, model, repetition) job.

    Order is repetition-major, then case, task, agent, model. A benchmark that is stopped
    early therefore still covers every configuration evenly, only at a lower repetition count,
    instead of finishing some agents completely and never starting others.
    """
    for model_id in cfg.models:
        ensure_model(session, model_id)

    cases: dict[str, list[orm.TaskCase]] = {}
    tasks: dict[str, orm.Task] = {}
    for tid in _task_ids(session, cfg):
        task = session.get(orm.Task, tid)
        assert task is not None
        picked = list(
            session.scalars(
                select(orm.TaskCase)
                .where(orm.TaskCase.task_id == tid, orm.TaskCase.split == cfg.split.value)
                .order_by(orm.TaskCase.id)
                .limit(cfg.cases_per_task)
            )
        )
        if not picked:
            raise ValueError(f"task {tid!r} has no {cfg.split.value} cases")
        tasks[tid], cases[tid] = task, picked

    versions: dict[tuple[str, str], int] = {}
    for tid, task in tasks.items():
        cfg_task = dict(task.metrics)
        for spec in cfg.agents:
            if spec.tasks is not None and tid not in spec.tasks:
                continue
            user_cfg: dict[str, object] = {"temperature": spec.temperature}
            tools = _agent_tools(spec, list(cfg_task.get("recommended_tools", [])))
            if tools:
                user_cfg["tools"] = tools
            if spec.inline_documents:
                user_cfg["inline_documents"] = True
            config = versioned_config(spec.strategy, user_cfg)
            label = "p-" + content_hash({"prompt": cfg_task["system_prompt"], "config": config})[:8]
            version = ensure_agent_version(
                session,
                agent_id=spec.label,
                version=label,
                strategy=spec.strategy,
                system_prompt=cfg_task["system_prompt"],
                config=config,
            )
            versions[(tid, spec.label)] = version.id

    planned: list[PlannedJob] = []
    max_cases = max(len(c) for c in cases.values())
    for rep in range(cfg.repetitions):
        for ci in range(max_cases):
            for tid in tasks:
                if ci >= len(cases[tid]):
                    continue
                for spec in cfg.agents:
                    vid = versions.get((tid, spec.label))
                    if vid is None:
                        continue
                    for model_id in cfg.models:
                        job = RunJob(
                            case_id=cases[tid][ci].id,
                            agent_version_id=vid,
                            model_id=model_id,
                            benchmark_id=benchmark_id,
                            repetition=rep,
                            is_public=True,
                        )
                        planned.append(PlannedJob(job, tid, spec.label, model_id, ci, rep))
    return planned
