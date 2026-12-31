from __future__ import annotations

import json

import httpx
import pytest
from openai import AsyncOpenAI

from core.config import ConnectionProfileConfig, DeepCodeConfig
from core.domain.execution_profile import ExecutionProfile, ExecutionSelection
from core.providers.anthropic import AnthropicProvider
from core.providers.base import LLMProvider
from core.providers.credentials import CredentialStore
from core.providers.openai_compat import OpenAICompatProvider
from core.providers.profiles import ConnectionResolver
from core.providers.protocol_config import ProviderCompat
from core.providers.registry import find_by_name

CHAT = {
    "id": "chat",
    "object": "chat.completion",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "OK"},
            "finish_reason": "stop",
        }
    ],
}
RESPONSE = {
    "id": "resp",
    "object": "response",
    "status": "completed",
    "output": [
        {
            "type": "message",
            "id": "message",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": "OK", "annotations": []}],
        }
    ],
}


def mock_sdk(monkeypatch, handler):
    def client(**kwargs):
        return AsyncOpenAI(
            **kwargs,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )

    monkeypatch.setattr("core.providers.openai_compat.AsyncOpenAI", client)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("protocol", "path", "model"),
    [
        ("openai_chat", "/v1/chat/completions", "gpt-5"),
        ("openai_responses", "/v1/responses", "plain-model"),
    ],
)
async def test_explicit_protocol_and_no_auth_use_the_selected_gateway(
    monkeypatch, protocol, path, model
):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=CHAT if protocol == "openai_chat" else RESPONSE)

    mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="https://gateway.example/v1",
        default_model=model,
        protocol=protocol,
        auth_mode="none",
        spec=find_by_name("custom"),
    )
    try:
        reply = await provider.chat([{"role": "user", "content": "hello"}])
        assert reply.content == "OK"
        assert [request.url.path for request in seen] == [path]
        assert "authorization" not in seen[0].headers
        if protocol == "openai_responses":
            assert "reasoning" not in json.loads(seen[0].content)
    finally:
        await provider._client.close()


@pytest.mark.asyncio
async def test_responses_preserves_image_detail(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    seen = []

    async def handler(request):
        seen.append(await request.json())
        return web.json_response(RESPONSE)

    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    application = web.Application()
    application.router.add_post("/v1/responses", handler)
    async with TestServer(application) as server:
        provider = OpenAICompatProvider(
            api_base=str(server.make_url("/v1/")),
            default_model="plain-model",
            protocol="openai_responses",
            auth_mode="none",
            spec=find_by_name("custom"),
        )
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Compare these images"},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "https://example.org/high.png",
                            "detail": "high",
                        },
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "https://example.org/low.png",
                            "detail": "low",
                        },
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": "https://example.org/default.png"},
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "https://example.org/unset.png",
                            "detail": None,
                        },
                    },
                ],
            }
        ]
        original = json.dumps(messages)
        try:
            assert (await provider.chat(messages)).content == "OK"
            assert seen[0]["input"][0]["content"] == [
                {"type": "input_text", "text": "Compare these images"},
                {
                    "type": "input_image",
                    "image_url": "https://example.org/high.png",
                    "detail": "high",
                },
                {
                    "type": "input_image",
                    "image_url": "https://example.org/low.png",
                    "detail": "low",
                },
                {
                    "type": "input_image",
                    "image_url": "https://example.org/default.png",
                    "detail": "auto",
                },
                {
                    "type": "input_image",
                    "image_url": "https://example.org/unset.png",
                    "detail": "auto",
                },
            ]
            assert json.dumps(messages) == original
        finally:
            await provider.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["auto", "openai_responses"])
async def test_only_legacy_auto_may_fallback(monkeypatch, protocol):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path.endswith("/responses"):
            return httpx.Response(
                404,
                json={
                    "error": {
                        "message": "Responses API is not supported",
                        "type": "invalid_request_error",
                    }
                },
            )
        return httpx.Response(200, json=CHAT)

    mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_key="test-key",
        api_base="https://api.openai.com/v1",
        default_model="gpt-5",
        protocol=protocol,
        spec=find_by_name("openai"),
    )
    try:
        reply = await provider.chat([{"role": "user", "content": "hello"}])
        assert paths == (
            ["/v1/responses", "/v1/chat/completions"]
            if protocol == "auto"
            else ["/v1/responses"]
        )
        assert (reply.finish_reason == "error") == (protocol == "openai_responses")
    finally:
        await provider._client.close()


