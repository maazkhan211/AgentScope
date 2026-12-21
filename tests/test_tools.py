from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentscope.tools import (
    CassetteMiss,
    CassetteMode,
    CassetteStore,
    Tool,
    ToolError,
    ToolRegistry,
    build_toolset,
    evaluate_expression,
)
from agentscope.tools.builtin import make_wikipedia_summary
from agentscope.tools.cassette import call_key
from agentscope.tools.safe_http import check_url, fetch_json


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# -- calculator ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("2+2", 4),
        ("6 * 7", 42),
        ("(1 + 2) * 3 - 4 / 2", 7.0),
        ("2 ** 10", 1024),
        ("-5 + +3", -2),
        ("17 // 5", 3),
        ("17 % 5", 2),
        ("0.1 + 0.2", pytest.approx(0.3)),
    ],
)
def test_calculator_arithmetic(expr: str, expected: float) -> None:
    assert evaluate_expression(expr) == expected


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('echo hi')",
        "open('x')",
        "[1,2,3]",
        "x + 1",
        "(1).__class__",
        "'a' * 3",
        "True + 1",
        "1; 2",
        "",
        "2 +",
        "9 ** 9 ** 9",
        "10 ** 101",
        "1 / 0",
        "1e308 * 10",
        "9" * 250,
    ],
)
def test_calculator_rejects_anything_but_safe_arithmetic(expr: str) -> None:
    with pytest.raises(ToolError):
        evaluate_expression(expr)


@settings(max_examples=200, deadline=None)
@given(st.text(max_size=60))
def test_calculator_only_ever_raises_tool_error(expr: str) -> None:
    # Any exception other than ToolError would be a bug (and a possible escape).
    with contextlib.suppress(ToolError):
        evaluate_expression(expr)


# -- registry --------------------------------------------------------------------------------


def _toolset(*names: str, case_input: dict[str, Any] | None = None) -> ToolRegistry:
    return build_toolset(list(names), case_input or {})


def test_registry_runs_valid_call_and_reports_it_valid() -> None:
    res = run(_toolset("calculator").call("calculator", {"expression": "6*7"}))
    assert res.ok and res.result == 42 and res.was_valid_call


def test_registry_unknown_tool_lists_alternatives() -> None:
    res = run(_toolset("calculator").call("rm_rf", {}))
    assert not res.ok and not res.was_valid_call
    assert "calculator" in (res.error or "")


@pytest.mark.parametrize(
    "args", [{}, {"expression": 5}, {"expression": "1", "extra": 1}, "not an object", None, [1]]
)
def test_registry_rejects_invalid_arguments(args: Any) -> None:
    res = run(_toolset("calculator").call("calculator", args))
    assert not res.ok and not res.was_valid_call


def test_registry_converts_tool_crash_and_timeout_into_errors() -> None:
    async def boom(_: dict[str, Any]) -> Any:
        raise RuntimeError("secret internal detail")

    async def slow(_: dict[str, Any]) -> Any:
        await asyncio.sleep(5)

    schema = {"type": "object", "properties": {}}
    reg = ToolRegistry(
        [
            Tool("boom", "d", schema, boom),
            Tool("slow", "d", schema, slow, timeout_s=0.05),
        ]
    )
    crashed = run(reg.call("boom", {}))
    assert "RuntimeError" in (crashed.error or "") and "secret" not in (crashed.error or "")
    assert "timed out" in (run(reg.call("slow", {})).error or "")


def test_registry_rejects_duplicate_names_and_unknown_toolset_names() -> None:
    t = Tool("x", "d", {"type": "object"}, lambda a: asyncio.sleep(0))
    with pytest.raises(ValueError, match="duplicate"):
        ToolRegistry([t, t])
    with pytest.raises(ValueError, match="unknown tool"):
        build_toolset(["nope"], {})


def test_observation_is_truncated() -> None:
    async def big(_: dict[str, Any]) -> Any:
        return "x" * 10_000

    reg = ToolRegistry([Tool("big", "d", {"type": "object"}, big)])
    obs = run(reg.call("big", {})).as_observation()
    assert len(obs) < 4200 and "truncated" in obs


# -- lookup_kb -------------------------------------------------------------------------------

DOCS = [
    {"id": "paris", "text": "Paris is the capital of France and sits on the Seine river."},
    {"id": "tokyo", "text": "Tokyo is the capital of Japan, a huge metropolis."},
    "Mount Everest is the tallest mountain above sea level.",
]


