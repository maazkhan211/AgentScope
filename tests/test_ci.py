from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from agentscope.adapters import external, sdk
from agentscope.ci import CiError, CiSettings, baseline_of, compare, render_markdown, run_ci

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "ci-agent"


def settings(tmp_path: Path, cmd: str = "python agent.py", **over: Any) -> CiSettings:
    base: dict[str, Any] = {
        "command": cmd,
        "label": "example-agent",
        "cwd": EXAMPLE,
        "tasks": ["extract-invoice"],
        "tasks_dir": ROOT / "tasks",
        "cases": 6,
        "baseline": tmp_path / "base.json",
    }
    base.update(over)
    return CiSettings(**base)


def quiet(**kw: Any):  # type: ignore[no-untyped-def]
    return {"progress": lambda _s: None, **kw}


# -- the decision logic (no processes) ---------------------------------------------------------


def fake_report(
    quality: float, ci: tuple[float, float] | None = None, **settings_over: Any
) -> dict[str, Any]:
    return {
        "report_version": 1, "methodology_version": "1.0", "agent": "a", "model": "external/agent",
        "settings": {"tasks": ["t"], "cases_per_task": 5, "repetitions": 1, "seed": 21,
                     "cases_fingerprint": "abc", **settings_over},
        "overall": {"quality": quality, "quality_ci95": list(ci) if ci else None,
                    "completion_rate": 1.0, "n_runs": 5, "failures": {}},
        "tasks": {"t": {"quality": quality, "quality_ci95": None, "completion_rate": 1.0}},
    }  # fmt: skip


def test_passes_within_the_allowed_drop_and_fails_beyond_it() -> None:
    base = baseline_of(fake_report(0.9))
    ok = compare(fake_report(0.86), base, max_drop=0.05, min_score=None)
    assert ok["passed"] and ok["drop"] == pytest.approx(0.04)
    bad = compare(fake_report(0.80), base, max_drop=0.05, min_score=None)
    assert not bad["passed"] and "fell by 0.100" in bad["reasons"][0]
    assert compare(fake_report(0.95), base, max_drop=0.0, min_score=None)["passed"]  # improvement


def test_the_boundary_is_inclusive() -> None:
    base = baseline_of(fake_report(0.9))
    assert compare(fake_report(0.85), base, max_drop=0.05, min_score=None)["passed"]


def test_min_score_works_without_a_baseline() -> None:
    assert not compare(fake_report(0.5), None, max_drop=0.05, min_score=0.6)["passed"]
    assert compare(fake_report(0.7), None, max_drop=0.05, min_score=0.6)["passed"]
    assert compare(fake_report(0.1), None, max_drop=0.05, min_score=None)["passed"]


def test_a_baseline_from_other_settings_is_refused_not_compared() -> None:
    base = baseline_of(fake_report(0.9, cases_per_task=10))
    with pytest.raises(CiError, match="different settings"):
        compare(fake_report(0.9), base, max_drop=0.05, min_score=None)
    base = baseline_of(fake_report(0.9, cases_fingerprint="zzz"))
    with pytest.raises(CiError, match="different settings"):
        compare(fake_report(0.9), base, max_drop=0.05, min_score=None)


def test_noise_is_flagged_when_the_baseline_is_inside_the_interval() -> None:
    base = baseline_of(fake_report(0.9))
    v = compare(fake_report(0.8, ci=(0.7, 0.95)), base, max_drop=0.05, min_score=None)
    assert v["within_noise"] is True and not v["passed"]
    assert "may be noise" in render_markdown(fake_report(0.8, ci=(0.7, 0.95)), v)
    v = compare(fake_report(0.8, ci=(0.75, 0.85)), base, max_drop=0.05, min_score=None)
    assert v["within_noise"] is False


def test_baseline_file_holds_scores_and_settings_only() -> None:
    b = baseline_of(fake_report(0.9, ci=(0.8, 1.0)))
    assert set(b) == {
        "report_version",
        "methodology_version",
        "agent",
        "settings",
        "overall",
        "tasks",
    }
    assert b["overall"] == {"quality": 0.9}  # no interval, no timing: stable to re-create


# -- end to end with the example agent ---------------------------------------------------------


def test_create_baseline_pass_then_catch_a_regression(tmp_path: Path) -> None:
    make = run_ci(settings(tmp_path, update_baseline=True), **quiet())
    assert make.exit_code == 0 and (tmp_path / "base.json").exists()
    assert json.loads((tmp_path / "base.json").read_text())["overall"]["quality"] == 1.0

    same = run_ci(settings(tmp_path, require_baseline=True), **quiet())
    assert same.exit_code == 0 and same.verdict["drop"] == 0

    worse = run_ci(settings(tmp_path, "python agent.py --degrade"), **quiet())
    assert worse.exit_code == 1 and worse.verdict["drop"] > 0.05
    assert "FAILED" in worse.markdown