def test_explicit_compat_overrides_wire_defaults_without_mutating_history():
    provider = object.__new__(OpenAICompatProvider)
    provider.default_model = "gpt-5"
    provider._spec = find_by_name("openai")
    provider.compat = ProviderCompat(
        token_limit_field="max_tokens",
        temperature=False,
        system_role="developer",
        reasoning_field="omit",
        reasoning_content="omit",
        tool_message_name=False,
        parallel_tool_calls=False,
    )
    history = [
        {"role": "system", "content": "instructions"},
        {
            "role": "assistant",
            "content": None,
            "reasoning_content": "private trace",
            "tool_calls": [
                {
                    "id": "call",
                    "type": "function",
                    "function": {"name": "read", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call", "name": "read", "content": "result"},
    ]
    original = json.dumps(history)
    body = provider._build_kwargs(
        history,
        [
            {
                "type": "function",
                "function": {"name": "read", "parameters": {"type": "object"}},
            }
        ],
        None,
        128,
        0.2,
        "high",
        None,
    )
    assert body["max_tokens"] == 128 and "max_completion_tokens" not in body
    assert "temperature" not in body and "reasoning_effort" not in body
    assert body["messages"][0]["role"] == "developer"
    assert "reasoning_content" not in body["messages"][1]
    assert "name" not in body["messages"][2]
    assert body["parallel_tool_calls"] is False
    assert json.dumps(history) == original


@pytest.mark.asyncio
async def test_frozen_route_live_rotation_and_revocation(monkeypatch, tmp_path):
    requests = []

    def handler(request):
        requests.append((request.url.host, request.headers.get("authorization")))
        return httpx.Response(200, json=CHAT)

    mock_sdk(monkeypatch, handler)
    credentials = CredentialStore(tmp_path / "credentials.json")
    credentials.set("route", "first-private-key")
    config = DeepCodeConfig.model_validate(
        {
            "providers": {
                "profiles": {
                    "route": {
                        "template": "custom",
                        "protocol": "openai_chat",
                        "apiBase": "https://old.example/v1",
                        "extraHeaders": {"X-Custom-Auth": "private-header"},
                        "compat": {"temperature": False},
                    }
                }
            }
        }
    )
    current = [config]
    resolver = ConnectionResolver(config, credentials, config_loader=lambda: current[0])
    profile = resolver.execution_profile(
        ExecutionSelection(connection_id="route", model_id="plain-model")
    )
    public = json.dumps(profile.to_dict())
    assert "private-header" not in public and "first-private-key" not in public
    revision = resolver.revisions.get(profile.provider_revision)
    assert revision["extraHeaders"]["X-Custom-Auth"] == "private-header"
    assert "first-private-key" not in json.dumps(revision)
    provider = resolver.build_provider(profile)
    try:
        changed = config.model_copy(deep=True)
        changed.providers.profiles["route"].api_base = "https://new.example/v1"
        changed.providers.profiles["route"].compat = ProviderCompat(temperature=True)
        current[0] = changed
        assert (
            await provider.chat([{"role": "user", "content": "hello"}])
        ).content == "OK"
        assert requests == [("old.example", "Bearer first-private-key")]
        current[0] = config
        credentials.set("route", "rotated-private-key")
        assert (
            await provider.chat([{"role": "user", "content": "hello"}])
        ).content == "OK"
        assert requests[-1] == ("old.example", "Bearer rotated-private-key")
        credentials.clear("route")
        revoked = await provider.chat_with_retry([{"role": "user", "content": "hello"}])
        assert revoked.finish_reason == "error"
        assert (
            revoked.error_kind == "configuration"
            and revoked.error_should_retry is False
        )
        assert len(requests) == 2
        assert ExecutionProfile.from_dict(profile.to_dict()) == profile
    finally:
        await provider._client.close()


def test_protocol_conflict_errors_do_not_echo_headers():
    with pytest.raises(ValueError) as error:
        ConnectionProfileConfig.model_validate(
            {
                "adapter": "anthropic",
                "protocol": "openai_chat",
                "extraHeaders": {"Authorization": "must-not-be-logged"},
            }
        )
    assert "must-not-be-logged" not in str(error.value)
    with pytest.raises(ValueError):
        ConnectionProfileConfig(
            protocol="openai_responses", compat={"tokenLimitField": "max_tokens"}
        )
    with pytest.raises(ValueError):
        ProviderCompat.model_validate({"arbitraryRequestOverride": {"messages": []}})


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["openai_chat", "openai_responses"])
async def test_partial_stream_is_not_retried_and_is_closed(monkeypatch, protocol):
    class BrokenStream(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            if protocol == "openai_chat":
                event = {
                    "id": "c",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"content": "partial"}}],
                }
                yield f"data: {json.dumps(event)}\n\n".encode()
            else:
                event = {
                    "type": "response.output_text.delta",
                    "delta": "partial",
                    "item_id": "m",
                    "output_index": 0,
                    "content_index": 0,
                    "sequence_number": 1,
                }
                yield f"event: response.output_text.delta\ndata: {json.dumps(event)}\n\n".encode()
            raise httpx.ReadError("connection lost after content")

        async def aclose(self):
            self.closed = True

    stream = BrokenStream()
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=stream
        )

    mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_key="test",
        api_base="https://gateway.example/v1",
        default_model="plain",
        protocol=protocol,
    )
    deltas = []

    async def delta(value):
        deltas.append(value)

    try:
        result = await provider.chat_stream_with_retry(
            [{"role": "user", "content": "hello"}], on_content_delta=delta
        )
        assert result.finish_reason == "error" and result.partial_output
        assert result.error_should_retry is False
        assert len(calls) == 1 and deltas == ["partial"] and stream.closed
    finally:
        await provider._client.close()


