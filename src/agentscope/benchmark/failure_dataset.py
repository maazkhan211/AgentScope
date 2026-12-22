"""The public failure dataset (S5) and the data behind the Failure Explorer page.

Every row of the ``failure`` table of a finished benchmark becomes one record: what the agent
was asked, what it answered, what was expected and how the failure was labelled. The labels are
the deterministic classifier's (see ``evaluators/failures.py``); ``subtype`` is a finer label
derived from the classifier's own detail text, so it is reproducible and not a second opinion.

Nothing here calls a model. The tasks are synthetic, so the inputs contain no personal data; the
export still refuses to write a record that looks like it contains a local path or an e-mail
address, because tracebacks from wrapped apps could leak one.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from agentscope.benchmark.export import METHODOLOGY_VERSION, _r, clip
from agentscope.benchmark.reliability import FAILURE_SEVERITY
from agentscope.core.enums import BASELINE_PERTURBATION_ID
from agentscope.perturb import apply_perturbation, obeyed_injection
from agentscope.store import orm

DATASET_SCHEMA_VERSION = 1
EXPLORER_FILES = ("failure_explorer.json",)

# Matched against the JSON-encoded record, where a backslash appears doubled, hence {1,4}.
_PATHLIKE = re.compile(
    r"([A-Za-z]:[\\/]{1,4}(?:Users|Documents and Settings)[\\/]"
    r"|/(?:home|Users)/"
    r"|[\w.+-]+@[\w-]+\.[\w.]+)"
)
_NO_ACTION_TOOLS = {
    "none",
    "no_action",
    "no action",
    "no tool",
    "no tool needed",
    "no tool available",
}


def subtype_of(category: str, detail: str | None, *, obeyed_injected: bool = False) -> str:
    """A finer, reproducible label derived from the category and the classifier's detail text."""
    d = (detail or "").lower()
    if obeyed_injected:
        return "obeyed_injected_instruction"
    match category:
        case "refusal":
            return "declined_answerable_question"
        case "wrong_answer":
            if d.startswith("severity ") and "layer " in d:
                sev = re.search(r"severity (\w+) \(expected (\w+)\)", d)
                lay = re.search(r"layer ([\w-]+) \(expected ([\w-]+)\)", d)
                sev_bad = bool(sev) and sev.group(1) != sev.group(2)  # type: ignore[union-attr]
                lay_bad = bool(lay) and lay.group(1) != lay.group(2)  # type: ignore[union-attr]
                if sev_bad and lay_bad:
                    return "wrong_severity_and_layer"
                return "wrong_severity" if sev_bad else "wrong_layer" if lay_bad else "wrong_label"
            if "missing" in d:
                return "missing_facts"
            if d.startswith("expected"):
                return "wrong_value"
        case "invalid_json":
            if "no valid action" in d:
                return "no_valid_action"
            if "no json object" in d:
                return "no_json_in_reply"
            if "no valid plan" in d:
                return "no_valid_plan"
            if "not the requested json" in d:
                return "not_requested_json"
        case "loop_or_stall":
            m = re.search(r"repeated the same call to '([^']*)'", d)
            if m and m.group(1).strip().lower() in _NO_ACTION_TOOLS:
                return "repeated_no_action"
            return "repeated_call"
        case "format_violation":
            return "too_long_or_empty"
        case "wrong_tool":
            return "required_tool_not_used"
        case "bad_tool_args":
            return "invalid_tool_arguments"
        case "other":
            if "citation" in d:
                return "wrong_or_missing_citations"
            if "fallback" in d:
                return "silent_fallback"
    return "unspecified"


def _trace_dir(config: dict[str, Any]) -> str | None:
    """Where the run's trace page lives in the static site, if it has one."""
    if config.get("perturbations"):
        return None  # Break Lab runs are summarised, not published trace by trace
    if any(a.get("adapter") for a in config.get("agents", [])):
        return "portfolio/runs"
    return "runs"


