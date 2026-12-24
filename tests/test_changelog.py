from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agentscope.changelog import baseline_entry, diff_entry, merge_history
from agentscope.cli import main


def _row(agent: str, q: float, ci: tuple[float, float], rel: float, **kw: Any) -> dict[str, Any]:
    return {
        "agent": agent,
        "model": "m",
        "quality": q,
        "quality_ci95": list(ci),
        "reliability": rel,
        "comparable": True,
        **kw,
    }


def _lb(*rows: dict[str, Any], by_task: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"overall": list(rows), "by_task": by_task or []}


def _man(name: str = "bench", as_of: str = "2026-01-01T00:00:00+00:00", **settings: Any) -> dict:
    b = {"name": name, "as_of": as_of, "id": 1, "cases_per_task": 4, "repetitions": 3, "seed": 7}
    b.update(settings)
    return {"benchmark": b, "methodology_version": "1.0"}


def test_baseline_lists_ranked_agents_and_no_comparison() -> None:
    e = baseline_entry(
        _lb(_row("a", 0.4, (0.3, 0.5), 0.5), _row("b", 0.8, (0.7, 0.9), 0.8)), _man()
    )
    assert e["kind"] == "baseline" and e["from"] is None
    assert [a["agent"] for a in e["agents"]] == ["b", "a"]
    assert [a["rank_new"] for a in e["agents"]] == [1, 2]
    assert e["summary"]["regressions"] == 0


def test_non_overlapping_drop_is_a_regression_and_overlapping_is_noise() -> None:
    old = _lb(_row("a", 0.80, (0.70, 0.90), 0.8), _row("b", 0.50, (0.30, 0.70), 0.5))
    new = _lb(_row("a", 0.40, (0.30, 0.50), 0.4), _row("b", 0.40, (0.20, 0.60), 0.4))
    e = diff_entry(old, _man(), new, _man(name="bench2"))
    by = {c["agent"]: c for c in e["agents"]}
    assert by["a"]["status"] == "regression"
    assert by["a"]["quality_delta"] == pytest.approx(-0.4)
    assert by["b"]["status"] == "within_noise"  # a real drop in the point estimate, overlapping CIs
    assert e["summary"]["regressions"] == 1 and e["summary"]["within_noise"] == 1


def test_improvement_and_unchanged() -> None:
    old = _lb(_row("a", 0.2, (0.1, 0.3), 0.3), _row("b", 0.6, (0.5, 0.7), 0.6))
    new = _lb(_row("a", 0.8, (0.7, 0.9), 0.8), _row("b", 0.6, (0.5, 0.7), 0.6))
    by = {c["agent"]: c for c in diff_entry(old, _man(), new, _man(name="x"))["agents"]}
    assert by["a"]["status"] == "improvement"
    assert by["b"]["status"] == "unchanged"


def test_rank_change_positive_means_moved_up() -> None:
    old = _lb(_row("a", 0.5, (0.4, 0.6), 0.5), _row("b", 0.7, (0.6, 0.8), 0.7))
    new = _lb(_row("a", 0.9, (0.8, 1.0), 0.9), _row("b", 0.7, (0.6, 0.8), 0.7))
    e = diff_entry(old, _man(), new, _man(name="x"))
    by = {c["agent"]: c for c in e["agents"]}
    assert (by["a"]["rank_old"], by["a"]["rank_new"], by["a"]["rank_delta"]) == (2, 1, 1)
    assert by["b"]["rank_delta"] == -1
    assert e["summary"]["rank_changes"] == 2


def test_new_and_removed_agents() -> None:
    old = _lb(_row("a", 0.5, (0.4, 0.6), 0.5), _row("gone", 0.5, (0.4, 0.6), 0.5))
    new = _lb(_row("a", 0.5, (0.4, 0.6), 0.5), _row("fresh", 0.5, (0.4, 0.6), 0.5))
    e = diff_entry(old, _man(), new, _man(name="x"))
    status = {c["agent"]: c["status"] for c in e["agents"]}
    assert status["gone"] == "removed" and status["fresh"] == "new"
    assert e["summary"]["agents_added"] == 1 and e["summary"]["agents_removed"] == 1


def test_non_comparable_rows_are_not_ranked() -> None:
    old = _lb(_row("a", 0.5, (0.4, 0.6), 0.5))
    new = _lb(
        _row("a", 0.5, (0.4, 0.6), 0.5), _row("partial", 0.9, (0.8, 1.0), 0.9, comparable=False)
    )
    by = {c["agent"]: c for c in diff_entry(old, _man(), new, _man(name="x"))["agents"]}
    assert by["partial"]["rank_new"] is None and by["a"]["rank_new"] == 1


