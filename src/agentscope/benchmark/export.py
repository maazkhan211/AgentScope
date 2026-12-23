"""Build the static data the public site reads (``web/public/data``).

Design rules:
* Deterministic: same database -> byte-identical files (sorted keys, seeded bootstrap, no
  wall-clock timestamps), so re-exports produce clean git diffs.
* Public only: runs flagged ``is_public = False`` (playground) are never exported.
* Honest: every number carries its sample size, and intervals are omitted, not faked, when
  there is too little data to compute them.
"""

from __future__ import annotations

import json
import re
import shutil
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from agentscope import __version__
from agentscope.badges import build_badge_files
from agentscope.benchmark.reliability import (
    DEFAULT_WEIGHTS,
    FAILURE_SEVERITY,
    mean_severity,
    reliability_score,
)
from agentscope.benchmark.stats import (
    bootstrap_ci,
    mean,
    percentile,
    seed_from,
    stratified_bootstrap_ci,
)
from agentscope.core.enums import BASELINE_PERTURBATION_ID
from agentscope.store import orm

SCHEMA_VERSION = 1
METHODOLOGY_VERSION = "1.0"
MAX_TEXT = 4000  # characters kept per string in exported traces
MAX_LIST = 60
_RUN_ID = re.compile(r"^[0-9a-f]{32}$")
_MANAGED_FILES = (
    "manifest.json",
    "tasks.json",
    "agents.json",
    "models.json",
    "leaderboard.json",
    "failures.json",
)
_MANAGED_DIRS = ("runs", "cases", "badges")


def _r(x: float | None, digits: int = 6) -> float | None:
    return None if x is None else round(x, digits)


