"""The built-in tools: calculator, lookup_kb (local documents), wikipedia_summary."""

from __future__ import annotations

import ast
import operator
import re
from collections.abc import Callable, Collection
from typing import Any
from urllib.parse import quote

import httpx

from agentscope.tools.base import Tool, ToolRegistry
from agentscope.tools.cassette import CassetteStore
from agentscope.tools.errors import ToolError
from agentscope.tools.safe_http import Resolver, _system_resolver, fetch_json

# -- calculator ------------------------------------------------------------------------------

_BINARY: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
MAX_EXPR_CHARS = 200
MAX_EXPONENT = 100
MAX_ABS_RESULT = 1e300


_FUNCTIONS: dict[str, Callable[..., Any]] = {"round": round, "abs": abs, "min": min, "max": max}
_ALLOWED_HINT = "numbers, + - * / // % ** ( ), and round(x, n), abs(x), min(a, b), max(a, b)"


def _eval_call(node: ast.Call) -> float | int:
    """Allow a few pure numeric functions. Names are looked up in a fixed table, never resolved."""
    if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS or node.keywords:
        raise ToolError(f"only {_ALLOWED_HINT} are allowed")
    name = node.func.id
    args = [_eval(a) for a in node.args]
    if not 1 <= len(args) <= (2 if name == "round" else 8):
        raise ToolError(f"wrong number of arguments for {name}()")
    if name == "round" and len(args) == 2:
        digits = args[1]
        if digits != int(digits) or not 0 <= digits <= 10:
            raise ToolError("round() digits must be a whole number from 0 to 10")
        args[1] = int(digits)
    try:
        return _FUNCTIONS[name](*args)  # type: ignore[no-any-return]
    except (TypeError, ValueError, OverflowError) as exc:
        raise ToolError(f"{name}() failed: {exc}") from exc


def _eval(node: ast.AST) -> float | int:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        if isinstance(node.value, bool):
            raise ToolError("booleans are not numbers")
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ToolError(f"exponent too large (max {MAX_EXPONENT})")
        try:
            value = _BINARY[type(node.op)](left, right)
        except ZeroDivisionError as exc:
            raise ToolError("division by zero") from exc
        except OverflowError as exc:
            raise ToolError("result too large") from exc
        if abs(value) > MAX_ABS_RESULT:
            raise ToolError("result too large")
        return value  # type: ignore[no-any-return]
    if isinstance(node, ast.Call):
        return _eval_call(node)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))  # type: ignore[no-any-return]
    raise ToolError(f"only {_ALLOWED_HINT} are allowed")


def evaluate_expression(expression: str) -> float | int:
    """Safely evaluate arithmetic. Never uses eval(); anything but arithmetic is rejected."""
    if len(expression) > MAX_EXPR_CHARS:
        raise ToolError(f"expression too long (max {MAX_EXPR_CHARS} characters)")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        raise ToolError("not a valid arithmetic expression") from exc
    return _eval(tree.body)


async def _calculator(args: dict[str, Any]) -> Any:
    value = evaluate_expression(args["expression"])
    return (
        int(value)
        if isinstance(value, float) and value.is_integer() and abs(value) < 1e15
        else value
    )


CALCULATOR = Tool(
    name="calculator",
    description=(
        "Evaluate an arithmetic expression exactly. Supports + - * / // % **, parentheses, "
        "round(x, n), abs, min and max. Use for any math."
    ),
    parameters={
        "type": "object",
        "properties": {"expression": {"type": "string"}},
        "required": ["expression"],
        "additionalProperties": False,
    },
    run=_calculator,
)

# -- lookup_kb -------------------------------------------------------------------------------

_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "to",
        "in",
        "on",
        "for",
        "and",
        "or",
        "is",
        "are",
        "was",
        "were",
        "be",
        "by",
        "with",
        "at",
        "as",
        "it",
        "this",
        "that",
    }  # fmt: skip
)


