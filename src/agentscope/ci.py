"""``agentscope ci-run``: test your own agent in CI and fail the build when it gets worse.

Your agent is any program that speaks the worker protocol (see ``agentscope.adapters.sdk``). It
is run on a fixed, seeded set of generated cases, scored by the same deterministic scorers as
the website, and compared with a baseline file you keep in your repository.

Exit codes: 0 passed, 1 regression (or below the minimum score), 2 the check itself could not
run (bad settings, agent would not start, baseline made with different settings).

What the check can and cannot tell you: the cases are fixed, so a change in score comes from
your agent, but an agent that is itself random will move a little between runs. The report says
whether the baseline falls inside the new score's 95% interval, which means the drop may be
noise. Use more cases or repetitions, or a low temperature, to tighten it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select

from agentscope.adapters.external import AdapterSpec, clear_adhoc, register_adhoc
from agentscope.agents.base import AgentFailure
from agentscope.badges import badge_for
from agentscope.benchmark import BenchmarkConfig, build_export, run_benchmark
from agentscope.benchmark.export import METHODOLOGY_VERSION
from agentscope.providers.base import ChatMessage, LLMResponse, ProviderError
from agentscope.store import init_db, make_engine, make_session_factory, orm
from agentscope.store.db import session_scope
from agentscope.tasks import load_task_specs, register_task

REPORT_VERSION = 1
_SLUG = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,39}$")


class CiError(Exception):
    """The check could not be carried out (exit code 2)."""


@dataclass
class CiSettings:
    command: str
    label: str = "my-agent"
    cwd: Path = Path(".")
    tasks: list[str] = field(default_factory=list)
    tasks_dir: Path = Path("tasks")
    cases: int = 5
    repetitions: int = 1
    model: str = "external/agent"
    seed: int = 21
    timeout_s: float = 60.0
    baseline: Path | None = None
    max_drop: float = 0.05
    min_score: float | None = None
    update_baseline: bool = False
    require_baseline: bool = False
    pass_env: list[str] = field(default_factory=list)
    db: str | None = None


class _NoProvider:
    """External agents bring their own model; the harness must never call one for them."""

    name = "external"

    async def chat(self, model: str, messages: Sequence[ChatMessage], **_: Any) -> LLMResponse:
        raise ProviderError("an external agent runs its own model; the harness does not")


@dataclass
class CiResult:
    exit_code: int
    report: dict[str, Any]
    verdict: dict[str, Any]
    markdown: str


def _split_command(command: str) -> list[str]:
    parts = shlex.split(command, posix=os.name != "nt")
    if not parts:
        raise CiError("--agent-cmd is empty")
    if parts[0] in ("python", "python3", "py"):
        # The worker gets a minimal environment, so `python` on PATH could be another
        # interpreter. Use the one running this command: it has agentscope installed.
        parts[0] = sys.executable
    return parts


def _validate(s: CiSettings) -> None:
    if not _SLUG.match(s.label):
        raise CiError("--label must be a short slug like 'my-agent'")
    if not s.cwd.is_dir():
        raise CiError(f"--cwd {s.cwd} is not a directory")
    if not 1 <= s.cases <= 50 or not 1 <= s.repetitions <= 10:
        raise CiError("--cases must be 1-50 and --repetitions 1-10")
    if not 0 <= s.max_drop <= 1 or (s.min_score is not None and not 0 <= s.min_score <= 1):
        raise CiError("--max-drop and --min-score must be between 0 and 1")
    if "/" not in s.model:
        raise CiError("--model must look like '<provider>/<name>', for example 'ollama/qwen2.5:3b'")
    if s.update_baseline and s.baseline is None:
        raise CiError("--update-baseline needs --baseline PATH")
    if s.require_baseline and s.baseline is None:
        raise CiError("--require-baseline needs --baseline PATH")


def _fingerprint(session: Any, benchmark_id: int) -> str:
    """Hash of the exact cases that were run, so a baseline is never compared across case sets."""
    hashes = sorted(
        session.scalars(
            select(orm.TaskCase.content_hash)
            .join(orm.Run, orm.Run.case_id == orm.TaskCase.id)
            .where(orm.Run.benchmark_id == benchmark_id)
            .distinct()
        )
    )
    return hashlib.sha256("\n".join(hashes).encode()).hexdigest()[:16]


def _command_fingerprint(s: CiSettings) -> dict[str, Any]:
    return {
        "tasks": sorted(s.tasks),
        "cases_per_task": s.cases,
        "repetitions": s.repetitions,
        "seed": s.seed,
    }


async def _execute(s: CiSettings, progress: Callable[[str], None]) -> dict[str, Any]:
    spec = AdapterSpec(
        name=s.label,
        command=_split_command(s.command),
        cwd=s.cwd.resolve(),
        tasks=list(s.tasks),
        fixed_model=None,
        commit="ci",
        env_pass=tuple(s.pass_env),
    )
    clear_adhoc()
    try:
        register_adhoc(spec)
    except ValueError as exc:
        raise CiError(str(exc)) from exc
    try:
        cfg = BenchmarkConfig.model_validate(
            {
                "name": f"ci-{s.label}",
                "seed": s.seed,
                "cases_per_task": s.cases,
                "repetitions": s.repetitions,
                "tasks": s.tasks,
                "models": [s.model],
                "agents": [{"label": s.label, "strategy": "external", "adapter": s.label}],
                "limits": {"timeout_s": s.timeout_s},
            }
        )
    except ValueError as exc:
        raise CiError(f"invalid settings: {exc}") from exc

    with tempfile.TemporaryDirectory() as tmp:
        engine = make_engine(s.db or f"sqlite:///{(Path(tmp) / 'ci.db').as_posix()}")
        try:
            init_db(engine)
            factory = make_session_factory(engine)
            known = (
                {sp.id for sp in load_task_specs(s.tasks_dir)} if s.tasks_dir.is_dir() else set()
            )
            missing = sorted(set(s.tasks) - known)
            if missing:
                raise CiError(
                    f"unknown task(s) {', '.join(missing)}; available: {', '.join(sorted(known))}"
                )
            with session_scope(factory) as session:
                for sp in load_task_specs(s.tasks_dir):
                    register_task(session, sp)
            try:
                outcome = await run_benchmark(
                    factory, cfg, provider_factory=lambda _n: _NoProvider(), progress=progress
                )
            except ValueError as exc:
                raise CiError(str(exc)) from exc
            except (AgentFailure, OSError) as exc:
                raise CiError(f"could not start your agent: {exc}") from exc
            if outcome.statuses.get("error"):
                raise CiError(
                    f"{outcome.statuses['error']} run(s) ended in a harness error, not an agent "
                    "failure; the score would be meaningless. See the log above."
                )
            if outcome.remaining:
                raise CiError(outcome.stopped_because or "the run did not finish")
            with factory() as session:
                bench = session.scalar(select(orm.Benchmark))
                assert bench is not None
                files = build_export(session, bench.id)
                fingerprint = _fingerprint(session, bench.id)
        finally:
            engine.dispose()

    board = files["leaderboard.json"]
    (overall,) = board["overall"]
    by_task = {r["task"]: r for r in board["by_task"]}
    return {
        "report_version": REPORT_VERSION,
        "methodology_version": METHODOLOGY_VERSION,
        "agent": s.label,
        "model": s.model,
        "settings": {**_command_fingerprint(s), "cases_fingerprint": fingerprint},
        "overall": {
            "quality": overall["quality"],
            "quality_ci95": overall["quality_ci95"],
            "completion_rate": overall["completion_rate"],
            "n_runs": overall["n_runs"],
            "failures": overall["failures"],
        },
        "tasks": {
            t: {
                "quality": r["quality"],
                "quality_ci95": r["quality_ci95"],
                "completion_rate": r["completion_rate"],
            }
            for t, r in sorted(by_task.items())
        },
    }


def baseline_of(report: dict[str, Any]) -> dict[str, Any]:
    """The part of a report worth committing: scores and the settings they depend on."""
    return {
        "report_version": report["report_version"],
        "methodology_version": report["methodology_version"],
        "agent": report["agent"],
        "settings": report["settings"],
        "overall": {"quality": report["overall"]["quality"]},
        "tasks": {t: {"quality": v["quality"]} for t, v in report["tasks"].items()},
    }


def compare(
    report: dict[str, Any],
    baseline: dict[str, Any] | None,
    *,
    max_drop: float,
    min_score: float | None,
) -> dict[str, Any]:
    """Decide pass or fail. Raises CiError if the two were made with different settings."""
    score = report["overall"]["quality"]
    reasons: list[str] = []
    verdict: dict[str, Any] = {
        "score": score,
        "baseline": None,
        "drop": None,
        "max_drop": max_drop,
        "min_score": min_score,
        "task_drops": {},
        "within_noise": None,
        "reasons": reasons,
    }
    if min_score is not None and score < min_score:
        reasons.append(f"quality {score:.3f} is below the minimum {min_score:.3f}")
    if baseline is not None:
        if (
            baseline.get("settings") != report["settings"]
            or baseline.get("methodology_version") != report["methodology_version"]
        ):
            raise CiError(
                "the baseline was made with different settings (tasks, cases, repetitions, seed, "
                "case set or methodology version); re-create it with --update-baseline"
            )
        base = baseline["overall"]["quality"]
        drop = round(base - score, 6)
        verdict["baseline"], verdict["drop"] = base, drop
        verdict["task_drops"] = {
            t: round(baseline["tasks"][t]["quality"] - v["quality"], 6)
            for t, v in report["tasks"].items()
            if t in baseline["tasks"]
        }
        ci = report["overall"]["quality_ci95"]
        verdict["within_noise"] = bool(ci) and ci[0] <= base <= ci[1]
        if drop > max_drop:
            reasons.append(f"quality fell by {drop:.3f}, more than the allowed {max_drop:.3f}")
    verdict["passed"] = not reasons
    return verdict


def render_markdown(report: dict[str, Any], verdict: dict[str, Any]) -> str:
    o = report["overall"]
    ci = o["quality_ci95"]
    lines = [
        f"### AgentScope: {'passed' if verdict['passed'] else 'FAILED'}",
        "",
        f"Agent `{report['agent']}`, {o['n_runs']} runs. "
        f"Quality **{o['quality']:.1%}**"
        + (f" (95% interval {ci[0]:.1%} to {ci[1]:.1%})" if ci else "")
        + f", completion {o['completion_rate']:.1%}.",
    ]
    if verdict["baseline"] is not None:
        d = verdict["drop"]
        lines.append(
            f"Baseline {verdict['baseline']:.1%}; change {-d + 0.0:+.1%} "
            f"(fails if it falls by more than {verdict['max_drop']:.1%})."
        )
        if verdict["within_noise"] and d > 0:
            lines.append(
                "The baseline is inside the 95% interval, so this change may be noise "
                "(more cases or repetitions would tell)."
            )
    for r in verdict["reasons"]:
        lines.append(f"- **{r}**")
    lines += ["", "| Task | Quality | Change vs baseline |", "|---|---|---|"]
    for t, v in report["tasks"].items():
        d = verdict["task_drops"].get(t)
        lines.append(f"| {t} | {v['quality']:.1%} | {'n/a' if d is None else f'{-d + 0.0:+.1%}'} |")
    if o["failures"]:
        fails = ", ".join(f"{k.replace('_', ' ')} {n}" for k, n in o["failures"].items())
        lines += ["", f"Failures: {fails}."]
    return "\n".join(lines) + "\n"


def write_github_outputs(report: dict[str, Any], verdict: dict[str, Any], markdown: str) -> None:
    """Expose results to the workflow. Only numbers and booleans go to outputs."""
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"score={verdict['score']}\n")
            fh.write(f"baseline={'' if verdict['baseline'] is None else verdict['baseline']}\n")
            fh.write(f"drop={'' if verdict['drop'] is None else verdict['drop']}\n")
            fh.write(f"passed={'true' if verdict['passed'] else 'false'}\n")
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(markdown)


def run_ci(
    s: CiSettings,
    *,
    progress: Callable[[str], None] = print,
    json_out: Path | None = None,
    badge_out: Path | None = None,
) -> CiResult:
    _validate(s)
    # Read the baseline before the (possibly long) agent run, so a missing or broken file fails
    # fast instead of after the user's CI minutes have been spent.
    baseline: dict[str, Any] | None = None
    if s.baseline is not None and s.baseline.exists() and not s.update_baseline:
        try:
            baseline = json.loads(s.baseline.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CiError(f"cannot read baseline {s.baseline}: {exc}") from exc
        if (
            not isinstance(baseline, dict)
            or "overall" not in baseline
            or "settings" not in baseline
        ):
            raise CiError(f"{s.baseline} is not an AgentScope baseline file")
    elif s.require_baseline and not s.update_baseline:
        raise CiError(f"baseline {s.baseline} does not exist; create it with --update-baseline")

    try:
        report = asyncio.run(_execute(s, progress))
    finally:
        from agentscope.adapters import shutdown_workers

        asyncio.run(shutdown_workers())
        clear_adhoc()

    verdict = compare(report, baseline, max_drop=s.max_drop, min_score=s.min_score)
    if s.update_baseline and s.baseline is not None:
        s.baseline.parent.mkdir(parents=True, exist_ok=True)
        s.baseline.write_text(
            json.dumps(baseline_of(report), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    elif baseline is None and s.baseline is None:
        verdict["note"] = "no baseline given: only the minimum score (if any) was checked"
    elif baseline is None:
        verdict["note"] = "no baseline yet: run once with --update-baseline and commit the file"

    markdown = render_markdown(report, verdict)
    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(
            json.dumps({"report": report, "verdict": verdict}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    if badge_out is not None:
        badge_out.parent.mkdir(parents=True, exist_ok=True)
        badge_out.write_text(
            badge_for("quality", report["overall"]["quality"]), encoding="utf-8", newline="\n"
        )
    write_github_outputs(report, verdict, markdown)
    return CiResult(0 if verdict["passed"] else 1, report, verdict, markdown)
