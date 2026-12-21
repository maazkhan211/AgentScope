from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from agentscope.providers import (
    ChatMessage,
    LLMResponse,
    OllamaProvider,
    OpenAICompatProvider,
    ProviderError,
    chat_with_retries,
    get_provider,
    is_local,
    split_model_id,
)

from .fakes import ScriptedProvider

MSGS = [ChatMessage("system", "be brief"), ChatMessage("user", "hi")]


def _client(handler: httpx.MockTransport | object) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler)  # type: ignore[arg-type]


def _mock(status: int, payload: object) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(status, json=payload))


# -- model id parsing ------------------------------------------------------------------------


def test_split_model_id() -> None:
    assert split_model_id("ollama/qwen2.5:3b") == ("ollama", "qwen2.5:3b")
    assert split_model_id("openrouter/meta-llama/x:free") == ("openrouter", "meta-llama/x:free")


@pytest.mark.parametrize("bad", ["", "ollama", "/x", "ollama/"])
def test_split_model_id_rejects_malformed(bad: str) -> None:
    with pytest.raises(ValueError):
        split_model_id(bad)


def test_is_local() -> None:
    assert is_local("ollama/x")
    assert not is_local("groq/x")


# -- Ollama ----------------------------------------------------------------------------------


def test_ollama_parses_response_and_sends_options() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        seen["path"] = request.url.path
        return httpx.Response(
            200,
            json={"message": {"content": "hello"}, "prompt_eval_count": 12, "eval_count": 3},
        )

    provider = OllamaProvider(client=_client(httpx.MockTransport(handler)))
    resp = asyncio.run(provider.chat("qwen2.5:3b", MSGS, temperature=0.2, max_tokens=50))

    assert resp == LLMResponse("hello", 12, 3)
    assert seen["path"] == "/api/chat"
    assert seen["stream"] is False
    assert seen["options"] == {"temperature": 0.2, "num_predict": 50}


@pytest.mark.parametrize(
    ("status", "retryable"), [(404, False), (400, False), (500, True), (503, True)]
)
def test_ollama_http_errors(status: int, retryable: bool) -> None:
    provider = OllamaProvider(client=_client(_mock(status, {"error": "x"})))
    with pytest.raises(ProviderError) as exc:
        asyncio.run(provider.chat("m", MSGS))
    assert exc.value.retryable is retryable


def test_ollama_not_running_gives_helpful_message() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    provider = OllamaProvider(client=_client(httpx.MockTransport(handler)))
    with pytest.raises(ProviderError, match="ollama serve"):
        asyncio.run(provider.chat("m", MSGS))


def test_ollama_bad_shape() -> None:
    provider = OllamaProvider(client=_client(_mock(200, {"unexpected": True})))
    with pytest.raises(ProviderError, match="Unexpected response"):
        asyncio.run(provider.chat("m", MSGS))


# -- OpenAI-compatible -----------------------------------------------------------------------


def test_openai_compat_parses_usage_and_sends_bearer() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["url"] = str(request.url)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "yo"}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 2},
            },
        )

    provider = OpenAICompatProvider(
        "groq",
        "https://example.test/v1/",
        "sk-secret",
        client=_client(httpx.MockTransport(handler)),
    )
    resp = asyncio.run(provider.chat("m", MSGS))

    assert resp == LLMResponse("yo", 7, 2)
    assert seen["auth"] == "Bearer sk-secret"
    assert seen["url"] == "https://example.test/v1/chat/completions"


def test_openai_compat_without_key_fails_before_any_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request should be made without a key")

    provider = OpenAICompatProvider(
        "groq", "https://example.test/v1", None, client=_client(httpx.MockTransport(handler))
    )
    with pytest.raises(ProviderError, match="No API key"):
        asyncio.run(provider.chat("m", MSGS))


@pytest.mark.parametrize(
    ("status", "retryable"), [(429, True), (500, True), (401, False), (400, False)]
)
def test_openai_compat_status_mapping(status: int, retryable: bool) -> None:
    provider = OpenAICompatProvider(
        "groq", "https://example.test/v1", "sk-secret", client=_client(_mock(status, {}))
    )
    with pytest.raises(ProviderError) as exc:
        asyncio.run(provider.chat("m", MSGS))
    assert exc.value.retryable is retryable


def test_api_key_never_leaks_into_repr_or_errors() -> None:
    provider = OpenAICompatProvider(
        "groq", "https://example.test/v1", "sk-secret", client=_client(_mock(401, {}))
    )
    assert "sk-secret" not in repr(provider)
    with pytest.raises(ProviderError) as exc:
        asyncio.run(provider.chat("m", MSGS))
    assert "sk-secret" not in str(exc.value)


# -- registry --------------------------------------------------------------------------------


def test_registry_reads_keys_from_given_env() -> None:
    p = get_provider("groq", env={"GROQ_API_KEY": "abc"})
    assert isinstance(p, OpenAICompatProvider)
    assert "abc" not in repr(p)
    assert isinstance(get_provider("ollama", env={}), OllamaProvider)


def test_registry_unknown_provider() -> None:
    with pytest.raises(ProviderError, match="Unknown provider"):
        get_provider("nope", env={})


# -- retries ---------------------------------------------------------------------------------


def test_retries_transient_errors_then_succeeds() -> None:
    provider = ScriptedProvider(
        [
            ProviderError("busy", retryable=True),
            ProviderError("busy", retryable=True),
            LLMResponse("ok", 1, 1),
        ]
    )
    sleeps: list[float] = []

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    resp = asyncio.run(chat_with_retries(provider, "m", MSGS, sleep=fake_sleep))
    assert resp.text == "ok"
    assert sleeps == [0.5, 1.0]  # exponential backoff


def test_retries_give_up_after_limit() -> None:
    provider = ScriptedProvider([ProviderError("busy", retryable=True)] * 5)

    async def no_sleep(_: float) -> None:
        return None

    with pytest.raises(ProviderError):
        asyncio.run(chat_with_retries(provider, "m", MSGS, retries=2, sleep=no_sleep))
    assert len(provider.calls) == 3  # first try + 2 retries


def test_non_retryable_errors_are_not_retried() -> None:
    provider = ScriptedProvider([ProviderError("bad key")])
    with pytest.raises(ProviderError):
        asyncio.run(chat_with_retries(provider, "m", MSGS))
    assert len(provider.calls) == 1
