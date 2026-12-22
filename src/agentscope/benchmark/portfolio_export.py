"""Static data for the Portfolio page: the maker's own agents next to ordinary baselines.

The agents wrapped by adapters (S9) are the repository owner's own work. To avoid any appearance
of bias they are labelled as such, run on the same cases with the same scorers as everything
else, and every deviation from "run unchanged" is stated in the data (what the adapter does, the
pinned commit, how failures such as an app's silent fallback are counted).
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentscope.benchmark.export import (
    _RUN_ID,
    METHODOLOGY_VERSION,
    SCHEMA_VERSION,
    _collect,
    _group_stats,
    _r,
    _RunFacts,
    run_payload,
)
from agentscope.store import orm

PORTFOLIO_FILES = ("portfolio.json",)
PORTFOLIO_DIRS = ("portfolio",)


def build_portfolio_export(session: Session, benchmark_id: int) -> dict[str, Any]:
    bench = session.get(orm.Benchmark, benchmark_id)
    if bench is None:
        raise LookupError(f"no benchmark with id {benchmark_id}")
    config = json.loads(bench.notes) if bench.notes else {}
    adapters = {a["label"]: a["adapter"] for a in config.get("agents", []) if a.get("adapter")}
    if not adapters:
        raise ValueError("this benchmark has no adapter (portfolio) agents")
    facts = _collect(session, benchmark_id)
    if not facts:
        raise ValueError("this benchmark has no public runs to export yet")

    registry = json.loads(
        (Path(__file__).resolve().parents[3] / "adapters" / "registry.json").read_text(
            encoding="utf-8"
        )
    )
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

    rows: list[dict[str, Any]] = []
    for (agent, model, task), fs in sorted(groups.items()):
        stats = _group_stats(fs, agreement_by_case, (agent, model, task))
        details = Counter(
            (x.failure, (d.detail or "")[:120]) for x in fs if x.failure for d in x.run.failures[:1]
        )
        rows.append(
            {
                "agent": agent,
                "model": model,
                "task": task,
                "own_work": agent in adapters,
                "adapter": adapters.get(agent),
                **{k: v for k, v in stats.items() if not k.startswith("_")},
                "failure_details": [
                    {"category": c or "other", "detail": d, "count": n}
                    for (c, d), n in details.most_common(3)
                ],
            }
        )

    files: dict[str, Any] = {}
    index: list[dict[str, Any]] = []
    for f in sorted(facts, key=lambda x: (x.task_id, x.agent, x.run.case_id, x.run.repetition)):
        if not _RUN_ID.match(f.run.id):
            continue
        index.append(
            {
                "id": f.run.id,
                "task": f.task_id,
                "agent": f.agent,
                "model": f.run.model_id,
                "case": f.run.case_id,
                "repetition": f.run.repetition,
                "status": f.run.status,
                "primary": _r(f.primary),
                "passed": f.passed,
                "failure": f.failure,
                "latency_ms": f.run.latency_ms,
            }  # fmt: skip
        )
        files[f"portfolio/runs/{f.run.id}.json"] = run_payload(session, f, versions)
    files["portfolio/index.json"] = index

    task_ids = sorted({f.task_id for f in facts})
    tasks = session.scalars(select(orm.Task).where(orm.Task.id.in_(task_ids))).all()
    files["portfolio.json"] = {
        "schema_version": SCHEMA_VERSION,
        "methodology_version": METHODOLOGY_VERSION,
        "benchmark": {
            "name": bench.name,
            "cases_per_task": config.get("cases_per_task"),
            "repetitions": config.get("repetitions"),
            "complete": bench.finished_at is not None,
        },
        "tasks": [{"id": t.id, "title": t.title} for t in sorted(tasks, key=lambda t: t.id)],
        "agents": [
            {
                "label": a["label"],
                "strategy": a["strategy"],
                "own_work": bool(a.get("adapter")),
                "adapter": a.get("adapter"),
                "repo": registry[a["adapter"]]["repo"] if a.get("adapter") else None,
                "commit": registry[a["adapter"]]["commit"] if a.get("adapter") else None,
            }
            for a in config.get("agents", [])
        ],
        "rows": rows,
        "notes": [
            "Agents marked 'own work' are repositories by the maker of AgentScope, run through a "
            "small adapter at a pinned commit; their code is not modified.",
            "Each adapter maps the task input to the app's native input and its output back to "
            "the task's answer format. The adapters are in the repository (adapters/).",
            "Apps that hard-code a model are run on that model; baselines use the same model.",
            "Steps inside an adapter run are reported by the adapter, not measured by AgentScope.",
            "Small samples: read the intervals. These are not claims about the apps in general.",
        ],
    }
    return files
