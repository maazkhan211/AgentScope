"""Test doubles."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

from agentscope.providers.base import ChatMessage, LLMResponse, ProviderError


class ScriptedProvider:
    """Returns scripted responses in order. An exception instance in the script is raised."""

    name = "fake"

    def __init__(
        self,
        script: Sequence[LLMResponse | ProviderError] = (),
        *,
        delay_s: float = 0.0,
    ) -> None:
        self._script = list(script)
        self._delay_s = delay_s
        self.calls: list[tuple[str, list[ChatMessage]]] = []
        self.in_flight = 0
        self.max_in_flight = 0

    async def chat(
        self,
        model: str,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        timeout_s: float = 60.0,
    ) -> LLMResponse:
        self.calls.append((model, list(messages)))
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self._delay_s:
                await asyncio.sleep(self._delay_s)
            item = self._script.pop(0) if self._script else LLMResponse("default", 10, 5)
            if isinstance(item, ProviderError):
                raise item
            return item
        finally:
            self.in_flight -= 1
