"""Command line interface: ``agentscope run`` and ``agentscope show``."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from agentscope.agents.registry import IMPLEMENTED, versioned_config
from agentscope.core.enums import RunStatus, SpanKind, Split, Strategy
from agentscope.core.limits import RunLimits
from agentscope.core.models import RunRecord
from agentscope.evaluators import evaluate_stored_run, run_canaries
from agentscope.runner import RunJob, Runner
from agentscope.store import init_db, load_run, make_engine, make_session_factory, orm
from agentscope.store.catalog import (
    content_hash,
    ensure_adhoc_case,
    ensure_agent_version,
    ensure_model,
)
from agentscope.store.db import session_scope
from agentscope.tasks import load_task_specs, register_task
from agentscope.tools import KNOWN_TOOLS, CassetteMode

DEFAULT_SYSTEM_PROMPT = "You are a helpful assistant. Answer concisely."


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentscope", description="Test and benchmark AI agents side by side."
    )
    parser.add_argument("--db", help="database URL (default: $AGENTSCOPE_DB_URL or ./data)")
    sub = parser.add_subparsers(dest="command", required=True)

    # external agents need an adapter, so they only run through bench-run
    strategies = [s.value for s in IMPLEMENTED if s is not Strategy.EXTERNAL]

    def common(p: argparse.ArgumentParser, *, prompt: bool = True) -> None:
        p.add_argument("--model", required=True, help="e.g. ollama/qwen2.5:3b")
        if prompt:
            p.add_argument("--prompt", required=True)
            p.add_argument("--system", default=DEFAULT_SYSTEM_PROMPT, help="system prompt")
        p.add_argument(
            "--tools",
            default="",
            help=f"comma-separated tools for react/graph. Available: {', '.join(KNOWN_TOOLS)}",
        )
        if prompt:
            p.add_argument(
                "--doc",
                action="append",
                default=[],
                metavar="FILE",
                help="text file added to the lookup_kb knowledge base (repeatable)",
            )
        p.add_argument("--timeout", type=float, default=120.0, help="seconds (default 120)")
        p.add_argument("--max-steps", type=int, default=12)
        p.add_argument(
            "--max-cost",
            type=float,
            default=0.0,
            help="max USD to spend (default 0 = free models only)",
        )
        p.add_argument("--cassette-dir", type=Path, help="record/replay network tool results")
        p.add_argument(
            "--cassette-mode",
            choices=[m.value for m in CassetteMode],
            default=CassetteMode.LIVE.value,
        )

    run = sub.add_parser("run", help="run one prompt through an agent and store the trace")
    common(run)
    run.add_argument("--strategy", choices=strategies, default="direct")
    run.add_argument(
        "--agent-version",
        default="auto",
        help="version label; 'auto' (default) derives it from the system prompt and tools",
    )

    cmp_ = sub.add_parser("compare", help="run one prompt through several strategies, side by side")
    common(cmp_)
    cmp_.add_argument(
        "--strategies",
        default=",".join(strategies),
        help=f"comma-separated (default: all of {', '.join(strategies)})",
    )

    tload = sub.add_parser(
        "tasks-load", help="generate datasets and register tasks in the database"
    )
    tload.add_argument("--tasks-dir", type=Path, default=Path("tasks"))
    sub.add_parser("tasks-list", help="list registered tasks and case counts")

    sc = sub.add_parser("selfcheck", help="verify the scorers with oracle/garbage canaries")
    sc.add_argument("--tasks-dir", type=Path, default=Path("tasks"))

    ev = sub.add_parser("eval", help="(re)score a stored run against its task")
    ev.add_argument("run_id")

    rt = sub.add_parser("run-task", help="run cases of a registered task and score them")
    common(rt, prompt=False)
    rt.add_argument("--task", required=True, help="task id, e.g. extract-invoice")
    rt.add_argument("--strategy", choices=strategies, default="direct")
    rt.add_argument("--inline-docs", action="store_true", help="paste documents into the prompt")
    rt.add_argument("--split", choices=[s.value for s in Split], default="dev")
    rt.add_argument("--limit", type=int, default=5, help="number of cases (default 5)")

    br = sub.add_parser("bench-run", help="run (or resume) a benchmark from a YAML config")
    br.add_argument("config", type=Path)
    br.add_argument("--tasks-dir", type=Path, default=Path("tasks"))
    br.add_argument("--dry-run", action="store_true", help="print the plan and exit")
    br.add_argument("--max-minutes", type=float, help="stop cleanly after this long; resume later")
    br.add_argument("--retry-errors", action="store_true", help="re-run runs that ended in error")

    fx = sub.add_parser(
        "failures-export",
        help="write the public failure dataset (JSONL) and the Failure Explorer data",
    )
    fx.add_argument(
        "--source",
        action="append",
        required=True,
        metavar="DB_URL#BENCHMARK",
        help="a finished benchmark to include, e.g. sqlite:///data/benchmark.db#break-lab-v1 "
        "(repeat for several)",
    )
    fx.add_argument("--dataset-dir", type=Path, default=Path("dataset"))
    fx.add_argument("--out", type=Path, default=Path("web/public/data"))

    ci = sub.add_parser(
        "ci-run",
        help="run YOUR agent on fixed cases and fail if its quality dropped (for CI)",
    )
    ci.add_argument("--agent-cmd", required=True, help="command that starts your agent worker")
    ci.add_argument("--label", default="my-agent")
    ci.add_argument("--cwd", type=Path, default=Path("."), help="directory to run the agent in")
    ci.add_argument("--tasks", required=True, help="comma-separated task ids")
    ci.add_argument("--tasks-dir", type=Path, default=Path("tasks"))
    ci.add_argument("--cases", type=int, default=5, help="cases per task (1-50)")
    ci.add_argument("--repetitions", type=int, default=1)
    ci.add_argument("--model", default="external/agent", help="name passed to your agent")
    ci.add_argument("--seed", type=int, default=21)
    ci.add_argument("--timeout", type=float, default=60.0, help="seconds per case")
    ci.add_argument("--baseline", type=Path, help="baseline JSON to compare with")
    ci.add_argument("--max-drop", type=float, default=0.05, help="allowed fall in quality (0-1)")
    ci.add_argument("--min-score", type=float, help="fail below this quality (0-1)")
    ci.add_argument("--update-baseline", action="store_true", help="write the baseline and pass")
    ci.add_argument("--require-baseline", action="store_true", help="fail if there is no baseline")
    ci.add_argument(
        "--pass-env",
        action="append",
        default=[],
        metavar="NAME",
        help="forward this environment variable to your agent (repeatable; none by default)",
    )
    ci.add_argument("--json-out", type=Path)
    ci.add_argument("--badge-out", type=Path, help="write an SVG badge of the quality score")

    bx = sub.add_parser("bench-export", help="write a benchmark's static JSON for the website")
    bx.add_argument("--benchmark", required=True, help="benchmark name or id")
    bx.add_argument("--out", type=Path, default=Path("web/public/data"))
    bx.add_argument(
        "--portfolio",
        dest="portfolio_mode",
        action="store_true",
        help="export a portfolio (adapter agents) benchmark instead",
    )
    bx.add_argument(
        "--break",
        dest="break_mode",
        action="store_true",
        help="export a Break (perturbation) benchmark's robustness data instead",
    )
    bx.add_argument(
        "--prompt-lab",
        dest="promptlab_mode",
        action="store_true",
        help="export a prompt-variant benchmark for the Prompt Lab page instead",
    )

    cl = sub.add_parser(
        "changelog",
        help="record what changed between two exports (rank moves, regressions) for the site",
    )
    cl.add_argument("--new-dir", type=Path, default=Path("web/public/data"))
    old = cl.add_mutually_exclusive_group()
    old.add_argument("--old-dir", type=Path, help="directory holding the earlier export")
    old.add_argument(
        "--old-rev",
        metavar="GIT_REV",
        help="read the earlier export from this git revision (for example HEAD~1)",
    )
    cl.add_argument(
        "--history",
        type=Path,
        default=Path("web/public/data/changelog.json"),
        help="history file to update (newest entry first)",
    )
    cl.add_argument("--dry-run", action="store_true", help="print the entry without writing")

    sub.add_parser("bench-status", help="list benchmarks and how many runs each has")

    show = sub.add_parser("show", help="print a stored run and its trace")
    show.add_argument("run_id")
    return parser


def _format_run(run: RunRecord) -> str:
    lines = [
        f"run {run.id}",
        f"  model    {run.model_id}",
        f"  status   {run.status.value}",
        f"  latency  {run.latency_ms} ms",
        f"  tokens   {run.input_tokens} in / {run.output_tokens} out",
        f"  cost     ${run.cost_usd:.6f}",
        "  trace:",
    ]
    for s in run.spans:
        indent = "    " + ("  " if s.parent_id else "")
        extra = f" [{s.status.value}: {s.error}]" if s.error else ""
        lines.append(f"{indent}{s.seq:>2} {s.kind.value:<9} {s.name} ({s.duration_ms} ms){extra}")
    for f in run.failures:
        lines.append(f"  failure  {f.category.value}: {f.detail}")
    if run.final_output is not None:
        lines += ["  output:", *("    " + ln for ln in run.final_output.splitlines())]
    return "\n".join(lines)


MAX_DOC_BYTES = 50_000


def _read_documents(paths: Sequence[str]) -> list[dict[str, str]]:
    docs = []
    for raw in paths:
        path = Path(raw)
        if path.stat().st_size > MAX_DOC_BYTES:
            raise ValueError(f"{raw}: documents are limited to {MAX_DOC_BYTES // 1000} KB")
        docs.append({"id": path.stem, "text": path.read_text(encoding="utf-8")})
    return docs


def _make_job(
    factory: Any, args: argparse.Namespace, strategy: str, version_label: str = "auto"
) -> RunJob:
    tools = [t.strip() for t in args.tools.split(",") if t.strip()]
    unknown = sorted(set(tools) - set(KNOWN_TOOLS))
    if unknown:
        raise ValueError(f"unknown tool(s): {', '.join(unknown)}. Known: {', '.join(KNOWN_TOOLS)}")
    config: dict[str, Any] = versioned_config(strategy, {"tools": tools} if tools else {})
    if version_label == "auto":
        version_label = "p-" + content_hash({"prompt": args.system, "config": config})[:8]

    case_input: dict[str, Any] = {"prompt": args.prompt}
    if args.doc:
        case_input["documents"] = _read_documents(args.doc)

    with session_scope(factory) as session:
        model = ensure_model(session, args.model)
        version = ensure_agent_version(
            session,
            agent_id=strategy,
            version=version_label,
            strategy=strategy,
            system_prompt=args.system,
            config=config,
        )
        case = ensure_adhoc_case(session, case_input)
        return RunJob(
            case_id=case.id,
            agent_version_id=version.id,
            model_id=model.id,
            is_public=False,  # playground runs never reach the leaderboard
        )


def _make_runner(factory: Any, args: argparse.Namespace) -> Runner:
    limits = RunLimits(timeout_s=args.timeout, max_steps=args.max_steps, max_cost_usd=args.max_cost)
    return Runner(
        factory,
        limits=limits,
        cassette_dir=args.cassette_dir,
        cassette_mode=CassetteMode(args.cassette_mode),
    )


def _cmd_run(args: argparse.Namespace) -> int:
    engine = make_engine(args.db)
    try:
        init_db(engine)
        factory = make_session_factory(engine)
        try:
            job = _make_job(factory, args, args.strategy, args.agent_version)
        except (ValueError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        record = asyncio.run(_make_runner(factory, args).run_one(job))
        assert record is not None  # ad-hoc runs have no benchmark, so never skipped
        print(_format_run(record))
        return 0 if record.status.value == "success" else 1
    finally:
        engine.dispose()


def _cmd_compare(args: argparse.Namespace) -> int:
    names = [n.strip() for n in args.strategies.split(",") if n.strip()]
    valid = {s.value for s in IMPLEMENTED if s is not Strategy.EXTERNAL}
    if not names or any(n not in valid for n in names):
        print(f"error: strategies must be from: {', '.join(sorted(valid))}", file=sys.stderr)
        return 2

    engine = make_engine(args.db)
    try:
        init_db(engine)
        factory = make_session_factory(engine)
        runner = _make_runner(factory, args)
        rows = []
        for name in names:  # sequential on purpose: fair timings on a small machine
            try:
                job = _make_job(factory, args, name)
            except (ValueError, OSError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            rec = asyncio.run(runner.run_one(job))
            assert rec is not None
            tool_calls = sum(1 for sp in rec.spans if sp.kind is SpanKind.TOOL_CALL)
            answer = (rec.final_output or "").strip().replace("\n", " ")
            reason = rec.failures[0].category.value if rec.failures else ""
            rows.append(
                (
                    name,
                    rec.status.value + (f" ({reason})" if reason else ""),
                    f"{rec.latency_ms} ms",
                    f"{rec.input_tokens + rec.output_tokens}",
                    str(tool_calls),
                    answer[:48] + ("..." if len(answer) > 48 else ""),
                )
            )
        header = ("strategy", "status", "latency", "tokens", "tools", "answer")
        table = [header, *rows]
        widths = [max(len(r[i]) for r in table) for i in range(len(header))]
        for n, row in enumerate(table):
            print("  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)))
            if n == 0:
                print("  ".join("-" * w for w in widths))
        return 0
    finally:
        engine.dispose()


def _cmd_tasks_load(args: argparse.Namespace) -> int:
    try:
        specs = load_task_specs(args.tasks_dir)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not specs:
        print(f"error: no *.yaml task files in {args.tasks_dir}", file=sys.stderr)
        return 2
    engine = make_engine(args.db)
    try:
        init_db(engine)
        with session_scope(make_session_factory(engine)) as session:
            for spec in specs:
                r = register_task(session, spec)
                print(f"{r.task_id:24} +{r.created} new, {r.existing} already present")
        return 0
    finally:
        engine.dispose()


def _cmd_tasks_list(args: argparse.Namespace) -> int:
    engine = make_engine(args.db)
    try:
        init_db(engine)
        with make_session_factory(engine)() as session:
            tasks = session.scalars(select(orm.Task).where(orm.Task.id != "adhoc-playground"))
            for t in tasks:
                counts = dict.fromkeys(("dev", "test"), 0)
                for case in session.scalars(
                    select(orm.TaskCase).where(orm.TaskCase.task_id == t.id)
                ):
                    counts[case.split] += 1
                n_dev, n_test = counts["dev"], counts["test"]
                print(f"{t.id:24} {t.type:10} dev={n_dev:<3} test={n_test:<3} {t.title}")
        return 0
    finally:
        engine.dispose()


def _cmd_selfcheck(args: argparse.Namespace) -> int:
    try:
        specs = load_task_specs(args.tasks_dir)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not specs:  # never pass vacuously: a wrong path must not look like success
        print(f"error: no *.yaml task files in {args.tasks_dir}", file=sys.stderr)
        return 2
    bad = 0
    for spec in specs:
        for r in run_canaries(spec):
            flag = "ok  " if r.ok else "FAIL"
            bad += not r.ok
            print(f"{flag} {r.task_id:24} {r.kind:8} mean={r.mean_primary:.3f}  ({r.expectation})")
    print("\nall canaries behave" if not bad else f"\n{bad} canary check(s) failed")
    return 1 if bad else 0


def _format_evals(run_id: str, rows: list[Any]) -> str:
    lines = [f"run {run_id}"]
    for r in rows:
        mark = "" if r.passed is None else ("  PASS" if r.passed else "  FAIL")
        note = f"  ({r.explanation})" if r.explanation and r.metric != "primary" else ""
        lines.append(f"  {r.metric:26} {r.score:.3f}{mark}{note}")
    return "\n".join(lines)


def _cmd_eval(args: argparse.Namespace) -> int:
    engine = make_engine(args.db)
    try:
        init_db(engine)
        with session_scope(make_session_factory(engine)) as session:
            try:
                rows = evaluate_stored_run(session, args.run_id)
            except LookupError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        if rows is None:
            print("this run is not part of a benchmark task, so there is nothing to score")
            return 2
        print(_format_evals(args.run_id, rows))
        return 0
    finally:
        engine.dispose()


def _cmd_run_task(args: argparse.Namespace) -> int:
    engine = make_engine(args.db)
    try:
        init_db(engine)
        factory = make_session_factory(engine)
        with session_scope(factory) as session:
            task = session.get(orm.Task, args.task)
            if task is None or not (task.metrics or {}).get("primary"):
                print(
                    f"error: unknown task {args.task!r}; run `agentscope tasks-load` first",
                    file=sys.stderr,
                )
                return 2
            cases = list(
                session.scalars(
                    select(orm.TaskCase)
                    .where(orm.TaskCase.task_id == task.id, orm.TaskCase.split == args.split)
                    .order_by(orm.TaskCase.id)
                    .limit(args.limit)
                )
            )
            cfg = dict(task.metrics)
            tools = [t.strip() for t in args.tools.split(",") if t.strip()]
            if not tools and args.strategy != "direct":
                tools = list(cfg.get("recommended_tools", []))
            unknown = sorted(set(tools) - set(KNOWN_TOOLS))
            if unknown:
                print(f"error: unknown tool(s): {', '.join(unknown)}", file=sys.stderr)
                return 2
            user_cfg: dict[str, Any] = {}
            if tools and args.strategy != "direct":
                user_cfg["tools"] = tools
            if args.inline_docs:
                user_cfg["inline_documents"] = True
            config = versioned_config(args.strategy, user_cfg)
            label = args.strategy + ("+inline" if args.inline_docs else "")
            version_label = (
                "p-" + content_hash({"prompt": cfg["system_prompt"], "config": config})[:8]
            )
            model = ensure_model(session, args.model)
            version = ensure_agent_version(
                session,
                agent_id=label,
                version=version_label,
                strategy=args.strategy,
                system_prompt=cfg["system_prompt"],
                config=config,
            )
            jobs = [
                RunJob(
                    case_id=c.id, agent_version_id=version.id, model_id=model.id, is_public=False
                )
                for c in cases
            ]
        if not jobs:
            print(f"error: task {args.task!r} has no {args.split} cases", file=sys.stderr)
            return 2

        runner = _make_runner(factory, args)
        print(f"{args.task}  {args.model}  {label}  tools={tools or '-'}  split={args.split}\n")
        records = []
        for job in jobs:
            rec = asyncio.run(runner.run_one(job))
            assert rec is not None
            records.append(rec)
            primary = next((e.score for e in rec.evaluations if e.metric == "primary"), 0.0)
            why = rec.failures[0].category.value if rec.failures else ""
            print(f"  case {job.case_id:<5} {rec.status.value:<9} score={primary:.2f}  {why}")

        n = len(records)
        scores = [
            next((e.score for e in r.evaluations if e.metric == "primary"), 0.0) for r in records
        ]
        passed = sum(
            1 for r in records if any(e.metric == "primary" and e.passed for e in r.evaluations)
        )
        done = sum(r.status is RunStatus.SUCCESS for r in records)
        latency = sum(r.latency_ms or 0 for r in records) / n
        tokens = sum(r.input_tokens + r.output_tokens for r in records)
        print(
            f"\n{n} cases | mean score {sum(scores) / n:.3f} | passed {passed}/{n} | "
            f"completed {done}/{n} | mean latency {latency:.0f} ms | {tokens} tokens | $0.00"
        )
        return 0
    finally:
        engine.dispose()


def _find_benchmark(session: Session, ref: str) -> orm.Benchmark | None:
    row = session.scalar(select(orm.Benchmark).where(orm.Benchmark.name == ref))
    if row is None and ref.isdigit():
        row = session.get(orm.Benchmark, int(ref))
    return row


def _cmd_bench_run(args: argparse.Namespace) -> int:
    from agentscope.benchmark import load_benchmark_config, plan_jobs, run_benchmark

    try:
        cfg = load_benchmark_config(args.config)
    except (ValueError, OSError) as exc:
        print(f"error: invalid benchmark config: {exc}", file=sys.stderr)
        return 2
    engine = make_engine(args.db)
    try:
        init_db(engine)
        factory = make_session_factory(engine)
        if args.tasks_dir.is_dir():
            with session_scope(factory) as session:
                for spec in load_task_specs(args.tasks_dir):
                    register_task(session, spec)
        if args.dry_run:
            from agentscope.benchmark.plan import get_or_create_benchmark

            with session_scope(factory) as session:
                try:
                    bench = get_or_create_benchmark(session, cfg)
                    jobs = plan_jobs(session, cfg, bench.id)
                except ValueError as exc:
                    print(f"error: {exc}", file=sys.stderr)
                    return 2
                done = session.scalar(
                    select(func.count())
                    .select_from(orm.Run)
                    .where(orm.Run.benchmark_id == bench.id)
                )
            print(f"{cfg.name}: {len(jobs)} runs planned, {done} already stored")
            return 0
        try:
            outcome = asyncio.run(
                run_benchmark(
                    factory, cfg, max_minutes=args.max_minutes, retry_errors=args.retry_errors
                )
            )
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(
            f"\nexecuted {outcome.executed}, already done {outcome.already_done}, "
            f"remaining {outcome.remaining} of {outcome.planned} in {outcome.seconds / 60:.1f} min"
        )
        if outcome.stopped_because:
            print(f"stopped: {outcome.stopped_because} (re-run the same command to resume)")
            return 0 if outcome.remaining else 1
        return 0
    finally:
        engine.dispose()


def _cmd_bench_export(args: argparse.Namespace) -> int:
    from agentscope.benchmark import (
        BREAK_FILES,
        PORTFOLIO_DIRS,
        PORTFOLIO_FILES,
        PROMPTLAB_FILES,
        build_break_export,
        build_export,
        build_portfolio_export,
        build_promptlab_export,
        write_export,
    )

    engine = make_engine(args.db)
    try:
        init_db(engine)
        with make_session_factory(engine)() as session:
            bench = _find_benchmark(session, args.benchmark)
            if bench is None:
                print(f"error: no benchmark {args.benchmark!r}", file=sys.stderr)
                return 2
            try:
                if args.break_mode:
                    files = build_break_export(session, bench.id)
                elif args.portfolio_mode:
                    files = build_portfolio_export(session, bench.id)
                elif args.promptlab_mode:
                    files = build_promptlab_export(session, bench.id)
                else:
                    files = build_export(session, bench.id)
            except ValueError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        if args.break_mode:
            n = write_export(files, args.out, owned_files=BREAK_FILES, owned_dirs=())
        elif args.portfolio_mode:
            n = write_export(
                files, args.out, owned_files=PORTFOLIO_FILES, owned_dirs=PORTFOLIO_DIRS
            )
        elif args.promptlab_mode:
            n = write_export(files, args.out, owned_files=PROMPTLAB_FILES, owned_dirs=())
        else:
            n = write_export(files, args.out)
        print(f"wrote {n} files to {args.out}")
        return 0
    finally:
        engine.dispose()


def _read_export_pair(directory: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    return (
        json.loads((directory / "leaderboard.json").read_text(encoding="utf-8")),
        json.loads((directory / "manifest.json").read_text(encoding="utf-8")),
    )


def _read_export_pair_from_git(rev: str, data_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:

    def show(name: str) -> dict[str, Any]:
        path = f"{data_dir.as_posix().rstrip('/')}/{name}"
        out = subprocess.run(  # noqa: S603  (fixed argv, no shell)
            ["git", "show", f"{rev}:{path}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        return json.loads(out.stdout)  # type: ignore[no-any-return]

    return show("leaderboard.json"), show("manifest.json")


def _cmd_changelog(args: argparse.Namespace) -> int:
    from agentscope.changelog import baseline_entry, diff_entry, merge_history

    try:
        new_lb, new_m = _read_export_pair(args.new_dir)
        if args.old_dir is not None:
            old = _read_export_pair(args.old_dir)
        elif args.old_rev is not None:
            old = _read_export_pair_from_git(args.old_rev, args.new_dir)
        else:
            old = None
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: could not read the exports: {exc}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as exc:
        print(f"error: git could not read that revision: {exc.stderr.strip()}", file=sys.stderr)
        return 2

    entry = baseline_entry(new_lb, new_m) if old is None else diff_entry(*old, new_lb, new_m)
    if old is not None and entry["from"] == entry["to"]:
        print(
            "error: the two exports are the same benchmark run; nothing to compare", file=sys.stderr
        )
        return 2

    history = None
    if args.history.exists():
        try:
            history = json.loads(args.history.read_text(encoding="utf-8"))
        except ValueError:
            print(
                f"error: {args.history} is not valid JSON; refusing to overwrite", file=sys.stderr
            )
            return 2
    merged = merge_history(history, entry)
    s = entry["summary"]
    print(
        f"{entry['kind']} {entry['id']}: {s['regressions']} regressions, {s['improvements']} "
        f"improvements, {s['within_noise']} within noise, {s['rank_changes']} rank changes, "
        f"{s['agents_added']} added, {s['agents_removed']} removed"
    )
    for c in entry["caveats"]:
        print(f"  note: {c}")
    if args.dry_run:
        return 0
    args.history.parent.mkdir(parents=True, exist_ok=True)
    args.history.write_text(
        json.dumps(merged, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"wrote {args.history}")
    return 0


def _cmd_failures_export(args: argparse.Namespace) -> int:
    from agentscope.benchmark import (
        EXPLORER_FILES,
        assemble,
        build_explorer_files,
        build_failure_records,
        check_no_leaks,
        write_dataset,
        write_export,
    )

    records: list[dict[str, Any]] = []
    for source in args.source:
        url, _, name = source.rpartition("#")
        if not url or not name:
            print(
                f"error: --source must look like DB_URL#BENCHMARK, got {source!r}", file=sys.stderr
            )
            return 2
        engine = make_engine(url)
        try:
            init_db(engine)
            with make_session_factory(engine)() as session:
                bench = _find_benchmark(session, name)
                if bench is None:
                    print(f"error: no benchmark {name!r} in {url}", file=sys.stderr)
                    return 2
                if bench.finished_at is None:
                    print(f"error: benchmark {name!r} has not finished", file=sys.stderr)
                    return 2
                got = build_failure_records(session, bench.id)
                print(f"{name}: {len(got)} failures")
                records.extend(got)
        finally:
            engine.dispose()
    merged = assemble(records)
    leaks = check_no_leaks(merged)
    if leaks:
        print(
            f"error: {len(leaks)} records look like they contain a path or e-mail; "
            f"first: {leaks[0]}",
            file=sys.stderr,
        )
        return 2
    path = write_dataset(merged, args.dataset_dir)
    n = write_export(
        build_explorer_files(merged), args.out, owned_files=EXPLORER_FILES, owned_dirs=()
    )
    print(f"wrote {len(merged)} records to {path} and {n} file(s) to {args.out}")
    return 0


def _cmd_ci_run(args: argparse.Namespace) -> int:
    from agentscope.ci import CiError, CiSettings, run_ci

    settings = CiSettings(
        command=args.agent_cmd,
        label=args.label,
        cwd=args.cwd,
        tasks=[t.strip() for t in args.tasks.split(",") if t.strip()],
        tasks_dir=args.tasks_dir,
        cases=args.cases,
        repetitions=args.repetitions,
        model=args.model,
        seed=args.seed,
        timeout_s=args.timeout,
        baseline=args.baseline,
        max_drop=args.max_drop,
        min_score=args.min_score,
        update_baseline=args.update_baseline,
        require_baseline=args.require_baseline,
        pass_env=args.pass_env,
    )
    try:
        result = run_ci(settings, json_out=args.json_out, badge_out=args.badge_out)
    except CiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print()
    print(result.markdown)
    if note := result.verdict.get("note"):
        print(note)
    return result.exit_code


def _cmd_bench_status(args: argparse.Namespace) -> int:
    engine = make_engine(args.db)
    try:
        init_db(engine)
        with make_session_factory(engine)() as session:
            rows = session.scalars(select(orm.Benchmark).order_by(orm.Benchmark.id)).all()
            if not rows:
                print("no benchmarks yet")
            for b in rows:
                counts = dict(
                    session.execute(
                        select(orm.Run.status, func.count())
                        .where(orm.Run.benchmark_id == b.id)
                        .group_by(orm.Run.status)
                    ).all()
                )
                state = "complete" if b.finished_at else "in progress"
                print(f"{b.id:>3} {b.name:28} {state:12} {dict(sorted(counts.items()))}")
        return 0
    finally:
        engine.dispose()


def _cmd_show(args: argparse.Namespace) -> int:
    engine = make_engine(args.db)
    init_db(engine)
    with make_session_factory(engine)() as session:
        run = load_run(session, args.run_id)
    engine.dispose()
    if run is None:
        print(f"no run with id {args.run_id!r}", file=sys.stderr)
        return 2
    print(_format_run(run))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    handlers = {
        "run": _cmd_run,
        "compare": _cmd_compare,
        "show": _cmd_show,
        "tasks-load": _cmd_tasks_load,
        "tasks-list": _cmd_tasks_list,
        "selfcheck": _cmd_selfcheck,
        "eval": _cmd_eval,
        "run-task": _cmd_run_task,
        "bench-run": _cmd_bench_run,
        "bench-export": _cmd_bench_export,
        "failures-export": _cmd_failures_export,
        "changelog": _cmd_changelog,
        "ci-run": _cmd_ci_run,
        "bench-status": _cmd_bench_status,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
