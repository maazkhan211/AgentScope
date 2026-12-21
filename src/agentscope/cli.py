"""Command line interface: ``agentscope run`` and ``agentscope show``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from agentscope.core.limits import RunLimits
from agentscope.core.models import RunRecord
from agentscope.runner import RunJob, Runner
from agentscope.store import init_db, load_run, make_engine, make_session_factory
from agentscope.store.catalog import (
    content_hash,
    ensure_adhoc_case,
    ensure_agent_version,
    ensure_model,
)
from agentscope.store.db import session_scope

DEFAULT_SYSTEM_PROMPT = "You are a helpful assistant. Answer concisely."


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentscope", description="Test and benchmark AI agents side by side."
    )
    parser.add_argument("--db", help="database URL (default: $AGENTSCOPE_DB_URL or ./data)")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run one prompt through an agent and store the trace")
    run.add_argument("--model", required=True, help="e.g. ollama/qwen2.5:3b")
    run.add_argument("--prompt", required=True)
    run.add_argument("--system", default=DEFAULT_SYSTEM_PROMPT, help="system prompt")
    run.add_argument("--agent", default="direct", help="agent id (default: direct)")
    run.add_argument(
        "--agent-version",
        default="auto",
        help="version label; 'auto' (default) derives it from the system prompt",
    )
    run.add_argument("--timeout", type=float, default=120.0, help="seconds (default 120)")
    run.add_argument(
        "--max-cost",
        type=float,
        default=0.0,
        help="max USD to spend (default 0 = free models only)",
    )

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


def _cmd_run(args: argparse.Namespace) -> int:
    engine = make_engine(args.db)
    init_db(engine)
    factory = make_session_factory(engine)

    version_label = args.agent_version
    if version_label == "auto":
        version_label = "p-" + content_hash({"prompt": args.system, "config": {}})[:8]

    try:
        with session_scope(factory) as session:
            model = ensure_model(session, args.model)
            version = ensure_agent_version(
                session,
                agent_id=args.agent,
                version=version_label,
                strategy="direct",
                system_prompt=args.system,
            )
            case = ensure_adhoc_case(session, {"prompt": args.prompt})
            job = RunJob(
                case_id=case.id,
                agent_version_id=version.id,
                model_id=model.id,
                is_public=False,  # playground runs never reach the leaderboard
            )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        engine.dispose()
        return 2

    limits = RunLimits(timeout_s=args.timeout, max_cost_usd=args.max_cost)
    runner = Runner(factory, limits=limits)
    record = asyncio.run(runner.run_one(job))
    assert record is not None  # ad-hoc runs have no benchmark, so never skipped
    print(_format_run(record))
    engine.dispose()
    return 0 if record.status.value == "success" else 1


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
    handlers = {"run": _cmd_run, "show": _cmd_show}
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
