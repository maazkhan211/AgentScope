"""Resolve model ids like ``ollama/qwen2.5:3b`` to a provider instance."""

from __future__ import annotations

import os
from collections.abc import Mapping

import httpx

from agentscope.providers.base import LLMProvider, ProviderError
from agentscope.providers.ollama import DEFAULT_OLLAMA_URL, OllamaProvider
from agentscope.providers.openai_compat import OpenAICompatProvider

# Hosted providers with free tiers. (base URL, environment variable holding the key)
# Free-tier terms change, so check each service before relying on it.
OPENAI_COMPAT_PROVIDERS: dict[str, tuple[str, str]] = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
}

LOCAL_PROVIDERS = frozenset({"ollama"})


def split_model_id(model_id: str) -> tuple[str, str]:
    """``'openrouter/meta-llama/x:free'`` -> ``('openrouter', 'meta-llama/x:free')``."""
    provider, sep, name = model_id.partition("/")
    if not sep or not provider or not name:
        raise ValueError(f"model id must look like '<provider>/<model>', got {model_id!r}")
    return provider, name


def is_local(model_id: str) -> bool:
    return split_model_id(model_id)[0] in LOCAL_PROVIDERS


def get_provider(
    provider_name: str,
    *,
    env: Mapping[str, str] | None = None,
    client: httpx.AsyncClient | None = None,
) -> LLMProvider:
    env = os.environ if env is None else env
    if provider_name == "ollama":
        return OllamaProvider(env.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL), client=client)
    if provider_name in OPENAI_COMPAT_PROVIDERS:
        base_url, key_var = OPENAI_COMPAT_PROVIDERS[provider_name]
        return OpenAICompatProvider(
            provider_name, base_url, env.get(key_var) or None, client=client
        )
    known = ", ".join(sorted({"ollama", *OPENAI_COMPAT_PROVIDERS}))
    raise ProviderError(f"Unknown provider {provider_name!r}. Known providers: {known}")