def test_outputs_json_badge_and_github_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, summary = tmp_path / "out.txt", tmp_path / "sum.md"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    res = run_ci(
        settings(tmp_path, baseline=None),
        **quiet(json_out=tmp_path / "r.json", badge_out=tmp_path / "b.svg"),
    )
    assert res.exit_code == 0
    assert "passed=true" in out.read_text() and "score=1.0" in out.read_text()
    assert "AgentScope: passed" in summary.read_text()
    assert "AgentScope quality: 100%" in (tmp_path / "b.svg").read_text()
    assert json.loads((tmp_path / "r.json").read_text())["verdict"]["passed"] is True
    assert res.verdict["note"].startswith("no baseline given")


def test_problems_with_the_check_itself_are_errors_not_failures(tmp_path: Path) -> None:
    with pytest.raises(CiError, match="unknown task"):
        run_ci(settings(tmp_path, tasks=["nope"]), **quiet())
    with pytest.raises(CiError, match="could not start"):
        run_ci(settings(tmp_path, "definitely-not-a-program-xyz"), **quiet())
    with pytest.raises(CiError, match="does not exist"):
        run_ci(settings(tmp_path, require_baseline=True), **quiet())
    with pytest.raises(CiError, match="slug"):
        run_ci(settings(tmp_path, label="bad label; rm -rf"), **quiet())
    with pytest.raises(CiError, match="bundled adapter"):
        run_ci(settings(tmp_path, label="triagent"), **quiet())
    with pytest.raises(CiError, match="between 0 and 1"):
        run_ci(settings(tmp_path, max_drop=2), **quiet())


def test_a_corrupt_baseline_fails_before_the_agent_runs(tmp_path: Path) -> None:
    (tmp_path / "base.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(CiError, match="cannot read baseline"):
        run_ci(settings(tmp_path), **quiet())
    (tmp_path / "base.json").write_text('{"hello": 1}', encoding="utf-8")
    with pytest.raises(CiError, match="not an AgentScope baseline"):
        run_ci(settings(tmp_path), **quiet())


def test_the_registered_agent_does_not_leak_into_the_bundled_registry(tmp_path: Path) -> None:
    run_ci(settings(tmp_path, update_baseline=True), **quiet())
    assert "example-agent" not in external.registry()


# -- secrets and the SDK -----------------------------------------------------------------------


def test_environment_variables_are_only_forwarded_when_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    monkeypatch.setenv("MY_SECRET_KEY", "hunter2")
    fake = ROOT / "tests" / "fake_adapter.py"

    async def ask(env_pass: tuple[str, ...]) -> str:
        spec = external.AdapterSpec(
            "envtest", [sys.executable, str(fake)], fake.parent, ["t"], None, "x", env_pass
        )
        external.register_adhoc(spec)
        try:
            worker = await external.get_worker("envtest", "m")
            return str(
                (await worker.ask({"task": "t", "case_input": {"prompt": "ENV"}, "model": "m"}))[
                    "answer"
                ]
            )
        finally:
            await external.shutdown_workers()
            external.clear_adhoc()

    assert asyncio.run(ask(())) == ""
    assert "MY_SECRET_KEY" in asyncio.run(ask(("MY_SECRET_KEY",)))
    assert os.environ["MY_SECRET_KEY"] == "hunter2"


def test_sdk_matches_the_adapter_protocol_helper() -> None:
    def code(path: Path) -> str:
        return path.read_text(encoding="utf-8").split("from __future__", 1)[1]

    assert code(Path(sdk.__file__)) == code(ROOT / "adapters" / "_protocol.py")


def test_bundled_names_cannot_be_shadowed() -> None:
    spec = external.AdapterSpec("triagent", ["x"], Path("."), ["t"], None, "c")
    with pytest.raises(ValueError, match="bundled adapter"):
        external.register_adhoc(spec)


def test_works_when_installed_without_the_repository_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """pip install puts the package in site-packages, with no adapters/registry.json beside it.
    The CI job caught this once; keep it caught locally too."""
    monkeypatch.setattr(external, "ROOT", tmp_path / "site-packages-no-checkout")
    assert external.registry() == {}
    res = run_ci(settings(tmp_path, update_baseline=True), **quiet())
    assert res.exit_code == 0
    with pytest.raises(ValueError, match="unknown adapter"):
        external.resolve_adapter("triagent")


def test_no_change_prints_as_zero_not_negative_zero() -> None:
    report = fake_report(0.9)
    md = render_markdown(
        report, compare(report, baseline_of(report), max_drop=0.05, min_score=None)
    )
    assert "-0.0%" not in md and "+0.0%" in md
