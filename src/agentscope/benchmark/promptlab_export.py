"""Static data for the Prompt Lab page: one agent, a changed prompt, the same cases.

A variant agent (``variant_of`` in the benchmark config) adds text to the task's system prompt.
Everything else (model, temperature, strategy, cases) is identical, so a score difference is a
prompt effect. Because both sides ran the *same cases*, the effect is estimated on the per-case
difference (a paired comparison), which is tighter than comparing two separate intervals.

Honesty rule: the verdict is "better" or "worse" only when the 95% interval of the paired
difference excludes zero. Otherwise it is "within noise", whatever the point estimate says.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentscope.benchmark.export import (
    METHODOLOGY_VERSION,
    SCHEMA_VERSION,
    _collect,
    _group_stats,
    _r,
    _RunFacts,
)
from agentscope.benchmark.stats import bootstrap_ci, seed_from
from agentscope.store import orm

PROMPTLAB_FILES = ("promptlab.json",)


def verdict(ci: tuple[float, float] | None) -> str:
    """Classify a paired-difference interval. ``None`` means too few cases to say anything."""
    if ci is None:
        return "too_few_cases"
    if ci[0] > 0:
        return "better"
    if ci[1] < 0:
        return "worse"
    return "within_noise"


def _case_means(facts: list[_RunFacts]) -> dict[int, float]:
    by_case: dict[int, list[float]] = defaultdict(list)
    for f in facts:
        by_case[f.run.case_id].append(f.primary)
    return {c: sum(v) / len(v) for c, v in by_case.items()}


def paired_effect(
    base: dict[int, float], variant: dict[int, float], *, seed: int
) -> dict[str, Any]:
    """Per-case difference (variant minus base) over the cases both sides ran."""
    common = sorted(set(base) & set(variant))
    diffs = [variant[c] - base[c] for c in common]
    ci = bootstrap_ci(diffs, seed=seed)
    eps = 1e-9
    return {
        "n_cases": len(common),
        "delta": _r(sum(diffs) / len(diffs)) if diffs else None,
        "delta_ci95": [_r(ci[0]), _r(ci[1])] if ci else None,
        "verdict": verdict(ci),
        "wins": sum(d > eps for d in diffs),
        "losses": sum(d < -eps for d in diffs),
        "ties": sum(abs(d) <= eps for d in diffs),
        "cases": [
            {"case": c, "base": _r(base[c]), "variant": _r(variant[c])} for c in common
        ],  # fmt: skip
    }


def build_promptlab_export(session: Session, benchmark_id: int) -> dict[str, Any]:
    bench = session.get(orm.Benchmark, benchmark_id)
    if bench is None:
        raise LookupError(f"no benchmark with id {benchmark_id}")
    config = json.loads(bench.notes) if bench.notes else {}
    variants = {a["label"]: a for a in config.get("agents", []) if a.get("variant_of")}
    if not variants:
        raise ValueError("this benchmark has no prompt-variant agents")
    facts = _collect(session, benchmark_id)
    if not facts:
        raise ValueError("this benchmark has no public runs to export yet")

    versions = {v.id: v for v in session.scalars(select(orm.AgentVersion))}
    cons_rows = session.scalars(
        select(orm.Consistency).where(orm.Consistency.benchmark_id == benchmark_id)
    ).all()
    agreement_by_case = {
        (c.case_id, c.agent_version_id, c.model_id): (c.agreement, c.score_std) for c in cons_rows
    }

    groups: dict[tuple[str, str, str], list[_RunFacts]] = defaultdict(list)
    for f in facts:
        groups[(f.agent, f.run.model_id, f.task_id)].append(f)

    def side(label: str, model: str, task: str) -> dict[str, Any]:
        fs = groups[(label, model, task)]
        stats = _group_stats(fs, agreement_by_case, (label, model, task))
        return {
            "agent": label,
            "system_prompt": versions[fs[0].run.agent_version_id].system_prompt,
            **{k: v for k, v in stats.items() if not k.startswith("_")},
        }

    experiments: list[dict[str, Any]] = []
    for agent, model, task in sorted(groups):
        spec = variants.get(agent)
        if spec is None or (spec["variant_of"], model, task) not in groups:
            continue
        base_label = spec["variant_of"]
        base, var = side(base_label, model, task), side(agent, model, task)
        effect = paired_effect(
            _case_means(groups[(base_label, model, task)]),
            _case_means(groups[(agent, model, task)]),
            seed=seed_from("promptlab", base_label, agent, model, task),
        )
        experiments.append(
            {"task": task, "model": model, "base": base, "variant": var, "effect": effect}
        )
    if not experiments:
        raise ValueError("no variant has runs next to its base agent")

    task_ids = sorted({e["task"] for e in experiments})
    tasks = session.scalars(select(orm.Task).where(orm.Task.id.in_(task_ids))).all()
    return {
        "promptlab.json": {
            "schema_version": SCHEMA_VERSION,
            "methodology_version": METHODOLOGY_VERSION,
            "benchmark": {
                "name": bench.name,
                "description": config.get("description", ""),
                "cases_per_task": config.get("cases_per_task"),
                "repetitions": config.get("repetitions"),
                "seed": config.get("seed"),
                "complete": bench.finished_at is not None,
            },
            "tasks": [{"id": t.id, "title": t.title} for t in sorted(tasks, key=lambda t: t.id)],
            "experiments": experiments,
            "notes": [
                "Each variant adds text to the task's system prompt; nothing else changes.",
                "The effect is the per-case score difference (variant minus base) on the same "
                "cases, with a 95% bootstrap interval. 'Better' or 'worse' means that interval "
                "excludes zero; otherwise the result is within noise.",
                "Small samples and one small model. A prompt that helps here may not help "
                "elsewhere, and a null result does not prove a prompt is useless.",
                "The variant prompts were written before the run and are published as written, "
                "including any that did not help.",
            ],
        }
    }