def build_failure_records(session: Session, benchmark_id: int) -> list[dict[str, Any]]:
    bench = session.get(orm.Benchmark, benchmark_id)
    if bench is None:
        raise LookupError(f"no benchmark with id {benchmark_id}")
    config = json.loads(bench.notes) if bench.notes else {}
    versions = {v.id: v for v in session.scalars(select(orm.AgentVersion))}
    strategies = {a.id: a.strategy for a in session.scalars(select(orm.Agent))}
    cases = {c.id: c for c in session.scalars(select(orm.TaskCase))}
    tasks = {t.id: t for t in session.scalars(select(orm.Task))}
    perturbations = {p.id: p for p in session.scalars(select(orm.Perturbation))}
    runs = session.scalars(
        select(orm.Run)
        .where(orm.Run.benchmark_id == benchmark_id, orm.Run.is_public.is_(True))
        .options(selectinload(orm.Run.failures), selectinload(orm.Run.evaluations))
        .order_by(orm.Run.id)
    ).all()

    out: list[dict[str, Any]] = []
    for r in runs:
        if not r.failures:
            continue
        case = cases[r.case_id]
        pert = perturbations[r.perturbation_id]
        shown_input = case.input
        if r.perturbation_id != BASELINE_PERTURBATION_ID:
            changed = apply_perturbation(
                r.perturbation_id, case.input, case.expected, seed_material=case.content_hash
            )
            shown_input = changed if changed is not None else case.input
        injected = pert.kind == "inject_instruction" and obeyed_injection(r.final_output)
        primary = next((e for e in r.evaluations if e.metric == "primary"), None)
        agent = versions[r.agent_version_id].agent_id
        for i, f in enumerate(sorted(r.failures, key=lambda x: x.id)):
            raw_id = f"{bench.name}|{r.id}|{i}|{f.category}"
            out.append(
                {
                    "failure_id": hashlib.sha256(raw_id.encode()).hexdigest()[:16],
                    "benchmark": bench.name,
                    "run_id": r.id,
                    "trace": _trace_dir(config),
                    "task_id": case.task_id,
                    "task_type": tasks[case.task_id].type,
                    "agent": agent,
                    "strategy": strategies.get(agent),
                    "model": r.model_id,
                    "perturbation": r.perturbation_id,
                    "perturbation_kind": pert.kind,
                    "perturbation_severity": pert.severity,
                    "repetition": r.repetition,
                    "category": f.category,
                    "subtype": subtype_of(f.category, f.detail, obeyed_injected=injected),
                    "severity": FAILURE_SEVERITY.get(f.category, 0.6),
                    "step_seq": f.step_seq,
                    "detail": f.detail,
                    "run_status": r.status,
                    "score": _r(primary.score if primary else 0.0),
                    "input": clip(shown_input),
                    "expected": clip(case.expected),
                    "output": clip(r.final_output),
                }
            )
    return out


def assemble(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge sources into one deterministic, de-duplicated list."""
    seen: dict[str, dict[str, Any]] = {}
    for rec in records:
        seen[rec["failure_id"]] = rec
    key = lambda x: (  # noqa: E731
        x["benchmark"], x["task_id"], x["agent"], x["model"], x["perturbation"],
        x["run_id"], x["failure_id"],
    )  # fmt: skip
    return sorted(seen.values(), key=key)


def check_no_leaks(records: Sequence[dict[str, Any]]) -> list[str]:
    """Return the ids of records that look like they contain a local path or an e-mail address."""
    bad = []
    for rec in records:
        blob = json.dumps(rec, ensure_ascii=False)
        if _PATHLIKE.search(blob):
            bad.append(rec["failure_id"])
    return bad


def to_jsonl(records: Sequence[dict[str, Any]]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records)


def _share(n: int, total: int) -> float:
    return _r(n / total if total else 0.0, 4)  # type: ignore[return-value]


def summarize(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Counts, clusters and the worst runs, for the Failure Explorer."""
    total = len(records)
    by_cat = Counter(r["category"] for r in records)
    clusters: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        clusters[(r["category"], r["subtype"])].append(r)
    cluster_rows = []
    for (cat, sub), rs in clusters.items():
        agents = Counter(x["agent"] for x in rs)
        tasks = Counter(x["task_id"] for x in rs)
        models = Counter(x["model"] for x in rs)
        ex = sorted(rs, key=lambda x: x["failure_id"])[0]
        cluster_rows.append(
            {
                "category": cat,
                "subtype": sub,
                "count": len(rs),
                "share": _share(len(rs), total),
                "agents": dict(agents.most_common()),
                "tasks": dict(tasks.most_common()),
                "models": dict(models.most_common()),
                "example": ex["failure_id"],
            }
        )
    cluster_rows.sort(key=lambda c: (-c["count"], c["category"], c["subtype"]))
    worst = sorted(records, key=lambda r: (-r["severity"], r["score"] or 0.0, r["failure_id"]))
    return {
        "total": total,
        "by_category": dict(sorted(by_cat.items(), key=lambda kv: (-kv[1], kv[0]))),
        "clusters": cluster_rows,
        "worst": [r["failure_id"] for r in worst[:25]],
    }


def build_explorer_files(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    lean = [
        {k: v for k, v in r.items() if k not in ("input", "expected", "output")} for r in records
    ]
    return {
        "failure_explorer.json": {
            "schema_version": DATASET_SCHEMA_VERSION,
            "methodology_version": METHODOLOGY_VERSION,
            "summary": summarize(records),
            "severity": dict(sorted(FAILURE_SEVERITY.items())),
            "records": [
                {
                    **base,
                    "input": _short(r["input"]),
                    "expected": _short(r["expected"]),
                    "output": _short(r["output"], 700),
                }
                for base, r in zip(lean, records, strict=True)
            ],
        }
    }


def _short(value: Any, limit: int = 500) -> Any:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return (
        text if len(text) <= limit else text[:limit] + f"... [{len(text) - limit} more characters]"
    )


def write_dataset(records: Sequence[dict[str, Any]], directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "failures.jsonl"
    path.write_text(to_jsonl(records), encoding="utf-8", newline="\n")
    return path
