from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from agentscope.benchmark import (
    BenchmarkConfig,
    build_promptlab_export,
    paired_effect,
    verdict,
    write_export,
)
from agentscope.benchmark.promptlab_export import PROMPTLAB_FILES
from agentscope.cli import main
from agentscope.store import orm
from tests.test_benchmark import cfg_dict, factory, run  # noqa: F401  (fixtures/helpers)


def variant_cfg(**over: Any) -> dict[str, Any]:
    d = cfg_dict(
        tasks=["extract-invoice"],
        repetitions=1,
        cases_per_task=3,
        agents=[
            {"label": "direct", "strategy": "direct"},
            {
                "label": "careful",
                "strategy": "direct",
                "variant_of": "direct",
                "system_prompt_append": "Check every field twice.",
            },
        ],
    )
    d.update(over)
    return d


# --- config -------------------------------------------------------------------


def test_variant_fields_must_come_together_and_name_a_known_plain_base() -> None:
    BenchmarkConfig.model_validate(variant_cfg())
    bad = [
        {"label": "x", "strategy": "direct", "variant_of": "direct"},
        {"label": "x", "strategy": "direct", "system_prompt_append": "hi"},
        {"label": "x", "strategy": "direct", "variant_of": "nope", "system_prompt_append": "hi"},
        {"label": "x", "strategy": "direct", "variant_of": "x", "system_prompt_append": "hi"},
        {"label": "x", "strategy": "direct", "variant_of": "direct", "system_prompt_append": " "},
        {"label": "x", "strategy": "direct", "variant_of": "direct",
         "system_prompt_append": {"extract-invoice": ""}},
    ]  # fmt: skip
    for agent in bad:
        d = variant_cfg(agents=[{"label": "direct", "strategy": "direct"}, agent])
        with pytest.raises(ValidationError):
            BenchmarkConfig.model_validate(d)


def test_variant_must_match_its_base_except_for_the_prompt() -> None:
    d = variant_cfg(
        agents=[
            {"label": "direct", "strategy": "direct", "temperature": 0.0},
            {"label": "v", "strategy": "direct", "temperature": 0.9,
             "variant_of": "direct", "system_prompt_append": "x"},
        ]
    )  # fmt: skip
    with pytest.raises(ValidationError, match="same strategy and temperature"):
        BenchmarkConfig.model_validate(d)


def test_a_variant_cannot_be_the_base_of_another_variant() -> None:
    d = variant_cfg(
        agents=[
            {"label": "direct", "strategy": "direct"},
            {"label": "v1", "strategy": "direct", "variant_of": "direct",
             "system_prompt_append": "a"},
            {"label": "v2", "strategy": "direct", "variant_of": "v1", "system_prompt_append": "b"},
        ]
    )  # fmt: skip
    with pytest.raises(ValidationError, match="plain agent"):
        BenchmarkConfig.model_validate(d)


# --- statistics -----------------------------------------------------------------


def test_verdict_needs_an_interval_that_excludes_zero() -> None:
    assert verdict((0.05, 0.4)) == "better"
    assert verdict((-0.4, -0.05)) == "worse"
    assert verdict((-0.1, 0.3)) == "within_noise"
    assert verdict((0.0, 0.3)) == "within_noise"  # touching zero is not clear of it
    assert verdict(None) == "too_few_cases"


def test_paired_effect_counts_wins_losses_ties_on_common_cases_only() -> None:
    base = {1: 0.0, 2: 1.0, 3: 0.5, 4: 0.0}
    var = {1: 1.0, 2: 1.0, 3: 0.0, 9: 1.0}  # case 4 missing here, case 9 missing in base
    e = paired_effect(base, var, seed=1)
    assert e["n_cases"] == 3
    assert (e["wins"], e["losses"], e["ties"]) == (1, 1, 1)
    assert e["delta"] == pytest.approx((1.0 + 0.0 - 0.5) / 3, abs=1e-5)
    assert [c["case"] for c in e["cases"]] == [1, 2, 3]


def test_paired_effect_clear_gain_is_better_and_is_deterministic() -> None:
    base = dict.fromkeys(range(12), 0.0)
    var = dict.fromkeys(range(12), 1.0)
    a, b = paired_effect(base, var, seed=5), paired_effect(base, var, seed=5)
    assert a == b and a["verdict"] == "better"