@pytest.mark.asyncio
async def test_a_chunk_with_both_ends_the_thinking_before_the_answer(monkeypatch):
    event = {
        "id": "c",
        "object": "chat.completion.chunk",
        "choices": [
            {
                "index": 0,
                "delta": {"content": "Yes", "reasoning_content": "sure."},
                "finish_reason": "stop",
            }
        ],
    }

    def handler(request):
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n".encode(),
        )

    mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_key="test", api_base="https://gateway.example/v1", default_model="plain"
    )
    heard = []

    async def hear(text, channel=None):
        heard.append(text)

    try:
        await provider.chat_stream(
            [{"role": "user", "content": "hello"}],
            on_content_delta=hear,
            on_reasoning_delta=hear,
        )
        assert heard == ["sure.", "Yes"]
    finally:
        await provider._client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 429, 500])
async def test_explicit_responses_errors_never_change_protocol(monkeypatch, status):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(
            status, json={"error": {"message": "gateway error", "type": "api_error"}}
        )

    mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_key="test",
        api_base="https://gateway.example/v1",
        protocol="openai_responses",
    )
    try:
        response = await provider.chat([{"role": "user", "content": "hello"}])
        assert response.error_status_code == status
        assert seen == ["/v1/responses"]
    finally:
        await provider._client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("temperature_override", [None, False])