def _terms(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def _normalise_documents(raw: Any) -> list[dict[str, str]]:
    docs: list[dict[str, str]] = []
    for i, item in enumerate(raw or []):
        if isinstance(item, str):
            docs.append({"id": f"doc{i + 1}", "text": item})
        elif isinstance(item, dict) and isinstance(item.get("text"), str):
            docs.append({"id": str(item.get("id", f"doc{i + 1}")), "text": item["text"]})
    return docs


def make_lookup_kb(documents: Any) -> Tool:
    """A search tool over the documents supplied with the case. Deterministic and offline."""
    docs = _normalise_documents(documents)
    indexed = [(d, _terms(d["text"])) for d in docs]

    async def _lookup(args: dict[str, Any]) -> Any:
        query_terms = _terms(args["query"])
        if not query_terms:
            raise ToolError("query has no searchable words")
        top_k = int(args.get("top_k", 3))
        scored = sorted(
            ((len(query_terms & terms) / len(query_terms), d) for d, terms in indexed),
            key=lambda x: (-x[0], x[1]["id"]),
        )
        hits = [
            {"id": d["id"], "score": round(s, 3), "text": d["text"][:800]}
            for s, d in scored[:top_k]
            if s > 0
        ]
        return hits or "no matching documents"

    return Tool(
        name="lookup_kb",
        description=(
            f"Search the {len(docs)} provided knowledge-base documents by keywords. "
            "Returns the best matching passages."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 5},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        run=_lookup,
    )


# -- wikipedia_summary -----------------------------------------------------------------------

WIKIPEDIA_HOSTS = ("en.wikipedia.org",)


def make_wikipedia_summary(
    *, client: httpx.AsyncClient | None = None, resolver: Resolver = _system_resolver
) -> Tool:
    async def _summary(args: dict[str, Any]) -> Any:
        title = args["title"].strip().replace(" ", "_")
        if not title or "/" in title:
            raise ToolError("title must be a plain page title")
        data = await fetch_json(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title, safe='_')}",
            allowed_hosts=WIKIPEDIA_HOSTS,
            client=client,
            resolver=resolver,
        )
        if not isinstance(data, dict) or "extract" not in data:
            raise ToolError("unexpected response from Wikipedia")
        return {"title": data.get("title", title), "extract": str(data["extract"])[:1500]}

    return Tool(
        name="wikipedia_summary",
        description="Fetch the short summary of an English Wikipedia article by exact title.",
        parameters={
            "type": "object",
            "properties": {"title": {"type": "string", "minLength": 1, "maxLength": 200}},
            "required": ["title"],
            "additionalProperties": False,
        },
        run=_summary,
        deterministic=False,  # live network: recorded in cassettes for reproducible benchmarks
    )


# -- registry factory ------------------------------------------------------------------------

KNOWN_TOOLS = ("calculator", "lookup_kb", "wikipedia_summary")


def build_toolset(
    names: Collection[str],
    case_input: dict[str, Any],
    *,
    cassette: CassetteStore | None = None,
    http_client: httpx.AsyncClient | None = None,
    resolver: Resolver = _system_resolver,
) -> ToolRegistry:
    """Build the tools an agent is allowed to use for one case. Unknown names are an error."""
    unknown = sorted(set(names) - set(KNOWN_TOOLS))
    if unknown:
        raise ValueError(f"unknown tool(s): {', '.join(unknown)}. Known: {', '.join(KNOWN_TOOLS)}")
    tools: list[Tool] = []
    for name in names:
        if name == "calculator":
            tools.append(CALCULATOR)
        elif name == "lookup_kb":
            tools.append(make_lookup_kb(case_input.get("documents")))
        elif name == "wikipedia_summary":
            tools.append(make_wikipedia_summary(client=http_client, resolver=resolver))
    return ToolRegistry(tools, cassette=cassette)
