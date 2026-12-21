"""Ollama (local, free). Uses the native /api/chat endpoint for exact token counts."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx

from agentscope.providers.base import ChatMessage, LLMResponse, ProviderError

DEFAULT_OLLAMA_URL = "http://localhost:11434"


class OllamaProvider:
    name = "ollama"

    def __init__(
        self, base_url: str = DEFAULT_OLLAMA_URL, *, client: httpx.AsyncClient | None = None
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = client

    async def chat(
        self,
        model: str,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        timeout_s: float = 60.0,
    ) -> LLMResponse:
        options: dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            options["num_predict"] = max_tokens
        body = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "options": options,
        }
        url = f"{self._base_url}/api/chat"

        try:
            if self._client is not None:
                resp = await self._client.post(url, json=body, timeout=timeout_s)
            else:
                async with httpx.AsyncClient() as client:
                    resp = await client.post(url, json=body, timeout=timeout_s)
        except httpx.ConnectError as exc:
            raise ProviderError(
                f"Cannot reach Ollama at {self._base_url}. Is it running? (`ollama serve`)"
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderError("Ollama request timed out", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Ollama request failed: {type(exc).__name__}") from exc

        if resp.status_code == 404:
            raise ProviderError(f"Model {model!r} not found in Ollama. Try `ollama pull {model}`.")
        if resp.status_code >= 500:
            raise ProviderError(f"Ollama server error {resp.status_code}", retryable=True)
        if resp.status_code >= 400:
            raise ProviderError(f"Ollama rejected the request ({resp.status_code})")

        try:
            data = resp.json()
            text = data["message"]["content"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderError("Unexpected response shape from Ollama") from exc

        return LLMResponse(
            text=str(text),
            input_tokens=int(data.get("prompt_eval_count") or 0),
            output_tokens=int(data.get("eval_count") or 0),
        )
