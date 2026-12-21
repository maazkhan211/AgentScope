from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from agentscope.cli import main
from agentscope.core import SpanKind, SpanStatus
from agentscope.core.limits import RunLimits
from agentscope.store import orm
from agentscope.store.catalog import (
    ensure_adhoc_case,
    ensure_agent_version,
    ensure_model,
)
from agentscope.tracing import TraceBuilder

# -- catalog ---------------------------------------------------------------------------------


def test_ensure_model_is_idempotent_and_marks_local(session: Session) -> None:
    a = ensure_model(session, "ollama/qwen2.5:3b")
    b = ensure_model(session, "ollama/qwen2.5:3b")
    assert a is b
    assert a.is_local and a.price_in_per_mtok == 0
    assert not ensure_model(session, "groq/llama").is_local


def test_agent_versions_are_immutable(session: Session) -> None:
    kw = {"agent_id": "a", "version": "v1", "strategy": "direct"}
    first = ensure_agent_version(session, system_prompt="one", **kw)
    again = ensure_agent_version(session, system_prompt="one", **kw)
    assert first.id == again.id
    with pytest.raises(ValueError, match="different prompt"):
        ensure_agent_version(session, system_prompt="two", **kw)


def test_adhoc_case_is_deduplicated(session: Session) -> None:
    a = ensure_adhoc_case(session, {"prompt": "hi"})
    b = ensure_adhoc_case(session, {"prompt": "hi"})
    c = ensure_adhoc_case(session, {"prompt": "other"})
    assert a.id == b.id != c.id


# -- limits ----------------------------------------------------------------------------------


@pytest.mark.parametrize("kw", [{"timeout_s": 0}, {"max_steps": 0}, {"max_cost_usd": -1.0}])
def test_invalid_limits_rejected(kw: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        RunLimits(**kw)  # type: ignore[arg-type]


# -- tracing ---------------------------------------------------------------------------------


def test_tracer_nests_and_orders_spans() -> None:
    t = TraceBuilder(price_in_per_mtok=1.0, price_out_per_mtok=2.0)
    with t.step("outer"), t.step("inner"):
        t.record_llm_call(
            name="llm",
            input="i",
            output="o",
            input_tokens=1_000_000,
            output_tokens=0,
            started_at=datetime.now(UTC),
            duration_ms=5,
        )
    spans = t.spans
    assert [s.name for s in spans] == ["outer", "inner", "llm"]  # parents before children
    by_name = {s.name: s for s in spans}
    assert by_name["outer"].parent_id is None
    assert by_name["inner"].parent_id == by_name["outer"].id
    assert by_name["llm"].parent_id == by_name["inner"].id
    assert t.cost_usd == pytest.approx(1.0)
    assert t.is_paid


def test_tracer_records_errors_and_reraises() -> None:
    t = TraceBuilder()
    with pytest.raises(RuntimeError), t.step("boom"):
        raise RuntimeError("bad")
    (span,) = t.spans
    assert span.kind is SpanKind.STEP
    assert span.status is SpanStatus.ERROR
    assert "bad" in (span.error or "")


# -- CLI -------------------------------------------------------------------------------------


def test_cli_run_reports_failure_when_ollama_is_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")  # nothing listens here
    db = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"

    code = main(["--db", db, "run", "--model", "ollama/x:1b", "--prompt", "hi", "--timeout", "5"])

    out = capsys.readouterr().out
    assert code == 1
    assert "status   error" in out
    assert "ollama serve" in out


def test_cli_show_round_trip_and_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")
    db = f"sqlite:///{(tmp_path / 'cli2.db').as_posix()}"
    main(["--db", db, "run", "--model", "ollama/x:1b", "--prompt", "hi", "--timeout", "5"])
    run_id = capsys.readouterr().out.splitlines()[0].split()[1]

    assert main(["--db", db, "show", run_id]) == 0
    assert run_id in capsys.readouterr().out
    assert main(["--db", db, "show", "nope"]) == 2


def test_playground_task_matches_schema(session: Session) -> None:
    ensure_adhoc_case(session, {"prompt": "x"})
    assert session.get(orm.Task, "adhoc-playground").type == "qa_kb"  # type: ignore[union-attr]


def test_cli_changing_system_prompt_gets_a_new_auto_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")
    db = f"sqlite:///{(tmp_path / 'v.db').as_posix()}"
    base = ["--db", db, "run", "--model", "ollama/x:1b", "--prompt", "hi", "--timeout", "5"]
    assert main([*base, "--system", "prompt one"]) == 1
    assert main([*base, "--system", "prompt two"]) == 1  # no crash, no version clash
    capsys.readouterr()


def test_cli_explicit_version_conflict_is_a_clean_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")
    db = f"sqlite:///{(tmp_path / 'c.db').as_posix()}"
    base = ["--db", db, "run", "--model", "ollama/x:1b", "--prompt", "hi", "--timeout", "5"]
    main([*base, "--agent-version", "v1", "--system", "one"])
    capsys.readouterr()

    assert main([*base, "--agent-version", "v1", "--system", "two"]) == 2
    assert "different prompt" in capsys.readouterr().err


# -- CLI: strategies, tools, documents, compare ------------------------------------------------


def _offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str) -> str:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")  # nothing listens here
    return f"sqlite:///{(tmp_path / name).as_posix()}"


def test_cli_compare_runs_every_strategy_and_prints_a_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    db = _offline(monkeypatch, tmp_path, "cmp.db")
    code = main(
        ["--db", db, "compare", "--model", "ollama/x:1b", "--prompt", "hi", "--timeout", "5"]
    )
    out = capsys.readouterr().out
    assert code == 0
    for name in ("direct", "react", "graph"):
        assert name in out
    assert out.count("error") >= 3  # Ollama is down, so each strategy reports an error row


def test_cli_compare_rejects_unknown_strategy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    db = _offline(monkeypatch, tmp_path, "bad.db")
    args = ["--db", db, "compare", "--model", "ollama/x:1b", "--prompt", "hi"]
    assert main([*args, "--strategies", "direct,telepathy"]) == 2
    assert "strategies must be from" in capsys.readouterr().err


def test_cli_run_with_react_tools_and_docs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    db = _offline(monkeypatch, tmp_path, "r.db")
    doc = tmp_path / "paris.txt"
    doc.write_text("Paris is the capital of France.", encoding="utf-8")
    code = main(
        [
            "--db", db, "run", "--model", "ollama/x:1b", "--prompt", "capital of France?",
            "--strategy", "react", "--tools", "lookup_kb", "--doc", str(doc), "--timeout", "5",
        ]
    )  # fmt: skip
    assert code == 1  # model unreachable -> run recorded as an error, not a crash
    assert "status   error" in capsys.readouterr().out


def test_cli_rejects_missing_oversized_and_unknown_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    db = _offline(monkeypatch, tmp_path, "i.db")
    base = ["--db", db, "run", "--model", "ollama/x:1b", "--prompt", "hi", "--timeout", "5"]

    big = tmp_path / "big.txt"
    big.write_text("x" * 60_000, encoding="utf-8")
    assert main([*base, "--doc", str(big)]) == 2
    assert "limited to" in capsys.readouterr().err

    assert main([*base, "--doc", str(tmp_path / "missing.txt")]) == 2
    capsys.readouterr()

    assert main([*base, "--strategy", "react", "--tools", "rm_rf"]) == 2
    assert "unknown tool" in capsys.readouterr().err