def test_task_level_changes_report_only_what_moved() -> None:
    t = lambda q, ci: {"agent": "a", "model": "m", "task": "t1", "quality": q, "quality_ci95": ci}  # noqa: E731
    old = _lb(_row("a", 0.5, (0.4, 0.6), 0.5), by_task=[t(1.0, [0.9, 1.0])])
    new = _lb(_row("a", 0.5, (0.4, 0.6), 0.5), by_task=[t(0.2, [0.1, 0.3])])
    e = diff_entry(old, _man(), new, _man(name="x"))
    assert [c["status"] for c in e["tasks"]] == ["regression"]
    assert e["summary"]["regressions"] == 1


def test_different_settings_produce_a_caveat() -> None:
    row = _row("a", 0.5, (0.4, 0.6), 0.5)
    e = diff_entry(_lb(row), _man(), _lb(row), _man(name="x", cases_per_task=8, seed=9))
    assert any("cases_per_task" in c and "seed" in c for c in e["caveats"])
    same = diff_entry(_lb(row), _man(), _lb(row), _man(name="x"))
    assert same["caveats"] == []


def test_missing_interval_uses_a_delta_threshold() -> None:
    a = {"agent": "a", "model": "m", "quality": 0.5, "reliability": 0.5, "comparable": True}
    small = dict(a, quality=0.52)
    big = dict(a, quality=0.9)
    assert (
        diff_entry(_lb(a), _man(), _lb(small), _man(name="x"))["agents"][0]["status"]
        == "within_noise"
    )
    assert (
        diff_entry(_lb(a), _man(), _lb(big), _man(name="x"))["agents"][0]["status"] == "improvement"
    )


def test_merge_history_is_newest_first_and_idempotent() -> None:
    e1 = baseline_entry(_lb(_row("a", 0.5, (0.4, 0.6), 0.5)), _man(name="one", as_of="2026-01-01"))
    e2 = baseline_entry(_lb(_row("a", 0.5, (0.4, 0.6), 0.5)), _man(name="two", as_of="2026-01-08"))
    h = merge_history(merge_history(None, e1), e2)
    assert [e["to"]["benchmark"] for e in h["entries"]] == ["two", "one"]
    again = merge_history(h, e2)
    assert len(again["entries"]) == 2


def _write_export(d: Path, lb: dict[str, Any], man: dict[str, Any]) -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / "leaderboard.json").write_text(json.dumps(lb), encoding="utf-8")
    (d / "manifest.json").write_text(json.dumps(man), encoding="utf-8")


def test_cli_baseline_then_diff_then_rerun_is_idempotent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old, new = tmp_path / "old", tmp_path / "new"
    hist = tmp_path / "changelog.json"
    _write_export(old, _lb(_row("a", 0.8, (0.7, 0.9), 0.8)), _man(name="one", as_of="2026-01-01"))
    _write_export(new, _lb(_row("a", 0.3, (0.2, 0.4), 0.3)), _man(name="two", as_of="2026-01-08"))

    assert main(["changelog", "--new-dir", str(old), "--history", str(hist)]) == 0
    assert (
        main(["changelog", "--new-dir", str(new), "--old-dir", str(old), "--history", str(hist)])
        == 0
    )
    assert (
        main(["changelog", "--new-dir", str(new), "--old-dir", str(old), "--history", str(hist)])
        == 0
    )
    data = json.loads(hist.read_text(encoding="utf-8"))
    assert [e["kind"] for e in data["entries"]] == ["diff", "baseline"]
    assert data["entries"][0]["summary"]["regressions"] == 1
    assert "regression" in capsys.readouterr().out


def test_cli_refuses_same_run_missing_files_and_corrupt_history(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    d = tmp_path / "d"
    _write_export(d, _lb(_row("a", 0.5, (0.4, 0.6), 0.5)), _man())
    hist = tmp_path / "h.json"
    assert (
        main(["changelog", "--new-dir", str(d), "--old-dir", str(d), "--history", str(hist)]) == 2
    )
    assert not hist.exists()
    assert main(["changelog", "--new-dir", str(tmp_path / "nope"), "--history", str(hist)]) == 2
    hist.write_text("{not json", encoding="utf-8")
    assert main(["changelog", "--new-dir", str(d), "--history", str(hist)]) == 2
    assert hist.read_text(encoding="utf-8") == "{not json"  # never overwritten
    capsys.readouterr()


def test_cli_dry_run_writes_nothing(tmp_path: Path) -> None:
    d = tmp_path / "d"
    _write_export(d, _lb(_row("a", 0.5, (0.4, 0.6), 0.5)), _man())
    hist = tmp_path / "h.json"
    assert main(["changelog", "--new-dir", str(d), "--history", str(hist), "--dry-run"]) == 0
    assert not hist.exists()
