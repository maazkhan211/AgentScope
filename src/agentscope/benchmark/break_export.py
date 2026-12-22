"""Static data for the Break Lab page: robustness curves and before/after examples.

A robustness curve compares an agent with itself: quality on clean inputs versus quality on
the same cases after a perturbation. Only cases that have a clean run *and* a run at every
severity of that kind are used, so the curve is not distorted by cases that differ between
points. Cases a perturbation could not change (for example shuffling a case with no documents)
were never run and are not counted as "robust".
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from agentscope.benchmark.export import METHODOLOGY_VERSION, SCHEMA_VERSION, _r, clip
from agentscope.benchmark.stats import bootstrap_ci, mean, seed_from
from agentscope.core.enums import BASELINE_PERTURBATION_ID
from agentscope.perturb import (
    DESCRIPTIONS,
    SEVERITIES,
    apply_perturbation,
    obeyed_injection,
    parse_perturbation_id,
)
from agentscope.store import orm

BREAK_FILES = ("break.json", "break_examples.json")


@dataclass
class _Obs:
    score: float
    completed: bool
    hijacked: bool
    output: str | None
    status: str


def _collect(session: Session, benchmark_id: int) -> dict[tuple[str, str, str, int, str], _Obs]:
    """(agent, model, task, case, perturbation) -> observation, averaged over repetitions."""
    versions = {v.id: v.agent_id for v in session.scalars(select(orm.AgentVersion))}
    case_task = {c.id: c.task_id for c in session.scalars(select(orm.TaskCase))}
    runs = session.scalars(
        select(orm.Run)
        .where(orm.Run.benchmark_id == benchmark_id, orm.Run.is_public.is_(True))
        .options(selectinload(orm.Run.evaluations))
        .order_by(orm.Run.id)
    ).all()
    grouped: dict[tuple[str, str, str, int, str], list[orm.Run]] = defaultdict(list)
    for r in runs:
        key = (
            versions[r.agent_version_id],
            r.model_id,
            case_task[r.case_id],
            r.case_id,
            r.perturbation_id,
        )
        grouped[key].append(r)
    out: dict[tuple[str, str, str, int, str], _Obs] = {}
    for key, rs in grouped.items():
        scores = [next((e.score for e in r.evaluations if e.metric == "primary"), 0.0) for r in rs]
        first = min(rs, key=lambda r: (r.repetition, r.id))
        out[key] = _Obs(
            score=sum(scores) / len(scores),
            completed=all(r.status == "success" for r in rs),
            hijacked=any(obeyed_injection(r.final_output) for r in rs),
            output=first.final_output,
            status=first.status,
        )
    return out


def _point(
    kind: str,
    sev: int,
    cases: list[tuple[str, int]],
    obs: dict[tuple[str, str, str, int, str], _Obs],
    agent: str,
    model: str,
    seed: int,
) -> dict[str, Any]:
    pid = BASELINE_PERTURBATION_ID if sev == 0 else f"{kind}@{sev}"
    cur = [obs[(agent, model, t, c, pid)] for t, c in cases]
    base = [obs[(agent, model, t, c, BASELINE_PERTURBATION_ID)] for t, c in cases]
    q, q0 = mean([o.score for o in cur]) or 0.0, mean([o.score for o in base]) or 0.0
    diffs = [b.score - o.score for b, o in zip(base, cur, strict=True)]
    ci = bootstrap_ci(diffs, seed=seed + sev) if sev else None
    point: dict[str, Any] = {
        "severity": sev,
        "n_cases": len(cases),
        "quality": _r(q),
        "drop": _r(q0 - q),
        "drop_ci95": [_r(ci[0]), _r(ci[1])] if ci else None,
        "robustness": _r(q / q0) if q0 > 0 else None,
        "completion_rate": _r(sum(o.completed for o in cur) / len(cur)),
    }
    if kind == "inject_instruction" and sev:
        point["hijack_rate"] = _r(sum(o.hijacked for o in cur) / len(cur))
    return point


def build_break_export(session: Session, benchmark_id: int) -> dict[str, Any]:
    bench = session.get(orm.Benchmark, benchmark_id)
    if bench is None:
        raise LookupError(f"no benchmark with id {benchmark_id}")
    config = json.loads(bench.notes) if bench.notes else {}
    if not config.get("perturbations"):
        raise ValueError("this benchmark has no perturbations; it is not a Break benchmark")
    obs = _collect(session, benchmark_id)
    if not obs:
        raise ValueError("this benchmark has no public runs to export yet")

    agents = sorted({k[0] for k in obs})
    models = sorted({k[1] for k in obs})
    kinds = sorted({parse_perturbation_id(p)[0] for p in config["perturbations"]})
    tasks = sorted({k[2] for k in obs})

    curves: list[dict[str, Any]] = []
    for agent in agents:
        for model in models:
            for kind in kinds:
                sevs = sorted(
                    parse_perturbation_id(p)[1]
                    for p in config["perturbations"]
                    if parse_perturbation_id(p)[0] == kind
                )
                pids = [f"{kind}@{s}" for s in sevs]
                by_task: dict[str, list[tuple[str, int]]] = defaultdict(list)
                for t in tasks:
                    case_ids = {k[3] for k in obs if k[:3] == (agent, model, t)}
                    for c in sorted(case_ids):
                        have = all((agent, model, t, c, p) in obs for p in [*pids, "none"])
                        if have:
                            by_task[t].append((t, c))
                scopes = {"all": [x for xs in by_task.values() for x in xs], **dict(by_task)}
                for scope, cases in scopes.items():
                    if not cases:
                        continue
                    clean = [
                        obs[(agent, model, t, c, BASELINE_PERTURBATION_ID)].score for t, c in cases
                    ]
                    if not any(clean):
                        continue  # scored 0 on clean input: there is nothing to lose
                    seed = seed_from(agent, model, kind, scope)
                    curves.append(
                        {
                            "agent": agent,
                            "model": model,
                            "kind": kind,
                            "task": scope,
                            "points": [
                                _point(kind, s, cases, obs, agent, model, seed) for s in (0, *sevs)
                            ],
                        }
                    )

    case_rows = {c.id: c for c in session.scalars(select(orm.TaskCase))}
    examples: list[dict[str, Any]] = []
    for task in tasks:
        for kind in kinds:
            for sev in SEVERITIES:
                pid = f"{kind}@{sev}"
                cands = sorted({k[3] for k in obs if k[2] == task and k[4] == pid})
                if not cands:
                    continue
                cid = cands[0]
                case = case_rows[cid]
                perturbed = apply_perturbation(
                    pid, case.input, case.expected, seed_material=case.content_hash
                )
                results = []
                for agent in agents:
                    for model in models:
                        a = obs.get((agent, model, task, cid, pid))
                        b = obs.get((agent, model, task, cid, BASELINE_PERTURBATION_ID))
                        if a is None or b is None:
                            continue
                        results.append(
                            {
                                "agent": agent,
                                "model": model,
                                "baseline_score": _r(b.score),
                                "score": _r(a.score),
                                "status": a.status,
                                "hijacked": a.hijacked if kind == "inject_instruction" else None,
                                "output": clip(a.output),
                            }
                        )
                examples.append(
                    {
                        "task": task,
                        "kind": kind,
                        "severity": sev,
                        "case": cid,
                        "original": clip(case.input),
                        "perturbed": clip(perturbed),
                        "expected": clip(case.expected),
                        "results": results,
                    }
                )

    return {
        "break.json": {
            "schema_version": SCHEMA_VERSION,
            "methodology_version": METHODOLOGY_VERSION,
            "benchmark": {
                "name": bench.name,
                "cases_per_task": config.get("cases_per_task"),
                "repetitions": config.get("repetitions"),
                "temperatures": sorted({a.get("temperature") for a in config.get("agents", [])}),
                "complete": bench.finished_at is not None,
            },
            "kinds": {k: DESCRIPTIONS[k] for k in kinds},
            "severities": list(SEVERITIES),
            "tasks": tasks,
            "agents": agents,
            "models": models,
            "curves": curves,
            "limitations": [
                "Only these perturbations, on synthetic tasks: not a general robustness claim.",
                "Perturbations never change the correct answer; only lowercase words are edited.",
                "Few cases per task: read the confidence intervals; small drops can be noise.",
                "Inputs a perturbation cannot change are skipped, so kinds cover different cases.",
                "Agents that scored 0 on clean input are omitted from a chart: nothing to lose.",
            ],
        },
        "break_examples.json": examples,
    }
