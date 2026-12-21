"""Command line interface: ``agentscope run`` and ``agentscope show``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from agentscope.agents.registry import IMPLEMENTED
from agentscope.core.enums import SpanKind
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
from agentscope.tools import KNOWN_TOOLS, CassetteMode

DEFAULT_SYSTEM_PROMPT = "You are a helpful assistant. Answer concisely."


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentscope", description="Test and benchmark AI agents side by side."
    )
    parser.add_argument("--db", help="database URL (default: $AGENTSCOPE_DB_URL or ./data)")
    sub = parser.add_subparsers(dest="command", required=True)

    strategies = [s.value for s in IMPLEMENTED]

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--model", required=True, help="e.g. ollama/qwen2.5:3b")
        p.add_argument("--prompt", required=True)
        p.add_argument("--system", default=DEFAULT_SYSTEM_PROMPT, help="system prompt")
        p.add_argument(
            "--tools",
            default="",
            help=f"comma-separated tools for react/graph. Available: {', '.join(KNOWN_TOOLS)}",
        )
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
    config: dict[str, Any] = {"tools": tools} if tools else {}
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
    valid = {s.value for s in IMPLEMENTED}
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
    handlers = {"run": _cmd_run, "compare": _cmd_compare, "show": _cmd_show}
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
