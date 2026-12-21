"""The simplest strategy: one prompt in, one answer out."""

from __future__ import annotations

import json
from typing import Any

from agentscope.agents.base import AgentContext
from agentscope.providers.base import ChatMessage


class DirectAgent:
    def __init__(self, system_prompt: str, config: dict[str, Any] | None = None) -> None:
        config = config or {}
        self._system_prompt = system_prompt
        self._temperature = float(config.get("temperature", 0.0))
        self._max_tokens: int | None = config.get("max_tokens")

    async def run(self, ctx: AgentContext) -> str:
        prompt = ctx.case_input.get("prompt")
        if not isinstance(prompt, str):
            prompt = json.dumps(ctx.case_input, sort_keys=True, ensure_ascii=False)

        with ctx.trace.step("answer", input=ctx.case_input):
            resp = await ctx.llm(
                [
                    ChatMessage("system", self._system_prompt),
                    ChatMessage("user", prompt),
                ],
                temperature=self._temperature,
                max_tokens=self._max_tokens,
            )
        return resp.text
