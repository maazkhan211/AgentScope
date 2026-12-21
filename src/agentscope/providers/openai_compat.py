"""Any OpenAI-compatible chat endpoint (Groq, Gemini, OpenRouter, ...).

Keys are read from the environment by the registry and never appear in error messages,
``repr`` output, traces or logs.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx

from agentscope.providers.base import ChatMessage, LLMResponse, ProviderError


class OpenAICompatProvider:
    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str | None,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.name = name
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._client = client

    def __repr__(self) -> str:  # never include the key
        return f"OpenAICompatProvider(name={self.name!r}, base_url={self._base_url!r})"

    async def chat(
        self,
        model: str,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        timeout_s: float = 60.0,
    ) -> LLMResponse:
        if not self._api_key:
            raise ProviderError(f"No API key configured for provider {self.name!r}")

        body: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        headers = {"Authorization": f"Bearer {self._api_key}"}
        url = f"{self._base_url}/chat/completions"

        try:
            if self._client is not None:
                resp = await self._client.post(url, json=body, headers=headers, timeout=timeout_s)
            else:
                async with httpx.AsyncClient() as client:
                    resp = await client.post(url, json=body, headers=headers, timeout=timeout_s)
        except httpx.TimeoutException as exc:
            raise ProviderError(f"{self.name} request timed out", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"{self.name} request failed: {type(exc).__name__}") from exc

        if resp.status_code == 429 or resp.status_code >= 500:
            raise ProviderError(
                f"{self.name} returned {resp.status_code} (rate limit or server error)",
                retryable=True,
            )
        if resp.status_code in (401, 403):
            raise ProviderError(f"{self.name} rejected the API key ({resp.status_code})")
        if resp.status_code >= 400:
            raise ProviderError(f"{self.name} rejected the request ({resp.status_code})")

        try:
            data = resp.json()
            text = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"Unexpected response shape from {self.name}") from exc

        usage = data.get("usage") or {}
        return LLMResponse(
            text=str(text or ""),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
        )
