"""The simplest strategy: one prompt in, one answer out."""

from __future__ import annotations

from typing import Any

from agentscope.agents.base import AgentContext
from agentscope.providers.base import ChatMessage


class DirectAgent:
    def __init__(self, system_prompt: str, config: dict[str, Any] | None = None) -> None:
        config = config or {}
        self._system_prompt = system_prompt
        self._temperature = float(config.get("temperature", 0.0))
        self._max_tokens: int | None = config.get("max_tokens")
        self._inline = bool(config.get("inline_documents", False))

    async def run(self, ctx: AgentContext) -> str:
        prompt = ctx.question(inline_documents=self._inline)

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
