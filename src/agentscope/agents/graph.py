"""Workflow agent built on LangGraph: plan -> execute -> (replan once on total failure) -> answer.

    START -> plan --(no calls)--------------------> synthesize -> END
               |                                        ^
               +--(calls)--> execute --(some ok)--------+
                                |
                                +--(all failed, first time)--> plan

All model and tool calls go through the AgentContext, so the trace looks the same as for any
other strategy. LangGraph is an optional dependency (``pip install agentscope[graph]``).
"""

from __future__ import annotations

import json
from typing import Any, TypedDict

from agentscope.agents.base import AgentContext, AgentFailure
from agentscope.agents.parsing import UNTRUSTED_NOTICE, delimit_untrusted, extract_json_object
from agentscope.core.enums import FailureCategory
from agentscope.providers.base import ChatMessage

MAX_PLAN_ATTEMPTS = 2
MAX_CALLS_PER_PLAN = 4
MAX_REPLANS = 1

PLAN_PROTOCOL = """You decide which tools (if any) are needed to answer the question. Tools:
{tools}

Reply with EXACTLY one JSON object and nothing else:
{{"calls": [{{"tool": "<tool name>", "args": {{...}}}}]}}
Use an empty list if no tool is needed. At most {max_calls} calls."""


class GraphState(TypedDict):
    question: str
    calls: list[dict[str, Any]]
    observations: list[dict[str, Any]]
    replans: int
    answer: str


class GraphAgent:
    def __init__(self, system_prompt: str, config: dict[str, Any] | None = None) -> None:
        config = config or {}
        self._system_prompt = system_prompt
        self._temperature = float(config.get("temperature", 0.0))
        self._max_tokens: int | None = config.get("max_tokens")

    async def run(self, ctx: AgentContext) -> str:
        try:
            from langgraph.graph import END, START, StateGraph
        except ImportError as exc:  # pragma: no cover - exercised only without the extra
            raise RuntimeError(
                "the 'graph' strategy needs LangGraph: pip install 'agentscope[graph]'"
            ) from exc

        question = ctx.case_input.get("prompt")
        if not isinstance(question, str):
            question = json.dumps(ctx.case_input, sort_keys=True, ensure_ascii=False)

        async def plan(state: GraphState) -> dict[str, Any]:
            with ctx.trace.step("plan"):
                system = (
                    self._system_prompt
                    + "\n\n"
                    + PLAN_PROTOCOL.format(tools=ctx.tools.describe(), max_calls=MAX_CALLS_PER_PLAN)
                )
                user = state["question"]
                failed = [o for o in state["observations"] if not o["ok"]]
                if failed:
                    notes = "; ".join(f"{o['tool']}: {o['text']}" for o in failed)
                    user += f"\n\nYour previous tool calls failed ({notes}). Plan again."
                messages = [ChatMessage("system", system), ChatMessage("user", user)]

                for _ in range(MAX_PLAN_ATTEMPTS):
                    resp = await ctx.llm(
                        messages,
                        name="plan",
                        temperature=self._temperature,
                        max_tokens=self._max_tokens,
                    )
                    parsed = extract_json_object(resp.text)
                    calls = parsed.get("calls") if parsed else None
                    if isinstance(calls, list) and all(
                        isinstance(c, dict) and isinstance(c.get("tool"), str) for c in calls
                    ):
                        return {"calls": calls[:MAX_CALLS_PER_PLAN]}
                    messages += [
                        ChatMessage("assistant", resp.text),
                        ChatMessage(
                            "user",
                            'Invalid. Reply with one JSON object: {"calls": [...]}',
                        ),
                    ]
                raise AgentFailure(
                    FailureCategory.INVALID_JSON,
                    f"planner returned no valid plan after {MAX_PLAN_ATTEMPTS} attempts",
                )

        async def execute(state: GraphState) -> dict[str, Any]:
            observations: list[dict[str, Any]] = []
            with ctx.trace.step("execute"):
                for call in state["calls"]:
                    result = await ctx.call_tool(call["tool"], call.get("args", {}))
                    observations.append(
                        {
                            "tool": call["tool"],
                            "ok": result.ok,
                            "text": result.as_observation(),
                        }
                    )
            return {"observations": observations, "replans": state["replans"]}

        async def synthesize(state: GraphState) -> dict[str, Any]:
            with ctx.trace.step("synthesize"):
                evidence = "\n".join(
                    delimit_untrusted(o["tool"], o["text"]) for o in state["observations"]
                )
                system = f"{self._system_prompt}\n\n{UNTRUSTED_NOTICE}"
                user = state["question"]
                if evidence:
                    user += f"\n\nEvidence gathered with tools:\n{evidence}"
                resp = await ctx.llm(
                    [ChatMessage("system", system), ChatMessage("user", user)],
                    name="answer",
                    temperature=self._temperature,
                    max_tokens=self._max_tokens,
                )
            return {"answer": resp.text}

        def after_plan(state: GraphState) -> str:
            return "execute" if state["calls"] else "synthesize"

        def after_execute(state: GraphState) -> str:
            all_failed = bool(state["observations"]) and not any(
                o["ok"] for o in state["observations"]
            )
            return "plan" if all_failed and state["replans"] < MAX_REPLANS else "synthesize"

        async def bump_replans(state: GraphState) -> dict[str, Any]:
            return {"replans": state["replans"] + 1}

        graph = StateGraph(GraphState)
        graph.add_node("plan", plan)
        graph.add_node("execute", execute)
        graph.add_node("synthesize", synthesize)
        graph.add_node("count_replan", bump_replans)
        graph.add_edge(START, "plan")
        graph.add_conditional_edges(
            "plan", after_plan, {"execute": "execute", "synthesize": "synthesize"}
        )
        graph.add_conditional_edges(
            "execute",
            lambda s: "count_replan" if after_execute(s) == "plan" else "synthesize",
            {"count_replan": "count_replan", "synthesize": "synthesize"},
        )
        graph.add_edge("count_replan", "plan")
        graph.add_edge("synthesize", END)

        final = await graph.compile().ainvoke(
            {"question": question, "calls": [], "observations": [], "replans": 0, "answer": ""}
        )
        return str(final["answer"])
