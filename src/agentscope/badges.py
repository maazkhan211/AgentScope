"""Static, accessible, shields-style SVG badges: ``AgentScope reliability | 87%``.

Badges are plain files generated at export time, so they cost nothing to host and need no
server. Colours are chosen so that white text passes the WCAG AA contrast ratio (4.5:1); a test
checks every colour. Output is deterministic.
"""

from __future__ import annotations

import re
from typing import Any
from xml.sax.saxutils import escape

LABEL_COLOR = "#57606a"
NA_COLOR = "#6e7781"
# (minimum score, colour): checked top to bottom
_SCALE = ((0.8, "#1a7f37"), (0.6, "#7d4e00"), (0.4, "#b34000"), (0.0, "#cf222e"))
COLORS = (LABEL_COLOR, NA_COLOR, *(c for _, c in _SCALE))

METRICS: dict[str, str] = {
    "reliability": "AgentScope reliability",
    "quality": "AgentScope quality",
    "completion": "AgentScope completion",
    "consistency": "AgentScope consistency",
}
_ROW_KEY = {
    "reliability": "reliability",
    "quality": "quality",
    "completion": "completion_rate",
    "consistency": "consistency",
}

_NARROW = set("iljI.,:;|!' ()[]{}/\\")
_WIDE = set("mwMW@%")


def _text_width(text: str) -> int:
    """Approximate width in px of ``text`` at 11px Verdana, which shields.io also assumes."""
    total = 0.0
    for ch in text:
        total += 3.9 if ch in _NARROW else 10.2 if ch in _WIDE else 7.4 if ch.isupper() else 6.6
    return int(total + 0.5)


def color_for(score: float | None) -> str:
    if score is None:
        return NA_COLOR
    for floor, color in _SCALE:
        if score >= floor:
            return color
    return _SCALE[-1][1]


def render_badge(label: str, value: str, color: str) -> str:
    """A flat 20px badge. ``label`` and ``value`` are escaped; nothing is interpolated raw."""
    pad = 7
    lw, vw = _text_width(label) + 2 * pad, _text_width(value) + 2 * pad
    w = lw + vw
    text = f"{label}: {value}"
    label_e, value_e, text_e = escape(label), escape(value), escape(text, {'"': "&quot;"})
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="20" role="img" '
        f'aria-label="{text_e}"><title>{escape(text)}</title>'
        f'<clipPath id="r"><rect width="{w}" height="20" rx="3" fill="#fff"/></clipPath>'
        f'<g clip-path="url(#r)"><rect width="{lw}" height="20" fill="{LABEL_COLOR}"/>'
        f'<rect x="{lw}" width="{vw}" height="20" fill="{color}"/></g>'
        '<g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" '
        'font-size="11" text-rendering="geometricPrecision">'
        f'<text x="{lw / 2:.1f}" y="14">{label_e}</text>'
        f'<text x="{lw + vw / 2:.1f}" y="14">{value_e}</text></g></svg>\n'
    )


def badge_for(metric: str, value: float | None) -> str:
    label = METRICS[metric]
    text = "n/a" if value is None else f"{round(value * 100)}%"
    return render_badge(label, text, color_for(value))


def slug(*parts: str) -> str:
    return "--".join(re.sub(r"[^a-z0-9.]+", "-", p.lower()).strip("-") for p in parts)


def build_badge_files(overall: list[dict[str, Any]]) -> dict[str, Any]:
    """``badges/<agent>--<model>--<metric>.svg`` for every agent that ran all the tasks.

    Agents that covered only some tasks get no badge: a score over fewer tasks is not
    comparable and a badge strips that caveat away.
    """
    files: dict[str, Any] = {}
    index: list[dict[str, Any]] = []
    for row in overall:
        if not row.get("comparable"):
            continue
        for metric in METRICS:
            value = row.get(_ROW_KEY[metric])
            if value is None:
                continue
            name = slug(row["agent"], row["model"], metric)
            path = f"badges/{name}.svg"
            if path in files:
                raise ValueError(f"two badges would share the file name {path}")
            files[path] = badge_for(metric, value)
            index.append(
                {
                    "agent": row["agent"],
                    "model": row["model"],
                    "metric": metric,
                    "value": value,
                    "file": path,
                }
            )
    files["badges/index.json"] = {
        "metrics": dict(METRICS),
        "badges": sorted(index, key=lambda b: (b["agent"], b["model"], b["metric"])),
    }
    return files
