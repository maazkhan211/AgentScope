"""Changelog diff: what moved between two exports of the leaderboard.

Pure functions over the exported ``leaderboard.json`` and ``manifest.json``, so the same engine
works on files from disk or from an earlier git revision. Nothing here runs a benchmark.

Honesty rules: a change is called a regression or an improvement only when the two 95%
intervals do not overlap. A move whose intervals overlap is reported as "within noise" so a
reader is not told a story the sample cannot support. If the two runs used different settings
(cases, repetitions, seed, methodology), the entry carries a caveat.
"""

from __future__ import annotations

from typing import Any

SCHEMA_VERSION = 1
FALLBACK_DELTA = 0.05  # used only when a row has no interval to compare


def _key(row: dict[str, Any]) -> tuple[str, str]:
    return (row["agent"], row["model"])


def _tkey(row: dict[str, Any]) -> tuple[str, str, str]:
    return (row["agent"], row["model"], row["task"])


def _rank(rows: list[dict[str, Any]]) -> dict[tuple[str, str], int]:
    """Rank comparable agents by reliability (1 = best). Ties break by name for stability."""
    ranked = sorted(
        (r for r in rows if r.get("comparable", True)),
        key=lambda r: (-(r.get("reliability") or 0.0), r["agent"], r["model"]),
    )
    return {_key(r): i + 1 for i, r in enumerate(ranked)}


def _status(old: dict[str, Any], new: dict[str, Any]) -> tuple[str, float | None]:
    """Classify a quality change. Returns (status, delta)."""
    qo, qn = old.get("quality"), new.get("quality")
    if qo is None or qn is None:
        return "unchanged", None
    delta = round(qn - qo, 6)
    if delta == 0:
        return "unchanged", delta
    co, cn = old.get("quality_ci95"), new.get("quality_ci95")
    if co and cn:
        separate = cn[0] > co[1] or cn[1] < co[0]
        if not separate:
            return "within_noise", delta
        return ("improvement" if delta > 0 else "regression"), delta
    if abs(delta) < FALLBACK_DELTA:
        return "within_noise", delta
    return ("improvement" if delta > 0 else "regression"), delta


def _bench_ref(manifest: dict[str, Any]) -> dict[str, Any]:
    b = manifest.get("benchmark", {})
    return {"benchmark": b.get("name"), "as_of": b.get("as_of"), "id": b.get("id")}


_SETTINGS = ("cases_per_task", "repetitions", "seed", "split")


def _caveats(old_m: dict[str, Any], new_m: dict[str, Any]) -> list[str]:
    out: list[str] = []
    ob, nb = old_m.get("benchmark", {}), new_m.get("benchmark", {})
    differing = [s for s in _SETTINGS if ob.get(s) != nb.get(s)]
    if differing:
        out.append(
            "Settings differ between the two runs ("
            + ", ".join(differing)
            + "), so the comparison is indicative, not like for like."
        )
    if old_m.get("methodology_version") != new_m.get("methodology_version"):
        out.append("The methodology version changed between the two runs.")
    return out


def _row_change(old: dict[str, Any] | None, new: dict[str, Any] | None) -> dict[str, Any]:
    base = new or old or {}
    change: dict[str, Any] = {
        "agent": base["agent"],
        "model": base["model"],
    }
    if "task" in base:
        change["task"] = base["task"]
    if old is None:
        change["status"] = "new"
        change["quality_new"] = (new or {}).get("quality")
        change["quality_ci95_new"] = (new or {}).get("quality_ci95")
        return change
    if new is None:
        change["status"] = "removed"
        change["quality_old"] = old.get("quality")
        return change
    status, delta = _status(old, new)
    change.update(
        status=status,
        quality_old=old.get("quality"),
        quality_new=new.get("quality"),
        quality_delta=delta,
        quality_ci95_old=old.get("quality_ci95"),
        quality_ci95_new=new.get("quality_ci95"),
        reliability_old=old.get("reliability"),
        reliability_new=new.get("reliability"),
    )
    return change