async def test_anthropic_wire_keeps_selected_key_and_capability_overrides(
    monkeypatch, temperature_override
):
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from core.providers.anthropic import AnthropicProvider

    seen = []

    async def handler(request):
        seen.append(
            {
                "path": request.path,
                "headers": dict(request.headers),
                "body": await request.json(),
            }
        )
        return web.json_response(
            {
                "id": "msg",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-4-6",
                "content": [{"type": "text", "text": "OK"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
        )

    # Exercise the real wire, without coupling the test to the SDK's choice
    # of HTTP client implementation (Anthropic 1.x uses httpx2).
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "ambient-must-not-be-used")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    application = web.Application()
    application.router.add_post("/v1/messages", handler)
    async with TestServer(application) as server:
        provider = AnthropicProvider(
            api_key="selected-key",
            api_base=str(server.make_url("/")),
            default_model="claude-sonnet-4-6",
            compat=ProviderCompat(temperature=temperature_override),
        )
        provider.reasoning_supported = False
        provider.input_modalities = ("text",)
        provider.tool_calling = False
        try:
            assert (
                await provider.chat(
                    [{"role": "user", "content": "hello"}], reasoning_effort="high"
                )
            ).content == "OK"
            assert seen[0]["path"] == "/v1/messages"
            headers = {
                name.lower(): value for name, value in seen[0]["headers"].items()
            }
            assert (
                headers["x-api-key"] == "selected-key"
                and "authorization" not in headers
            )
            assert headers["anthropic-version"] == "2023-06-01"
            assert "thinking" not in seen[0]["body"]
            assert ("temperature" in seen[0]["body"]) == (
                temperature_override is not False
            )
            if temperature_override is None:
                assert seen[0]["body"]["temperature"] == 0.7
            response = await provider.chat_with_retry(
                [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": "data:image/png;base64,AA=="},
                            }
                        ],
                    }
                ]
            )
            assert response.finish_reason == "error" and len(seen) == 1
            assert response.error_kind == "capability"
            response = await provider.chat(
                [{"role": "user", "content": "hello"}],
                tools=[
                    {
                        "type": "function",
                        "function": {"name": "read", "parameters": {"type": "object"}},
                    }
                ],
            )
            assert response.finish_reason == "error" and len(seen) == 1
        finally:
            await provider.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("relay", [None, "Bearer relay-token"])
async def test_anthropic_key_header_survives_an_sdk_that_sends_bearer_keys(
    monkeypatch, relay
):
    import anthropic
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from core.providers.anthropic import AnthropicProvider

    class BearerKeyClient(anthropic.AsyncAnthropic):
        """Credential rules of Anthropic SDK 2.x, whichever SDK is installed."""

        def __init__(self, *, api_key=None, auth_token=None, **kwargs):
            if api_key is not None and auth_token is not None:
                raise ValueError("Pass at most one of `api_key=`, `auth_token=`")
            super().__init__(api_key=api_key, auth_token=auth_token, **kwargs)

        @property
        def auth_headers(self):
            return {"Authorization": f"Bearer {self.api_key}"}

    seen = []

    async def handler(request):
        seen.append(
            (request.headers.get("X-Api-Key"), request.headers.get("Authorization"))
        )
        return web.json_response(
            {
                "id": "msg",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-4-6",
                "content": [{"type": "text", "text": "OK"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
        )

    monkeypatch.setattr(anthropic, "AsyncAnthropic", BearerKeyClient)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    application = web.Application()
    application.router.add_post("/v1/messages", handler)
    async with TestServer(application) as server:
        provider = AnthropicProvider(
            api_key="first-key",
            api_base=str(server.make_url("/")),
            default_model="claude-sonnet-4-6",
            extra_headers={"Authorization": relay} if relay else None,
        )
        try:
            messages = [{"role": "user", "content": "hello"}]
            assert (await provider.chat(messages)).content == "OK"
            provider._set_runtime_credential("rotated-key")
            assert (await provider.chat(messages)).content == "OK"
        finally:
            await provider.aclose()
    assert seen == [("first-key", relay), ("rotated-key", relay)]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["openai", "anthropic"])
async def test_echoed_http_credentials_are_removed_before_error_projection(
    monkeypatch, kind
):
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from core.providers.anthropic import AnthropicProvider

    key = "private-api-key-for-error-check"
    header = "private-header-for-error-check"

    async def reject(_request):
        return web.json_response(
            {
                "type": "error",
                "error": {
                    "type": "authentication_error",
                    "message": f"Rejected {key} and {header}",
                    "code": key,
                },
            },
            status=401,
        )

    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    app = web.Application()
    app.router.add_post("/{tail:.*}", reject)
    async with TestServer(app) as server:
        options = {
            "api_key": key,
            "api_base": str(server.make_url("/")),
            "extra_headers": {"X-Custom-Auth": header},
            "default_model": "claude-sonnet-4-6",
        }
        provider = (
            AnthropicProvider(**options)
            if kind == "anthropic"
            else OpenAICompatProvider(**options, protocol="openai_chat")
        )
        try:
            result = await provider.chat([{"role": "user", "content": "hello"}])
            assert result.finish_reason == "error" and result.error_status_code == 401
            assert key not in repr(result) and header not in repr(result)
            assert "[redacted]" in result.content
        finally:
            await provider.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["openai_chat", "openai_responses"])
async def test_cancelling_an_active_sdk_stream_releases_the_response(
    monkeypatch, protocol
):
    import asyncio

    waiting = asyncio.Event()

    class Stream(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            if protocol == "openai_chat":
                event = {
                    "id": "c",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"content": "partial"}}],
                }
                yield f"data: {json.dumps(event)}\n\n".encode()
            else:
                event = {
                    "type": "response.output_text.delta",
                    "delta": "partial",
                    "item_id": "m",
                    "output_index": 0,
                    "content_index": 0,
                    "sequence_number": 1,
                }
                yield f"event: response.output_text.delta\ndata: {json.dumps(event)}\n\n".encode()
            waiting.set()
            await asyncio.Event().wait()

        async def aclose(self):
            self.closed = True

    stream = Stream()
    mock_sdk(
        monkeypatch,
        lambda request: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=stream
        ),
    )
    provider = OpenAICompatProvider(
        api_key="test", api_base="https://gateway.example/v1", protocol=protocol
    )
    task = asyncio.create_task(
        provider.chat_stream_with_retry([{"role": "user", "content": "hello"}])
    )
    try:
        await asyncio.wait_for(waiting.wait(), 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stream.closed
        assert not provider._client.is_closed()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["openai_chat", "openai_responses"])