def test_lookup_kb_ranks_relevant_document_first() -> None:
    reg = _toolset("lookup_kb", case_input={"documents": DOCS})
    res = run(reg.call("lookup_kb", {"query": "capital of Japan"}))
    assert res.ok and res.result[0]["id"] == "tokyo"


def test_lookup_kb_no_match_and_empty_query() -> None:
    reg = _toolset("lookup_kb", case_input={"documents": DOCS})
    assert run(reg.call("lookup_kb", {"query": "quantum chromodynamics"})).result == (
        "no matching documents"
    )
    assert not run(reg.call("lookup_kb", {"query": "the of a"})).ok  # only stop words


def test_lookup_kb_is_deterministic() -> None:
    reg = _toolset("lookup_kb", case_input={"documents": DOCS})
    first = run(reg.call("lookup_kb", {"query": "capital"})).result
    assert all(run(reg.call("lookup_kb", {"query": "capital"})).result == first for _ in range(5))


# -- safe_http -------------------------------------------------------------------------------


async def public_resolver(host: str) -> list[str]:
    return ["93.184.216.34"]


def private_resolver_for(addr: str) -> Any:
    async def resolver(host: str) -> list[str]:
        return [addr]

    return resolver


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://en.wikipedia.org/x", "https"),
        ("https://127.0.0.1/x", "IP-address"),
        ("https://[::1]/x", "IP-address"),
        ("https://evil.example/x", "allowlist"),
        ("https://en.wikipedia.org.evil.example/x", "allowlist"),
        ("https://user:pw@en.wikipedia.org/x", "credentials"),
        ("file:///etc/passwd", "https"),
        ("ftp://en.wikipedia.org/x", "https"),
    ],
)
def test_check_url_blocks_unsafe_urls(url: str, message: str) -> None:
    with pytest.raises(ToolError, match=message):
        run(check_url(url, ["en.wikipedia.org"], public_resolver))


