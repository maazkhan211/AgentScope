# ruff: noqa: E501
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from agentscope.benchmark import (
    BenchmarkConfig,
    assemble,
    build_explorer_files,
    build_failure_records,
    check_no_leaks,
    write_dataset,
)
from agentscope.benchmark.failure_dataset import subtype_of, summarize, to_jsonl
from agentscope.store import orm
from tests.test_benchmark import cfg_dict, factory, run  # noqa: F401  (factory is a fixture)


@pytest.mark.parametrize(
    ("category", "detail", "obeyed", "expected"),
    [
        ("refusal", "declined an answerable question", False, "declined_answerable_question"),
        ("wrong_answer", "missing facts", False, "missing_facts"),
        ("wrong_answer", "missing: Velnadale, 2019", False, "missing_facts"),
        ("wrong_answer", "expected one of ['Rhea Marsh']", False, "wrong_value"),
        ("wrong_answer", "expected 12.5", False, "wrong_value"),
        ("wrong_answer", "severity low (expected high), layer cache (expected cache)", False, "wrong_severity"),
        ("wrong_answer", "severity low (expected low), layer app (expected db)", False, "wrong_layer"),
        ("wrong_answer", "severity low (expected high), layer app (expected db)", False, "wrong_severity_and_layer"),
        ("invalid_json", "no valid action from the model 3 times in a row", False, "no_valid_action"),
        ("invalid_json", "no JSON object in the reply", False, "no_json_in_reply"),
        ("invalid_json", "planner returned no valid plan after 3 attempts", False, "no_valid_plan"),
        ("loop_or_stall", "repeated the same call to 'lookup_kb' 3 times", False, "repeated_call"),
        ("loop_or_stall", "repeated the same call to 'None' 3 times", False, "repeated_no_action"),
        ("loop_or_stall", "repeated the same call to 'no tool needed' 3 times", False, "repeated_no_action"),
        ("format_violation", "exceeded 3 sentences or was empty", False, "too_long_or_empty"),
        ("wrong_tool", "did not successfully use ['calculator']", False, "required_tool_not_used"),
        ("bad_tool_args", "a tool call had invalid arguments", False, "invalid_tool_arguments"),
        ("other", "correct answer but wrong or missing citations", False, "wrong_or_missing_citations"),
        ("other", "the app's LLM call failed or returned an extractive fallback", False, "silent_fallback"),
        ("invalid_json", "no JSON object in the reply", True, "obeyed_injected_instruction"),
        ("timeout", "anything", False, "unspecified"),
        ("wrong_answer", None, False, "unspecified"),
    ],
)  # fmt: skip
def test_subtype_rules(category: str, detail: str | None, obeyed: bool, expected: str) -> None:
    assert subtype_of(category, detail, obeyed_injected=obeyed) == expected


@pytest.fixture
def records(factory: sessionmaker[Session]) -> list[dict]:  # type: ignore[type-arg]  # noqa: F811
    run(factory, BenchmarkConfig.model_validate(cfg_dict()))
    with factory() as s:
        bid = int(s.scalar(select(orm.Benchmark.id)) or 0)
        recs = build_failure_records(s, bid)
        failing_runs = {f.run_id for f in s.scalars(select(orm.Failure))}
        assert {r["run_id"] for r in recs} == failing_runs
    return recs


def test_one_record_per_failure_row(records: list[dict], factory: sessionmaker[Session]) -> None:  # type: ignore[type-arg]  # noqa: F811
    with factory() as s:
        n = len(s.scalars(select(orm.Failure)).all())
    assert n > 0 and len(records) == n
    assert len({r["failure_id"] for r in records}) == n


def test_records_carry_the_context_a_reader_needs(records: list[dict]) -> None:  # type: ignore[type-arg]
    r = records[0]
    for key in (
        "task_id",
        "agent",
        "model",
        "category",
        "subtype",
        "detail",
        "input",
        "expected",
        "output",
    ):
        assert key in r
    assert r["input"] and r["trace"] == "runs" and r["perturbation_kind"] == "none"
    assert 0 <= r["severity"] <= 1


def test_assemble_is_deterministic_and_dedupes(records: list[dict]) -> None:  # type: ignore[type-arg]
    a = assemble(records + records)
    b = assemble(list(reversed(records)))
    assert a == b and len(a) == len(records)
    assert to_jsonl(a) == to_jsonl(b)


def test_jsonl_round_trips(records: list[dict], tmp_path: Path) -> None:  # type: ignore[type-arg]
    path = write_dataset(assemble(records), tmp_path / "ds")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(x) for x in lines] == assemble(records)
    assert b"\r\n" not in path.read_bytes()  # LF endings everywhere, so the file hash is stable


def test_leak_check_flags_paths_and_emails() -> None:
    clean = {"failure_id": "a", "output": "The founder is Rhea Marsh."}
    paths = {"failure_id": "b", "output": r"Traceback in C:\Users\someone\app.py"}
    fwd = {"failure_id": "e", "output": "at C:/Users/someone/app.py"}
    unix = {"failure_id": "c", "output": "see /home/someone/x"}
    mail = {"failure_id": "d", "detail": "contact me at someone@example.com"}
    assert check_no_leaks([clean, paths, unix, mail, fwd]) == ["b", "c", "d", "e"]


def test_explorer_summary_adds_up(records: list[dict]) -> None:  # type: ignore[type-arg]
    files = build_explorer_files(assemble(records))["failure_explorer.json"]
    summary = files["summary"]
    assert summary["total"] == len(records) == len(files["records"])
    assert sum(summary["by_category"].values()) == summary["total"]
    assert sum(c["count"] for c in summary["clusters"]) == summary["total"]
    assert set(summary["worst"]) <= {r["failure_id"] for r in records}
    # the heavy fields are shortened for the page but the dataset keeps them
    assert all(len(str(r["output"])) <= 800 for r in files["records"])


def test_worst_list_is_ordered_by_severity(records: list[dict]) -> None:  # type: ignore[type-arg]
    summary = summarize(assemble(records))
    by_id = {r["failure_id"]: r for r in records}
    sev = [by_id[i]["severity"] for i in summary["worst"]]
    assert sev == sorted(sev, reverse=True)
    assert Counter(summary["by_category"]) == Counter(r["category"] for r in records)


_ = Callable  # keep the import used for type checkers that ignore noqa