@pytest.mark.parametrize(
    ("model", "override", "has_temperature"),
    [
        ("gpt-5", None, False),
        ("gpt-5-mini", None, False),
        ("gpt-5-nano", None, False),
        ("o3", None, False),
        ("o4-mini", None, False),
        ("gpt-5.1", None, True),
        ("gpt-5-chat-latest", None, True),
        ("gpt-4o", None, True),
        ("gpt-5-mini", True, True),
        ("gpt-5.1", False, False),
    ],
)
async def test_auto_reasoning_temperature_compatibility(
    monkeypatch, protocol, model, override, has_temperature
):
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=CHAT if protocol == "openai_chat" else RESPONSE)

    mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_key="test-key",
        api_base="https://api.openai.com/v1",
        default_model=model,
        protocol=protocol,
        spec=find_by_name("openai"),
        compat=ProviderCompat(temperature=override),
    )
    try:
        reply = await provider.chat([{"role": "user", "content": "hello"}])
        assert reply.content == "OK"
        assert len(bodies) == 1
        assert ("temperature" in bodies[0]) is has_temperature
    finally:
        await provider._client.close()


def _request_text(message):
    content = message["content"]
    if isinstance(content, str):
        return content
    return "\n".join(block.get("text", "") for block in content)


def test_cache_marked_gateway_request_keeps_every_user_message():
    # The runner places Turn context (a selected Skill) right before the user's
    # request, so the last two messages are both user messages. On a gateway
    # with prompt caching, messages[-2] becomes a cache_control block list, and
    # merging the two user messages must keep both of them.
    provider = object.__new__(OpenAICompatProvider)
    provider.default_model = "anthropic/claude-sonnet-4.5"
    provider._spec = find_by_name("openrouter")
    provider.compat = ProviderCompat()
    history = [
        {"role": "system", "content": "instructions"},
        {"role": "user", "content": "<skill>\nAlways add type hints.\n</skill>"},
        {"role": "user", "content": "Refactor utils.py"},
    ]

    body = provider._build_kwargs(history, None, None, 128, 0.2, None, None)

    users = [m for m in body["messages"] if m["role"] == "user"]
    assert len(users) == 1
    text = _request_text(users[0])
    assert "Always add type hints." in text
    assert "Refactor utils.py" in text
    assert users[0]["content"][0]["cache_control"] == {"type": "ephemeral"}


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("look at this", [{"type": "image_url", "image_url": {"url": "data:x"}}]),
        ([{"type": "text", "text": "look at this"}], "and this"),
    ],
)
def test_role_alternation_merges_block_content_instead_of_dropping(first, second):
    merged = OpenAICompatProvider._enforce_role_alternation(
        [
            {"role": "system", "content": "s"},
            {"role": "user", "content": first},
            {"role": "user", "content": second},
        ]
    )

    assert [m["role"] for m in merged] == ["system", "user"]
    content = merged[1]["content"]
    assert isinstance(content, list) and len(content) == 2
    assert content[0] == {"type": "text", "text": "look at this"}


