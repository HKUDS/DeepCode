"""Pin the AI API (aiapi.network) provider template.

It shares the generic ``openai_compat`` gateway path with OpenRouter, Requesty
and Opper. These tests pin its endpoint and variable, that bare model ids reach
the wire, and that it never takes a model from a provider the user already had.
"""

from __future__ import annotations

import json

import httpx
import pytest
from openai import AsyncOpenAI

from core.config import DeepCodeConfig, make_llm_provider
from core.providers.model_compat import resolve_model_compat
from core.providers.registry import find_by_model, find_by_name

AIAPI = find_by_name("aiapi-network")


def test_registered_as_a_gateway() -> None:
    assert AIAPI is not None
    assert AIAPI.name == "aiapi_network"
    assert AIAPI.display_name == "AI API (aiapi.network)"
    assert AIAPI.backend == "openai_compat"
    assert AIAPI.is_gateway is True
    assert AIAPI.default_api_base == "https://api.aiapi.network/v1"
    assert AIAPI.env_key == "AIAPI_NETWORK_API_KEY"
    assert AIAPI.detect_by_key_prefix == ""
    assert AIAPI.resolve_endpoint_class(AIAPI.default_api_base) == "gateway"


@pytest.mark.parametrize(
    "model", ["deepseek-v4.1-flash", "aiapi-network/deepseek-v4.1-flash"]
)
def test_bare_id_reaches_the_wire_without_a_thinking_body(model: str) -> None:
    compat = resolve_model_compat(model_name=model, spec=AIAPI, reasoning_effort="none")
    assert compat.model_name == "deepseek-v4.1-flash"
    assert compat.reasoning_effort_wire == "none"
    assert compat.thinking_extra_body is None


@pytest.mark.parametrize("model", ["deepseek-v4.1-flash", "some-new-model"])
def test_does_not_win_automatic_choice(model: str) -> None:
    config = DeepCodeConfig.model_validate(
        {
            "providers": {
                "aiapiNetwork": {"apiKey": "test"},
                "deepseek": {"apiKey": "test"},
            }
        }
    )
    assert config.get_provider_name(model) == "deepseek"
    matched = find_by_model(model)
    assert matched is None or matched.name != "aiapi_network"


def test_is_used_when_it_is_the_only_key_or_named() -> None:
    only = DeepCodeConfig.model_validate(
        {"providers": {"aiapiNetwork": {"apiKey": "test"}}}
    )
    assert only.get_provider_name("deepseek-v4.1-flash") == "aiapi_network"
    both = DeepCodeConfig.model_validate(
        {
            "providers": {
                "aiapiNetwork": {"apiKey": "test"},
                "deepseek": {"apiKey": "test"},
            }
        }
    )
    assert (
        both.get_provider_name("aiapi-network/deepseek-v4.1-flash") == "aiapi_network"
    )


@pytest.mark.asyncio
async def test_request_carries_only_its_own_key(monkeypatch) -> None:
    """From the settings to the wire, with another account in the environment."""
    monkeypatch.delenv("AIAPI_NETWORK_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    monkeypatch.setenv("OPENAI_ORG_ID", "org-other")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "proj-other")
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", "x-other-secret: other")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "id": "1",
                "object": "chat.completion",
                "created": 0,
                "model": "deepseek-v4.1-flash",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ready"},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    monkeypatch.setattr(
        "core.providers.openai_compat.AsyncOpenAI",
        lambda **kwargs: AsyncOpenAI(
            **kwargs,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        ),
    )
    config = DeepCodeConfig.model_validate(
        {"providers": {"aiapiNetwork": {"apiKey": "aiapi-key"}}}
    )
    provider = make_llm_provider(
        config, provider_name="aiapi-network", model="deepseek-v4.1-flash"
    )
    reply = await provider.chat([{"role": "user", "content": "hi"}])
    await provider.aclose()

    assert reply.content == "ready"
    (request,) = seen
    assert str(request.url) == "https://api.aiapi.network/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer aiapi-key"
    assert json.loads(request.content)["model"] == "deepseek-v4.1-flash"
    for name in ("openai-organization", "openai-project", "x-other-secret"):
        assert name not in request.headers
