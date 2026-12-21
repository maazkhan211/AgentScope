"""ReAct: the model alternates between choosing a tool and reading its result.

Uses a plain-JSON action protocol instead of native function calling, so it works with small
local models that have no tool-calling support.
"""

from __future__ import annotations

import json
from typing import Any

from agentscope.agents.base import AgentContext, AgentFailure
from agentscope.agents.parsing import UNTRUSTED_NOTICE, delimit_untrusted, extract_json_object
from agentscope.core.enums import FailureCategory
from agentscope.providers.base import ChatMessage

MAX_CONSECUTIVE_INVALID = 2
MAX_IDENTICAL_CALLS = 3

PROTOCOL = """You can use tools to help answer. Available tools:
{tools}

Reply with EXACTLY one JSON object and nothing else.
To use a tool:  {{"thought": "<short reason>", "action": "<tool name>", "args": {{...}}}}
To finish:      {{"final_answer": "<your answer>"}}

{untrusted}"""


class ReActAgent:
    def __init__(self, system_prompt: str, config: dict[str, Any] | None = None) -> None:
        config = config or {}
        self._system_prompt = system_prompt
        self._temperature = float(config.get("temperature", 0.0))
        self._max_tokens: int | None = config.get("max_tokens")

    async def run(self, ctx: AgentContext) -> str:
        question = ctx.case_input.get("prompt")
        if not isinstance(question, str):
            question = json.dumps(ctx.case_input, sort_keys=True, ensure_ascii=False)

        system = (
            self._system_prompt
            + "\n\n"
            + PROTOCOL.format(tools=ctx.tools.describe(), untrusted=UNTRUSTED_NOTICE)
        )
        messages = [ChatMessage("system", system), ChatMessage("user", question)]
        invalid_in_a_row = 0
        seen_calls: dict[str, int] = {}

        for i in range(1, ctx.limits.max_steps + 1):
            with ctx.trace.step(f"react_{i}"):
                resp = await ctx.llm(
                    messages,
                    name="reason",
                    temperature=self._temperature,
                    max_tokens=self._max_tokens,
                )
                reply = extract_json_object(resp.text)
                messages.append(ChatMessage("assistant", resp.text))

                action = reply.get("action") if reply else None
                if reply is not None and action is None and "final_answer" in reply:
                    return str(reply["final_answer"])

                if reply is None or not isinstance(action, str):
                    invalid_in_a_row += 1
                    if invalid_in_a_row >= MAX_CONSECUTIVE_INVALID:
                        raise AgentFailure(
                            FailureCategory.INVALID_JSON,
                            f"no valid action from the model {invalid_in_a_row} times in a row",
                        )
                    messages.append(
                        ChatMessage(
                            "user",
                            "Your reply was not a valid JSON object with an 'action' or "
                            "'final_answer'. Reply again with exactly one JSON object.",
                        )
                    )
                    continue
                invalid_in_a_row = 0

                args = reply.get("args", {})
                key = json.dumps([action, args], sort_keys=True, default=str)
                seen_calls[key] = seen_calls.get(key, 0) + 1
                if seen_calls[key] >= MAX_IDENTICAL_CALLS:
                    raise AgentFailure(
                        FailureCategory.LOOP_OR_STALL,
                        f"repeated the same call to {action!r} {seen_calls[key]} times",
                    )

                result = await ctx.call_tool(action, args)
                messages.append(
                    ChatMessage(
                        "user",
                        delimit_untrusted(action, result.as_observation())
                        + "\nContinue. Reply with one JSON object.",
                    )
                )

        raise AgentFailure(
            FailureCategory.LOOP_OR_STALL,
            f"no final answer within {ctx.limits.max_steps} steps",
        )
