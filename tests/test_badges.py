from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from agentscope.badges import (
    COLORS,
    LABEL_COLOR,
    METRICS,
    NA_COLOR,
    badge_for,
    build_badge_files,
    color_for,
    render_badge,
    slug,
)
from agentscope.benchmark import build_export, write_export
from tests.test_benchmark import factory, finished  # noqa: F401  (fixtures)


def _luminance(hex_color: str) -> float:
    rgb = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


@pytest.mark.parametrize("color", COLORS)
def test_white_text_passes_wcag_aa_on_every_badge_colour(color: str) -> None:
    ratio = (1.0 + 0.05) / (_luminance(color) + 0.05)
    assert ratio >= 4.5, f"{color} has contrast {ratio:.2f}"


def test_colour_scale() -> None:
    assert color_for(0.95) != color_for(0.7) != color_for(0.5) != color_for(0.1)
    assert color_for(None) == NA_COLOR
    assert color_for(0.8) == color_for(1.0) and color_for(0.0) == color_for(0.39)


def test_badge_is_valid_accessible_svg() -> None:
    svg = badge_for("reliability", 0.874)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg") and root.get("role") == "img"
    assert root.get("aria-label") == "AgentScope reliability: 87%"
    assert "<title>AgentScope reliability: 87%</title>" in svg
    assert LABEL_COLOR in svg and color_for(0.874) in svg


def test_badge_text_is_escaped() -> None:
    svg = render_badge('a<b>&"c', "<script>x</script>", NA_COLOR)
    ET.fromstring(svg)  # still well-formed
    assert "<script>" not in svg and "&lt;script&gt;" in svg


def test_badge_is_deterministic_and_wider_for_longer_text() -> None:
    assert badge_for("quality", 0.5) == badge_for("quality", 0.5)
    short = int(re.search(r'width="(\d+)"', badge_for("quality", 0.5)).group(1))  # type: ignore[union-attr]
    long = int(re.search(r'width="(\d+)"', badge_for("consistency", 0.5)).group(1))  # type: ignore[union-attr]
    assert long > short


def test_missing_value_says_na() -> None:
    assert "n/a" in badge_for("quality", None)


def test_slug_is_filename_safe() -> None:
    assert (
        slug("direct+inline", "ollama/qwen2.5:3b", "quality")
        == "direct-inline--ollama-qwen2.5-3b--quality"
    )


def test_partial_coverage_agents_get_no_badge_and_clashes_are_refused() -> None:
    rows = [
        {"agent": "a", "model": "m/x", "comparable": True, "quality": 0.9, "reliability": 0.8,
         "completion_rate": 1.0, "consistency": None},
        {"agent": "p", "model": "m/x", "comparable": False, "quality": 0.9, "reliability": None,
         "completion_rate": 1.0, "consistency": 0.9},
    ]  # fmt: skip
    files = build_badge_files(rows)
    names = sorted(k for k in files if k.endswith(".svg"))
    assert names == [
        "badges/a--m-x--completion.svg",
        "badges/a--m-x--quality.svg",
        "badges/a--m-x--reliability.svg",
    ]  # no consistency (None), nothing for the partial agent
    assert {b["agent"] for b in files["badges/index.json"]["badges"]} == {"a"}
    clash = [dict(rows[0], agent="x+y"), dict(rows[0], agent="x-y")]
    with pytest.raises(ValueError, match="share the file name"):
        build_badge_files(clash)


def test_export_writes_badges(finished, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    bid, fac = finished()
    with fac() as s:
        files = build_export(s, bid)
    out = tmp_path / "data"
    write_export(files, out)
    index = (out / "badges" / "index.json").read_text(encoding="utf-8")
    assert '"metric": "quality"' in index
    svgs = sorted((out / "badges").glob("*.svg"))
    assert svgs and all(ET.fromstring(p.read_text(encoding="utf-8")) is not None for p in svgs)
    assert all(m in METRICS for m in ("reliability", "quality"))