@pytest.mark.parametrize("provider", [OpenAICompatProvider, AnthropicProvider])
@pytest.mark.parametrize(
    ("body", "said"),
    [
        ({"message": "model is loading", "type": "x"}, "model is loading"),
        ({"type": "error", "error": {"message": "Overloaded"}}, "Overloaded"),
        ({"error": "model not found"}, "model not found"),
        # A router says little itself; what the provider behind it said counts.
        (
            {
                "message": "Provider returned error",
                "metadata": {"raw": "maximum context length is 8192"},
            },
            "Provider returned error: maximum context length is 8192",
        ),
        ({"detail": "Not Found"}, "{'detail': 'Not Found'}"),
        ("plain text", "plain text"),
    ],
)
def test_a_provider_error_is_told_in_its_own_words(provider, body, said):
    error = RuntimeError("request failed")
    error.body = body
    assert provider._handle_error(error).content == f"Error: {said}"


def test_the_hint_about_a_local_server_hides_the_password_in_its_address():
    told = OpenAICompatProvider._handle_error(
        RuntimeError("Connection error."),
        spec=find_by_name("ollama"),
        api_base="http://bob:hunter2@127.0.0.1:9/v1",
    ).content
    assert "http://127.0.0.1:9/v1" in told
    assert "hunter2" not in told


def test_an_error_known_by_its_code_alone_is_still_retried():
    error = RuntimeError("request failed")
    error.body = {"message": "Provider returned error", "code": 502}
    assert LLMProvider._is_transient_response(OpenAICompatProvider._handle_error(error))


@pytest.mark.asyncio
async def test_stream_announces_tool_calls_while_the_response_is_open(monkeypatch):
    class ToolCallStream(httpx.AsyncByteStream):
        def __init__(self) -> None:
            self.closed = False

        async def __aiter__(self):
            events = [
                {
                    "id": "c",
                    "object": "chat.completion.chunk",
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "read",
                                            "arguments": '{"file_path":"a.txt"}',
                                        },
                                    }
                                ]
                            },
                        }
                    ],
                },
                {
                    "id": "c",
                    "object": "chat.completion.chunk",
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 1,
                                        "id": "call_2",
                                        "type": "function",
                                        "function": {
                                            "name": "glob",
                                            "arguments": '{"pattern":"*"}',
                                        },
                                    }
                                ]
                            },
                        }
                    ],
                },
                {
                    "id": "c",
                    "object": "chat.completion.chunk",
                    "choices": [
                        {"index": 0, "delta": {}, "finish_reason": "tool_calls"}
                    ],
                },
            ]
            for event in events:
                yield f"data: {json.dumps(event)}\n\n".encode()
            yield b"data: [DONE]\n\n"

        async def aclose(self) -> None:
            self.closed = True

    stream = ToolCallStream()
    mock_sdk(
        monkeypatch,
        lambda request: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=stream
        ),
    )
    provider = OpenAICompatProvider(
        api_key="test",
        api_base="https://gateway.example/v1",
        default_model="plain",
        protocol="openai_chat",
    )
    announced = []

    async def on_ready(call) -> None:
        announced.append((call.name, stream.closed))

    try:
        result = await provider.chat_stream_with_retry(
            [{"role": "user", "content": "hello"}],
            on_tool_call_ready=on_ready,
        )
        assert [name for name, _ in announced] == ["read", "glob"]
        # The first call is announced when the second index starts, while
        # the response is still streaming.
        assert announced[0] == ("read", False)
        assert [call.name for call in result.tool_calls] == ["read", "glob"]
        assert result.tool_calls[0].arguments == {"file_path": "a.txt"}
    finally:
        await provider._client.close()