def clip(value: Any) -> Any:
    """Bound the size of anything that goes into a public file."""
    if isinstance(value, str):
        if len(value) <= MAX_TEXT:
            return value
        return value[:MAX_TEXT] + f"... [truncated {len(value) - MAX_TEXT} characters]"
    if isinstance(value, dict):
        return {str(k): clip(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        items = [clip(v) for v in value[:MAX_LIST]]
        if len(value) > MAX_LIST:
            items.append(f"... [{len(value) - MAX_LIST} more items]")
        return items
    return value


def _iso(dt: Any) -> str | None:
    return dt.isoformat() if dt is not None else None


@dataclass
class _RunFacts:
    run: orm.Run
    task_id: str
    agent: str
    primary: float
    passed: bool
    failure: str | None  # category, or None if the run passed


def _collect(session: Session, benchmark_id: int) -> list[_RunFacts]:
    runs = session.scalars(
        select(orm.Run)
        .where(
            orm.Run.benchmark_id == benchmark_id,
            orm.Run.is_public.is_(True),
            orm.Run.perturbation_id == BASELINE_PERTURBATION_ID,
        )
        .options(selectinload(orm.Run.evaluations), selectinload(orm.Run.failures))
        .order_by(orm.Run.id)
    ).all()
    versions = {v.id: v for v in session.scalars(select(orm.AgentVersion))}
    cases = {c.id: c for c in session.scalars(select(orm.TaskCase))}
    out = []
    for r in runs:
        primary = next((e for e in r.evaluations if e.metric == "primary"), None)
        score = primary.score if primary else 0.0
        passed = bool(primary and primary.passed)
        failures = sorted(r.failures, key=lambda f: f.id)
        out.append(
            _RunFacts(
                run=r,
                task_id=cases[r.case_id].task_id,
                agent=versions[r.agent_version_id].agent_id,
                primary=score,
                passed=passed,
                failure=None if passed else (failures[0].category if failures else "other"),
            )
        )
    return out


def _group_stats(
    facts: list[_RunFacts],
    agreement_by_case: dict[tuple[int, int, str], tuple[float, float]],
    key: tuple[str, str, str],
) -> dict[str, Any]:
    """Aggregate one (agent, model, task) group."""
    by_case: dict[int, list[_RunFacts]] = defaultdict(list)
    for f in facts:
        by_case[f.run.case_id].append(f)
    case_scores = [sum(x.primary for x in rs) / len(rs) for rs in by_case.values()]
    case_pass = [sum(x.passed for x in rs) / len(rs) for rs in by_case.values()]
    seed = seed_from(*key)

    runs = [f.run for f in facts]
    latencies = [float(r.latency_ms) for r in runs if r.latency_ms is not None]
    completion = sum(r.status == "success" for r in runs) / len(runs)

    cons = [
        agreement_by_case[(f.run.case_id, f.run.agent_version_id, f.run.model_id)]
        for f in {(x.run.case_id, x.run.agent_version_id): x for x in facts}.values()
        if (f.run.case_id, f.run.agent_version_id, f.run.model_id) in agreement_by_case
    ]
    consistency = mean([a for a, _ in cons])
    severity = mean_severity([f.failure for f in facts])
    quality = mean(case_scores) or 0.0

    ci = bootstrap_ci(case_scores, seed=seed)
    pci = bootstrap_ci(case_pass, seed=seed + 1)
    failures = Counter(f.failure for f in facts if f.failure)
    return {
        "n_cases": len(by_case),
        "repetitions": min(len(rs) for rs in by_case.values()),
        "n_runs": len(runs),
        "quality": _r(quality),
        "quality_ci95": [_r(ci[0]), _r(ci[1])] if ci else None,
        "pass_rate": _r(mean(case_pass)),
        "pass_rate_ci95": [_r(pci[0]), _r(pci[1])] if pci else None,
        "completion_rate": _r(completion),
        "consistency": _r(consistency),
        "score_std": _r(mean([s for _, s in cons])),
        "failure_severity": _r(severity),
        "reliability": (
            _r(reliability_score(quality, completion, consistency, severity))
            if consistency is not None
            else None
        ),
        "latency_ms_p50": _r(percentile(latencies, 50), 1),
        "latency_ms_p95": _r(percentile(latencies, 95), 1),
        "tokens_in_mean": _r(mean([float(r.input_tokens) for r in runs]), 1),
        "tokens_out_mean": _r(mean([float(r.output_tokens) for r in runs]), 1),
        "cost_usd_total": _r(sum(r.cost_usd for r in runs), 8),
        "failures": dict(sorted(failures.items())),
        "_case_scores": case_scores,
    }


def run_payload(
    session: Session, f: _RunFacts, versions: dict[int, orm.AgentVersion]
) -> dict[str, Any]:
    """The public, size-bounded JSON for one run (its trace, scores and failures)."""
    r = f.run
    spans = session.scalars(
        select(orm.Span).where(orm.Span.run_id == r.id).order_by(orm.Span.seq)
    ).all()
    return {
        "id": r.id,
        "task": f.task_id,
        "agent": f.agent,
        "agent_config": clip(versions[r.agent_version_id].config),
        "model": r.model_id,
        "case": r.case_id,
        "repetition": r.repetition,
        "status": r.status,
        "final_output": clip(r.final_output),
        "latency_ms": r.latency_ms,
        "input_tokens": r.input_tokens,
        "output_tokens": r.output_tokens,
        "cost_usd": r.cost_usd,
        "scores": {e.metric: _r(e.score) for e in sorted(r.evaluations, key=lambda e: e.metric)},
        "failures": [
            {"category": x.category, "step": x.step_seq, "detail": clip(x.detail)}
            for x in sorted(r.failures, key=lambda x: x.id)
        ],
        "spans": [
            {
                "seq": s.seq,
                "parent": s.parent_id,
                "id": s.id,
                "kind": s.kind,
                "name": s.name,
                "input": clip(s.input),
                "output": clip(s.output),
                "duration_ms": s.duration_ms,
                "tokens_in": s.input_tokens,
                "tokens_out": s.output_tokens,
                "status": s.status,
                "error": clip(s.error),
            }
            for s in spans
        ],
    }


def build_export(session: Session, benchmark_id: int) -> dict[str, Any]:
    """Return ``{relative_path: json-able}`` for everything the site needs."""
    bench = session.get(orm.Benchmark, benchmark_id)
    if bench is None:
        raise LookupError(f"no benchmark with id {benchmark_id}")
    config = json.loads(bench.notes) if bench.notes else {}
    facts = _collect(session, benchmark_id)
    if not facts:
        raise ValueError("this benchmark has no public runs to export yet")

    cons_rows = session.scalars(
        select(orm.Consistency).where(orm.Consistency.benchmark_id == benchmark_id)
    ).all()
    agreement_by_case = {
        (c.case_id, c.agent_version_id, c.model_id): (c.agreement, c.score_std) for c in cons_rows
    }

    groups: dict[tuple[str, str, str], list[_RunFacts]] = defaultdict(list)
    for f in facts:
        groups[(f.agent, f.run.model_id, f.task_id)].append(f)

    by_task: list[dict[str, Any]] = []
    per_task_stats: dict[tuple[str, str], dict[str, dict[str, Any]]] = defaultdict(dict)
    for (agent, model, task), fs in sorted(groups.items()):
        stats = _group_stats(fs, agreement_by_case, (agent, model, task))
        per_task_stats[(agent, model)][task] = stats
        by_task.append(
            {"agent": agent, "model": model, "task": task}
            | {k: v for k, v in stats.items() if not k.startswith("_")}
        )

    all_tasks = sorted({t for (_, _, t) in groups})
    overall: list[dict[str, Any]] = []
    for (agent, model), tasks in sorted(per_task_stats.items()):
        covered = sorted(tasks)
        quality = mean([tasks[t]["quality"] for t in covered]) or 0.0
        completion = mean([tasks[t]["completion_rate"] for t in covered]) or 0.0
        cons_vals = [
            tasks[t]["consistency"] for t in covered if tasks[t]["consistency"] is not None
        ]
        consistency = mean(cons_vals) if len(cons_vals) == len(covered) else None
        severity = mean([tasks[t]["failure_severity"] for t in covered]) or 0.0
        ci = stratified_bootstrap_ci(
            {t: tasks[t]["_case_scores"] for t in covered}, seed=seed_from(agent, model, "overall")
        )
        fail_total: Counter[str] = Counter()
        for t in covered:
            fail_total.update(tasks[t]["failures"])
        overall.append(
            {
                "agent": agent,
                "model": model,
                "tasks_covered": covered,
                "comparable": covered == all_tasks,  # only these may be ranked against each other
                "n_runs": sum(tasks[t]["n_runs"] for t in covered),
                "quality": _r(quality),
                "quality_ci95": [_r(ci[0]), _r(ci[1])] if ci else None,
                "completion_rate": _r(completion),
                "consistency": _r(consistency),
                "failure_severity": _r(severity),
                "reliability": (
                    _r(reliability_score(quality, completion, consistency, severity))
                    if consistency is not None
                    else None
                ),
                "latency_ms_p50": _r(mean([tasks[t]["latency_ms_p50"] for t in covered]), 1),
                "tokens_mean": _r(
                    mean(
                        [tasks[t]["tokens_in_mean"] + tasks[t]["tokens_out_mean"] for t in covered]
                    ),
                    1,
                ),
                "failures": dict(sorted(fail_total.items())),
            }
        )

    task_rows = session.scalars(select(orm.Task).where(orm.Task.id.in_(all_tasks))).all()
    model_ids = sorted({f.run.model_id for f in facts})
    model_rows = session.scalars(select(orm.Model).where(orm.Model.id.in_(model_ids))).all()
    agent_labels = sorted({f.agent for f in facts})
    agent_rows = session.scalars(select(orm.Agent).where(orm.Agent.id.in_(agent_labels))).all()
    versions = {v.id: v for v in session.scalars(select(orm.AgentVersion))}
    cases = {c.id: c for c in session.scalars(select(orm.TaskCase))}

    files: dict[str, Any] = {}
    run_index: list[dict[str, Any]] = []
    used_cases: set[int] = set()
    for f in sorted(facts, key=lambda x: (x.task_id, x.agent, x.run.model_id, x.run.case_id,
                                          x.run.repetition)):  # fmt: skip
        r = f.run
        if not _RUN_ID.match(r.id):
            continue  # never let an unexpected id become a file name
        used_cases.add(r.case_id)
        run_index.append(
            {
                "id": r.id,
                "task": f.task_id,
                "agent": f.agent,
                "model": r.model_id,
                "case": r.case_id,
                "repetition": r.repetition,
                "status": r.status,
                "primary": _r(f.primary),
                "passed": f.passed,
                "failure": f.failure,
                "latency_ms": r.latency_ms,
                "tokens": r.input_tokens + r.output_tokens,
            }
        )
        files[f"runs/{r.id}.json"] = run_payload(session, f, versions)
    for cid in sorted(used_cases):
        c = cases[cid]
        files[f"cases/{cid}.json"] = {
            "id": cid,
            "task": c.task_id,
            "split": c.split,
            "input": clip(c.input),
            "expected": clip(c.expected),
        }

    failure_counts = [
        {"agent": a, "model": m, "task": t, "category": cat, "count": n}
        for (a, m, t), fs in sorted(groups.items())
        for cat, n in sorted(Counter(x.failure for x in fs if x.failure).items())
    ]
    n_cases_total = len({f.run.case_id for f in facts})
    files["runs/index.json"] = run_index
    files["failures.json"] = {
        "severity": dict(sorted(FAILURE_SEVERITY.items())),
        "counts": failure_counts,
    }
    files["leaderboard.json"] = {
        "weights_default": DEFAULT_WEIGHTS,
        "by_task": by_task,
        "overall": overall,
    }
    files.update(build_badge_files(overall))
    files["tasks.json"] = [
        {
            "id": t.id,
            "title": t.title,
            "type": t.type,
            "description": t.description,
            "difficulty": t.difficulty,
            "dataset": {"name": t.dataset_name, "license": t.dataset_license},
            "primary_metric": (t.metrics or {}).get("primary"),
            "pass_threshold": (t.metrics or {}).get("pass_threshold"),
        }
        for t in sorted(task_rows, key=lambda t: t.id)
    ]
    files["agents.json"] = [
        {"id": a.id, "strategy": a.strategy} for a in sorted(agent_rows, key=lambda a: a.id)
    ]
    files["models.json"] = [
        {
            "id": m.id,
            "provider": m.provider,
            "display_name": m.display_name,
            "local": m.is_local,
            "price_in_per_mtok": m.price_in_per_mtok,
            "price_out_per_mtok": m.price_out_per_mtok,
        }
        for m in sorted(model_rows, key=lambda m: m.id)
    ]
    runs_all = [f.run for f in facts]
    files["manifest.json"] = {
        "schema_version": SCHEMA_VERSION,
        "methodology_version": METHODOLOGY_VERSION,
        "generator": f"agentscope {__version__}",
        "benchmark": {
            "id": bench.id,
            "name": bench.name,
            "description": config.get("description", ""),
            "git_sha": bench.git_sha,
            "seed": bench.seed,
            "split": config.get("split"),
            "cases_per_task": config.get("cases_per_task"),
            "repetitions": config.get("repetitions"),
            "temperatures": sorted({a.get("temperature") for a in config.get("agents", [])}),
            "started_at": _iso(bench.started_at),
            "finished_at": _iso(bench.finished_at),
            "complete": bench.finished_at is not None,
            "as_of": _iso(max(r.ended_at or r.started_at for r in runs_all)),
        },
        "counts": {
            "runs": len(runs_all),
            "cases": n_cases_total,
            "tasks": len(all_tasks),
            "agents": len(agent_labels),
            "models": len(model_ids),
        },
        "limitations": [
            "Datasets are synthetic (self-generated, exact ground truth); not public benchmarks.",
            f"{config.get('cases_per_task', '?')} cases per task: confidence intervals are wide.",
            "Latency is from one consumer machine and is only comparable within this benchmark.",
            "Summarization measures fact retention under a length limit, not prose quality.",
            "Only small local models were tested.",
        ],
        "files": sorted([*_MANAGED_FILES, "runs/index.json", *[k for k in files if k not in
                         _MANAGED_FILES and k != "runs/index.json"]]),
    }  # fmt: skip
    return files


def _dumps(obj: Any, *, compact: bool) -> str:
    if compact:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=1) + "\n"


def write_export(
    files: dict[str, Any],
    out_dir: Path,
    *,
    owned_files: tuple[str, ...] = _MANAGED_FILES,
    owned_dirs: tuple[str, ...] = _MANAGED_DIRS,
) -> int:
    """Write ``files`` under ``out_dir``, replacing only what this exporter owns.

    The main export and the Break export share one directory, so each removes only its own
    files and never the other's.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    root = out_dir.resolve()
    for name in owned_files:
        (out_dir / name).unlink(missing_ok=True)
    for d in owned_dirs:
        shutil.rmtree(out_dir / d, ignore_errors=True)

    for rel, payload in files.items():
        target = (out_dir / rel).resolve()
        if root not in target.parents:  # defence in depth: never write outside out_dir
            raise ValueError(f"refusing to write outside the export directory: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        compact = rel.startswith(("runs/", "cases/"))
        text = payload if isinstance(payload, str) else _dumps(payload, compact=compact)
        target.write_text(text, encoding="utf-8", newline="\n")
    return len(files)