def baseline_entry(leaderboard: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    """The first entry: current standings, no comparison available."""
    rows = leaderboard["overall"]
    ranks = _rank(rows)
    agents = []
    for r in sorted(rows, key=lambda r: (ranks.get(_key(r), 10**6), r["agent"])):
        agents.append(
            {
                "agent": r["agent"],
                "model": r["model"],
                "status": "new",
                "rank_new": ranks.get(_key(r)),
                "quality_new": r.get("quality"),
                "quality_ci95_new": r.get("quality_ci95"),
                "reliability_new": r.get("reliability"),
                "comparable": r.get("comparable", True),
            }
        )
    to = _bench_ref(manifest)
    return {
        "id": f"{to['benchmark']}@{(to['as_of'] or '')[:10]}",
        "kind": "baseline",
        "from": None,
        "to": to,
        "summary": {
            "agents_added": len(agents),
            "agents_removed": 0,
            "rank_changes": 0,
            "regressions": 0,
            "improvements": 0,
            "within_noise": 0,
        },
        "agents": agents,
        "tasks": [],
        "caveats": [],
    }


def diff_entry(
    old_lb: dict[str, Any],
    old_m: dict[str, Any],
    new_lb: dict[str, Any],
    new_m: dict[str, Any],
) -> dict[str, Any]:
    """Compare two exports and describe what changed."""
    old_rows = {_key(r): r for r in old_lb["overall"]}
    new_rows = {_key(r): r for r in new_lb["overall"]}
    old_rank, new_rank = _rank(old_lb["overall"]), _rank(new_lb["overall"])

    agents: list[dict[str, Any]] = []
    for k in sorted(set(old_rows) | set(new_rows), key=lambda k: (new_rank.get(k, 10**6), k)):
        ch = _row_change(old_rows.get(k), new_rows.get(k))
        ch["rank_old"], ch["rank_new"] = old_rank.get(k), new_rank.get(k)
        if ch["rank_old"] and ch["rank_new"]:
            ch["rank_delta"] = ch["rank_old"] - ch["rank_new"]  # positive = moved up
        agents.append(ch)

    old_t = {_tkey(r): r for r in old_lb["by_task"]}
    new_t = {_tkey(r): r for r in new_lb["by_task"]}
    tasks = [
        c
        for c in (_row_change(old_t.get(k), new_t.get(k)) for k in sorted(set(old_t) | set(new_t)))
        if c["status"] != "unchanged"
    ]

    summary = {
        "agents_added": _count(agents, "new"),
        "agents_removed": _count(agents, "removed"),
        "rank_changes": sum(1 for c in agents if c.get("rank_delta")),
        "regressions": _count(agents, "regression") + _count(tasks, "regression"),
        "improvements": _count(agents, "improvement") + _count(tasks, "improvement"),
        "within_noise": _count(agents, "within_noise") + _count(tasks, "within_noise"),
    }
    to, frm = _bench_ref(new_m), _bench_ref(old_m)
    return {
        "id": f"{to['benchmark']}@{(to['as_of'] or '')[:10]}",
        "kind": "diff",
        "from": frm,
        "to": to,
        "summary": summary,
        "agents": agents,
        "tasks": tasks,
        "caveats": _caveats(old_m, new_m),
    }


def _count(items: list[dict[str, Any]], status: str) -> int:
    return sum(1 for c in items if c["status"] == status)


def merge_history(history: dict[str, Any] | None, entry: dict[str, Any]) -> dict[str, Any]:
    """Add ``entry`` (newest first). Re-running the same comparison replaces its entry."""
    entries = [e for e in (history or {}).get("entries", []) if e.get("id") != entry["id"]]
    entries.insert(0, entry)
    return {"schema_version": SCHEMA_VERSION, "entries": entries}