@pytest.mark.parametrize("addr", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1"])
def test_check_url_blocks_hosts_resolving_to_private_addresses(addr: str) -> None:
    with pytest.raises(ToolError, match="non-public"):
        run(
            check_url(
                "https://en.wikipedia.org/x", ["en.wikipedia.org"], private_resolver_for(addr)
            )
        )


def _client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_fetch_json_refuses_redirects_oversize_and_non_json() -> None:
    kw: dict[str, Any] = {"allowed_hosts": ["en.wikipedia.org"], "resolver": public_resolver}
    url = "https://en.wikipedia.org/x"

    def redirect(_: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://169.254.169.254/"})

    with pytest.raises(ToolError, match="redirect"):
        run(fetch_json(url, client=_client(redirect), **kw))

    def big(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"{" + b" " * 2000 + b"}")

    with pytest.raises(ToolError, match="too large"):
        run(fetch_json(url, client=_client(big), max_bytes=1000, **kw))

    def html(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>")

    with pytest.raises(ToolError, match="JSON"):
        run(fetch_json(url, client=_client(html), **kw))

    def missing(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    with pytest.raises(ToolError, match="not found"):
        run(fetch_json(url, client=_client(missing), **kw))


def test_wikipedia_summary_tool_end_to_end_with_mock() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, json={"title": "Python", "extract": "A language."})

    tool = make_wikipedia_summary(client=_client(handler), resolver=public_resolver)
    reg = ToolRegistry([tool])
    res = run(reg.call("wikipedia_summary", {"title": "Python (programming language)"}))

    assert res.ok and res.result == {"title": "Python", "extract": "A language."}
    assert seen["url"].startswith("https://en.wikipedia.org/api/rest_v1/page/summary/")
    assert "AgentScope" in seen["ua"] and "@" not in seen["ua"]  # generic UA, no personal email


def test_wikipedia_rejects_path_tricks() -> None:
    tool = make_wikipedia_summary(client=_client(lambda r: httpx.Response(200, json={})))
    res = run(ToolRegistry([tool]).call("wikipedia_summary", {"title": "../../etc/passwd"}))
    assert not res.ok


# -- cassettes -------------------------------------------------------------------------------


def _counting_tool(counter: list[int]) -> Tool:
    async def run_tool(args: dict[str, Any]) -> Any:
        counter.append(1)
        if args.get("fail"):
            raise ToolError("upstream said no")
        return {"echo": args["q"]}

    return Tool(
        "echo",
        "d",
        {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
        run_tool,
        deterministic=False,
    )


def test_record_then_replay_never_hits_the_network_again(tmp_path: Path) -> None:
    path = tmp_path / "c" / "case.json"
    calls: list[int] = []

    rec = ToolRegistry([_counting_tool(calls)], cassette=CassetteStore(path, CassetteMode.RECORD))
    assert run(rec.call("echo", {"q": "a"})).result == {"echo": "a"}
    assert len(calls) == 1 and path.exists()
    assert json.loads(path.read_text("utf-8"))["version"] == 1

    rep = ToolRegistry([_counting_tool(calls)], cassette=CassetteStore(path, CassetteMode.REPLAY))
    assert run(rep.call("echo", {"q": "a"})).result == {"echo": "a"}
    assert len(calls) == 1  # served from the cassette


def test_replay_miss_is_a_clear_error(tmp_path: Path) -> None:
    reg = ToolRegistry(
        [_counting_tool([])], cassette=CassetteStore(tmp_path / "x.json", CassetteMode.REPLAY)
    )
    res = run(reg.call("echo", {"q": "never recorded"}))
    assert not res.ok and "no recorded result" in (res.error or "")


def test_recorded_errors_are_replayed_as_errors(tmp_path: Path) -> None:
    path = tmp_path / "e.json"
    calls: list[int] = []
    rec = ToolRegistry([_counting_tool(calls)], cassette=CassetteStore(path, CassetteMode.RECORD))
    assert not run(rec.call("echo", {"q": "a", "fail": True})).ok

    rep = ToolRegistry([_counting_tool(calls)], cassette=CassetteStore(path, CassetteMode.REPLAY))
    res = run(rep.call("echo", {"q": "a", "fail": True}))
    assert res.error == "upstream said no" and len(calls) == 1


def test_live_mode_stores_nothing_and_deterministic_tools_skip_cassettes(tmp_path: Path) -> None:
    path = tmp_path / "live.json"
    calls: list[int] = []
    live = ToolRegistry([_counting_tool(calls)], cassette=CassetteStore(path, CassetteMode.LIVE))
    run(live.call("echo", {"q": "a"}))
    run(live.call("echo", {"q": "a"}))
    assert len(calls) == 2 and not path.exists()

    calc = build_toolset(
        ["calculator"], {}, cassette=CassetteStore(tmp_path / "d.json", CassetteMode.RECORD)
    )
    run(calc.call("calculator", {"expression": "1+1"}))
    assert not (tmp_path / "d.json").exists()  # deterministic: nothing to record


def test_cassette_key_is_stable_across_argument_order() -> None:
    assert call_key("t", {"a": 1, "b": 2}) == call_key("t", {"b": 2, "a": 1})
    assert call_key("t", {"a": 1}) != call_key("u", {"a": 1})


def test_corrupt_or_foreign_cassette_is_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"version": 99, "entries": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported"):
        CassetteStore(bad, CassetteMode.REPLAY)
    assert CassetteMiss  # exported for callers


# -- calculator functions --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("round(900.621, 2)", 900.62),
        ("round(2.5)", 2),
        ("round(1000.69 * (1 - 0.1), 2)", 900.62),
        ("abs(-4) + max(1, 2, 3)", 7),
        ("min(5, 2)", 2),
    ],
)
def test_calculator_supports_a_few_pure_numeric_functions(expr: str, expected: float) -> None:
    assert evaluate_expression(expr) == pytest.approx(expected)


@pytest.mark.parametrize(
    "expr",
    ["round(1, 2, 3)", "round(1.5, 99)", "round(1.5, 1.5)", "print(1)", "round(x)", "abs(1, y=2)",
     "round(1)(2)", "round()", "pow(2, 3)", "(lambda: 1)()", "round.__call__(1)"],
)  # fmt: skip
def test_calculator_functions_cannot_be_abused(expr: str) -> None:
    with pytest.raises(ToolError):
        evaluate_expression(expr)


def test_calculator_error_message_tells_the_model_what_is_allowed() -> None:
    with pytest.raises(ToolError, match=r"round\(x, n\)"):
        evaluate_expression("sqrt(4)")
