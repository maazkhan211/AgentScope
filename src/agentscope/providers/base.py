"""Provider interface shared by every LLM backend."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int


class ProviderError(Exception):
    """A provider call failed. ``retryable`` marks transient failures (rate limit, 5xx)."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class LLMProvider(Protocol):
    name: str

    async def chat(
        self,
        model: str,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        timeout_s: float = 60.0,
    ) -> LLMResponse:
        """Send a chat request. ``model`` is the provider-local name (no provider prefix)."""
        ...


async def chat_with_retries(
    provider: LLMProvider,
    model: str,
    messages: Sequence[ChatMessage],
    *,
    temperature: float = 0.0,
    max_tokens: int | None = None,
    timeout_s: float = 60.0,
    retries: int = 2,
    base_delay_s: float = 0.5,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> LLMResponse:
    """Call ``provider.chat``, retrying only transient errors with exponential backoff."""
    attempt = 0
    while True:
        try:
            return await provider.chat(
                model,
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout_s=timeout_s,
            )
        except ProviderError as exc:
            if not exc.retryable or attempt >= retries:
                raise
            await sleep(base_delay_s * (2**attempt))
            attempt += 1