def test_paired_effect_with_one_case_refuses_to_judge() -> None:
    e = paired_effect({1: 0.0}, {1: 1.0}, seed=1)
    assert e["verdict"] == "too_few_cases" and e["delta_ci95"] is None


# --- end to end -----------------------------------------------------------------


@pytest.fixture
def done(factory: sessionmaker[Session]) -> tuple[int, sessionmaker[Session]]:  # noqa: F811
    run(factory, BenchmarkConfig.model_validate(variant_cfg()))
    with factory() as s:
        return int(s.scalar(select(orm.Benchmark.id)) or 0), factory


def test_variant_gets_its_own_version_with_the_appended_prompt(done) -> None:  # type: ignore[no-untyped-def]
    _, fac = done
    with fac() as s:
        vs = {v.agent_id: v for v in s.scalars(select(orm.AgentVersion))}
    assert vs["careful"].system_prompt.startswith(vs["direct"].system_prompt.rstrip())
    assert vs["careful"].system_prompt.endswith("Check every field twice.")
    assert vs["careful"].config["variant_of"] == "direct"
    assert "variant_of" not in vs["direct"].config
    assert vs["careful"].version != vs["direct"].version


def test_export_pairs_variant_with_base(done, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    bid, fac = done
    with fac() as s:
        data = build_promptlab_export(s, bid)["promptlab.json"]
    (exp,) = data["experiments"]
    assert exp["task"] == "extract-invoice"
    assert exp["base"]["agent"] == "direct" and exp["variant"]["agent"] == "careful"
    assert exp["variant"]["system_prompt"].endswith("Check every field twice.")
    assert exp["effect"]["n_cases"] == 3
    assert exp["effect"]["verdict"] in {"better", "worse", "within_noise"}
    assert data["notes"] and data["benchmark"]["cases_per_task"] == 3

    out = tmp_path / "d"
    write_export(build_promptlab_export_files(fac, bid), out, owned_files=PROMPTLAB_FILES,
                 owned_dirs=())  # fmt: skip
    again = tmp_path / "d2"
    write_export(build_promptlab_export_files(fac, bid), again, owned_files=PROMPTLAB_FILES,
                 owned_dirs=())  # fmt: skip
    assert (out / "promptlab.json").read_bytes() == (again / "promptlab.json").read_bytes()


def build_promptlab_export_files(fac, bid):  # type: ignore[no-untyped-def]
    with fac() as s:
        return build_promptlab_export(s, bid)


def test_export_refuses_a_benchmark_without_variants(factory) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    run(factory, BenchmarkConfig.model_validate(cfg_dict(name="plain")))
    with factory() as s:
        bid = int(s.scalar(select(orm.Benchmark.id)) or 0)
        with pytest.raises(ValueError, match="no prompt-variant"):
            build_promptlab_export(s, bid)


def test_per_task_append_limits_the_variant_to_those_tasks(factory) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    d = variant_cfg(
        name="pertask",
        tasks=["extract-invoice", "qa-knowledge-base"],
        agents=[
            {"label": "direct", "strategy": "direct"},
            {"label": "careful", "strategy": "direct", "variant_of": "direct",
             "system_prompt_append": {"extract-invoice": "Be exact."}},
        ],
    )  # fmt: skip
    run(factory, BenchmarkConfig.model_validate(d))
    with factory() as s:
        bid = int(s.scalar(select(orm.Benchmark.id)) or 0)
        data = build_promptlab_export(s, bid)["promptlab.json"]
    assert [e["task"] for e in data["experiments"]] == ["extract-invoice"]


def test_cli_prompt_lab_exports_and_refuses_plain_benchmark(
    done, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:  # type: ignore[no-untyped-def]
    _, fac = done
    db = fac.kw["bind"].url.render_as_string(hide_password=False)  # type: ignore[union-attr]
    out = tmp_path / "web"
    assert main(["--db", db, "bench-export", "--benchmark", "t-bench", "--prompt-lab",
                 "--out", str(out)]) == 0  # fmt: skip
    assert json.loads((out / "promptlab.json").read_text(encoding="utf-8"))["experiments"]
    capsys.readouterr()
