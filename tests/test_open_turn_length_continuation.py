"""Tests for open-turn assistant prefill continuation on length cutoffs."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from openai import AsyncOpenAI

from core.agent_runtime.hook import AgentHook, AgentHookContext
from core.agent_runtime.runner import AgentRunner, AgentRunSpec
from core.agent_runtime.runtime import LENGTH_RECOVERY_PROMPT
from core.agent_runtime.tools.base import Tool, tool_parameters
from core.agent_runtime.tools.registry import ToolRegistry
from core.providers.anthropic import AnthropicProvider
from core.providers.openai_compat import OpenAICompatProvider
from core.providers.registry import find_by_name


def _mock_sdk(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    def client(**kwargs: Any) -> AsyncOpenAI:
        return AsyncOpenAI(
            **kwargs,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )

    monkeypatch.setattr("core.providers.openai_compat.AsyncOpenAI", client)


def _chat_completion(
    content: str | None,
    *,
    finish_reason: str = "stop",
    usage: dict[str, int] | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
    reasoning_content: str | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    if reasoning_content is not None:
        message["reasoning_content"] = reasoning_content
    payload: dict[str, Any] = {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": finish_reason,
            }
        ],
    }
    if usage is not None:
        payload["usage"] = usage
    return payload


def _sse_stream(
    deltas: list[str],
    *,
    finish_reason: str = "stop",
    usage: dict[str, int] | None = None,
) -> bytes:
    lines: list[str] = []
    for delta in deltas:
        chunk = {
            "id": "chatcmpl-stream",
            "object": "chat.completion.chunk",
            "choices": [
                {
                    "index": 0,
                    "delta": {"content": delta},
                    "finish_reason": None,
                }
            ],
        }
        lines.append(f"data: {json.dumps(chunk)}\n\n")
    terminal = {
        "id": "chatcmpl-stream",
        "object": "chat.completion.chunk",
        "choices": [
            {
                "index": 0,
                "delta": {},
                "finish_reason": finish_reason,
            }
        ],
    }
    lines.append(f"data: {json.dumps(terminal)}\n\n")
    if usage is not None:
        usage_chunk = {
            "id": "chatcmpl-stream",
            "object": "chat.completion.chunk",
            "choices": [],
            "usage": usage,
        }
        lines.append(f"data: {json.dumps(usage_chunk)}\n\n")
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


def _spec(model: str = "local-model", **overrides: Any) -> AgentRunSpec:
    defaults: dict[str, Any] = {
        "initial_messages": [
            {"role": "system", "content": "You are a helpful coding assistant."},
            {"role": "user", "content": "Write the function."},
        ],
        "tools": ToolRegistry(),
        "model": model,
        "max_iterations": 10,
        "max_tool_result_chars": 10_000,
    }
    defaults.update(overrides)
    return AgentRunSpec(**defaults)


class _RecordingStreamHook(AgentHook):
    def __init__(self) -> None:
        super().__init__()
        self.deltas: list[str] = []
        self.stream_ends: list[tuple[bool, str | None]] = []
        self.responses: list[tuple[int, dict[str, int]]] = []

    def wants_streaming(self) -> bool:
        return True

    async def on_stream(self, context: AgentHookContext, delta: str) -> None:
        self.deltas.append(delta)

    async def on_stream_end(self, context: AgentHookContext, *, resuming: bool) -> None:
        content = context.response.content if context.response is not None else None
        self.stream_ends.append((resuming, content))

    async def on_model_response(self, context: AgentHookContext) -> None:
        self.responses.append((context.response_ordinal, dict(context.usage)))


# ---------------------------------------------------------------------------
# Endpoint gating
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spec_name", "api_base"),
    [
        ("vllm", "http://localhost:8000/v1"),
        ("vllm", "http://127.0.0.1:8000/v1"),
        ("vllm", "https://vllm.my-cluster.example.com/v1"),
        ("custom", "http://localhost:8000/v1"),
        ("custom", "http://127.0.0.1:8080/v1"),
        ("custom", "http://[::1]:8000/v1"),
        ("custom", "http://10.0.1.5:8000/v1"),
        ("custom", "http://172.16.0.10:8000/v1"),
        ("custom", "http://172.31.255.1:8000/v1"),
        ("custom", "http://192.168.1.50:8080/v1"),
        ("custom", "http://[fd00::1]:8000/v1"),
        ("custom", "http://llama-server.local:8080/v1"),
        ("custom", "http://sglang.internal:30000/v1"),
        ("custom", "http://vllm:8000/v1"),
        ("custom", "http://host.docker.internal:8000/v1"),
        (None, "http://127.0.0.1:8000/v1"),
    ],
)
@pytest.mark.asyncio
async def test_eligible_local_and_self_hosted_endpoints_enable_open_turn(
    spec_name: str | None, api_base: str
) -> None:
    provider = OpenAICompatProvider(
        api_base=api_base,
        default_model="qwen-32b",
        spec=find_by_name(spec_name) if spec_name else None,
        auth_mode="none",
    )
    try:
        assert provider.supports_open_turn_continuation("qwen-32b") is True
    finally:
        await provider.aclose()


@pytest.mark.parametrize(
    ("spec_name", "api_base", "protocol"),
    [
        ("openai", None, "openai_chat"),
        ("openai", "https://api.openai.com/v1", "openai_chat"),
        ("openai", "https://api.openai.com/v1", "auto"),
        ("deepseek", "https://api.deepseek.com", "openai_chat"),
        ("openrouter", "https://openrouter.ai/api/v1", "openai_chat"),
        ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai/", "auto"),
        ("zhipu", "https://open.bigmodel.cn/api/paas/v4", "openai_chat"),
        ("dashscope", "https://dashscope.aliyuncs.com/compatible-mode/v1", "auto"),
        ("minimax", "https://api.minimax.io/v1", "openai_chat"),
        ("requesty", "https://router.requesty.ai/v1", "openai_chat"),
        ("opper", "https://api.opper.ai/v3/compat", "openai_chat"),
        ("forge", "https://api.forge.tensorblock.co/v1", "openai_chat"),
        (
            "bedrock",
            "https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1",
            "auto",
        ),
        ("ollama", "http://localhost:11434/v1", "openai_chat"),
        ("custom", "http://localhost:11434/v1", "openai_chat"),
        ("custom", "http://ollama:11434/v1", "openai_chat"),
        ("custom", "https://api.example.com/v1", "openai_chat"),
        ("custom", "https://localhost.example.com/v1", "openai_chat"),
        ("custom", "http://8.8.8.8:8000/v1", "openai_chat"),
        ("custom", "http://172.32.0.1:8000/v1", "openai_chat"),
        ("custom", "http://169.254.169.254/v1", "openai_chat"),
        ("custom", None, "openai_chat"),
        ("vllm", None, "openai_chat"),
        ("vllm", "https://api.openai.com/v1", "openai_chat"),
        ("vllm", "http://localhost:8000/v1", "openai_responses"),
        ("custom", "http://127.0.0.1:8000/v1", "openai_responses"),
    ],
)
@pytest.mark.asyncio
async def test_hosted_remote_ollama_and_responses_endpoints_disable_open_turn(
    spec_name: str, api_base: str | None, protocol: str
) -> None:
    provider = OpenAICompatProvider(
        api_key="test-key",
        api_base=api_base,
        default_model="gpt-5",
        spec=find_by_name(spec_name),
        protocol=protocol,
    )
    try:
        assert provider.supports_open_turn_continuation("gpt-5") is False
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_anthropic_provider_does_not_enable_open_turn() -> None:
    provider = AnthropicProvider(api_key="test-key", default_model="claude-sonnet-4-6")
    try:
        assert provider.supports_open_turn_continuation("claude-sonnet-4-6") is False
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_explicit_open_turn_opt_in_and_opt_out() -> None:
    opted_in = OpenAICompatProvider(
        api_base="https://self-hosted.example.com/v1",
        default_model="qwen-32b",
        spec=find_by_name("custom"),
        auth_mode="none",
        open_turn_continuation=True,
    )
    opted_out = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("vllm"),
        auth_mode="none",
        open_turn_continuation=False,
    )
    responses_opted_in = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("vllm"),
        protocol="openai_responses",
        auth_mode="none",
        open_turn_continuation=True,
    )
    try:
        assert opted_in.supports_open_turn_continuation("qwen-32b") is True
        assert opted_out.supports_open_turn_continuation("qwen-32b") is False
        assert responses_opted_in.supports_open_turn_continuation("qwen-32b") is False
    finally:
        await opted_in.aclose()
        await opted_out.aclose()
        await responses_opted_in.aclose()


# ---------------------------------------------------------------------------
# Wire protocol, whitespace preservation, consecutive cutoffs, and history
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_vllm_open_turn_continuation_preserves_whitespace_and_consolidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_payloads: list[dict[str, Any]] = []
    responses = [
        _chat_completion(
            "def add(a, b):\n\t",
            finish_reason="length",
            usage={"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60},
        ),
        _chat_completion(
            "total = a + b  \n\t",
            finish_reason="length",
            usage={"prompt_tokens": 60, "completion_tokens": 12, "total_tokens": 72},
        ),
        _chat_completion(
            "return total\n",
            finish_reason="stop",
            usage={"prompt_tokens": 72, "completion_tokens": 8, "total_tokens": 80},
        ),
        _chat_completion(
            "Follow-up normal reply.",
            finish_reason="stop",
            usage={"prompt_tokens": 90, "completion_tokens": 5, "total_tokens": 95},
        ),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content))
        return httpx.Response(200, json=responses[len(seen_payloads) - 1])

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("vllm"),
        auth_mode="none",
    )
    notes: list[tuple[str, str]] = []
    recorded_usage: list[tuple[int, dict[str, int]]] = []

    class _UsageHook(AgentHook):
        async def on_model_response(self, context: AgentHookContext) -> None:
            recorded_usage.append((context.response_ordinal, dict(context.usage)))

    try:
        result = await AgentRunner(provider).run(
            _spec(
                model="qwen-32b",
                hook=_UsageHook(),
                context_note_sink=lambda content, source: notes.append(
                    (source, content)
                ),
            )
        )

        expected = "def add(a, b):\n\ttotal = a + b  \n\treturn total\n"
        assert result.stop_reason == "completed"
        assert result.final_content == expected
        assert notes == []

        # Conversation history contains a single consolidated assistant message.
        assert [m["role"] for m in result.messages] == ["system", "user", "assistant"]
        assert result.messages[-1]["content"] == expected

        # Verify wire payloads across initial + two continuation calls.
        assert len(seen_payloads) == 3
        assert "continue_final_message" not in seen_payloads[0]
        assert "add_generation_prompt" not in seen_payloads[0]

        for idx, expected_prefix in (
            (1, "def add(a, b):\n\t"),
            (2, "def add(a, b):\n\ttotal = a + b  \n\t"),
        ):
            payload = seen_payloads[idx]
            assert payload["continue_final_message"] is True
            assert payload["add_generation_prompt"] is False
            assert [m["role"] for m in payload["messages"]] == [
                "system",
                "user",
                "assistant",
            ]
            assert payload["messages"][-1] == {
                "role": "assistant",
                "content": expected_prefix,
            }
            assert all(
                LENGTH_RECOVERY_PROMPT not in str(m.get("content", ""))
                for m in payload["messages"]
            )

        # Usage accounting matches DeepCode's per-call accumulation convention.
        assert recorded_usage == [
            (1, {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60}),
            (2, {"prompt_tokens": 60, "completion_tokens": 12, "total_tokens": 72}),
            (3, {"prompt_tokens": 72, "completion_tokens": 8, "total_tokens": 80}),
        ]
        assert result.usage == {
            "prompt_tokens": 182,
            "completion_tokens": 30,
            "total_tokens": 212,
        }

        # Subsequent normal request does not leak prefill flags.
        followup = await provider.chat(
            [*result.messages, {"role": "user", "content": "Thanks"}]
        )
        assert followup.content == "Follow-up normal reply."
        assert "continue_final_message" not in seen_payloads[3]
        assert "add_generation_prompt" not in seen_payloads[3]
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_open_turn_continuation_handles_empty_stop_after_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_payloads: list[dict[str, Any]] = []
    responses = [
        _chat_completion("Already complete.", finish_reason="length"),
        _chat_completion("", finish_reason="stop"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content))
        return httpx.Response(200, json=responses[len(seen_payloads) - 1])

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="http://localhost:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("custom"),
        auth_mode="none",
    )
    try:
        result = await AgentRunner(provider).run(_spec(model="qwen-32b"))
        assert result.stop_reason == "completed"
        assert result.final_content == "Already complete."
        assert len(seen_payloads) == 2
        assert [m["role"] for m in result.messages] == ["system", "user", "assistant"]
        assert result.messages[-1]["content"] == "Already complete."
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_open_turn_streaming_emits_single_consolidated_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_payloads: list[dict[str, Any]] = []
    stream_bodies = [
        _sse_stream(
            ["def f():\n", "    "],
            finish_reason="length",
            usage={"prompt_tokens": 40, "completion_tokens": 8, "total_tokens": 48},
        ),
        _sse_stream(
            ["return ", "42\n"],
            finish_reason="stop",
            usage={"prompt_tokens": 48, "completion_tokens": 6, "total_tokens": 54},
        ),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=stream_bodies[len(seen_payloads) - 1],
        )

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="http://192.168.1.20:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("custom"),
        auth_mode="none",
    )
    hook = _RecordingStreamHook()
    try:
        result = await AgentRunner(provider).run(_spec(model="qwen-32b", hook=hook))
        expected = "def f():\n    return 42\n"
        assert result.stop_reason == "completed"
        assert result.final_content == expected
        assert "".join(hook.deltas) == expected
        assert hook.stream_ends == [(False, expected)]
        assert seen_payloads[1]["stream"] is True
        assert seen_payloads[1]["continue_final_message"] is True
        assert seen_payloads[1]["add_generation_prompt"] is False
        assert seen_payloads[1]["messages"][-1] == {
            "role": "assistant",
            "content": "def f():\n    ",
        }
        assert result.usage == {
            "prompt_tokens": 88,
            "completion_tokens": 14,
            "total_tokens": 102,
        }
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_open_turn_respects_max_length_recoveries_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            json=_chat_completion(
                f"chunk{len(seen_payloads)} ",
                finish_reason="length",
            ),
        )

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("vllm"),
        auth_mode="none",
    )
    try:
        result = await AgentRunner(provider).run(_spec(model="qwen-32b"))
        # 1 initial call + 3 open-turn continuations = 4 calls total.
        assert len(seen_payloads) == 4
        assert result.stop_reason == "completed"
        assert result.final_content == "chunk1 chunk2 chunk3 chunk4 "
        assert [m["role"] for m in result.messages] == ["system", "user", "assistant"]
        assert result.messages[-1]["content"] == "chunk1 chunk2 chunk3 chunk4 "
    finally:
        await provider.aclose()


# ---------------------------------------------------------------------------
# Safe fallback on HTTP 400 / 422 and session-level disable
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "error_body"),
    [
        (
            400,
            {
                "error": {
                    "message": "Unknown parameter: continue_final_message",
                    "type": "invalid_request_error",
                }
            },
        ),
        (
            422,
            {
                "detail": [
                    {
                        "loc": ["body", "continue_final_message"],
                        "msg": "Extra inputs are not permitted",
                    }
                ]
            },
        ),
    ],
)
async def test_rejection_falls_back_to_user_nudge_and_disables_for_session(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    error_body: dict[str, Any],
) -> None:
    seen_payloads: list[dict[str, Any]] = []
    call_index = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_index
        call_index += 1
        seen_payloads.append(json.loads(request.content))
        if call_index == 1:
            return httpx.Response(
                200,
                json=_chat_completion("first half  ", finish_reason="length"),
            )
        if call_index == 2:
            return httpx.Response(status_code, json=error_body)
        if call_index == 3:
            return httpx.Response(
                200,
                json=_chat_completion("second half", finish_reason="stop"),
            )
        if call_index == 4:
            return httpx.Response(
                200,
                json=_chat_completion("turn two part 1", finish_reason="length"),
            )
        return httpx.Response(
            200,
            json=_chat_completion("turn two part 2", finish_reason="stop"),
        )

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("vllm"),
        auth_mode="none",
    )
    notes: list[tuple[str, str]] = []
    try:
        runner = AgentRunner(provider)
        first = await runner.run(
            _spec(
                model="qwen-32b",
                context_note_sink=lambda content, source: notes.append(
                    (source, content)
                ),
            )
        )

        assert first.stop_reason == "completed"
        assert first.final_content == "second half"
        assert len(seen_payloads) == 3
        # Call 2 attempted open-turn prefill and was rejected.
        assert seen_payloads[1]["continue_final_message"] is True
        assert seen_payloads[1]["add_generation_prompt"] is False
        # Call 3 immediately retried using the existing prompt-based nudge.
        assert "continue_final_message" not in seen_payloads[2]
        assert "add_generation_prompt" not in seen_payloads[2]
        assert seen_payloads[2]["messages"][-2] == {
            "role": "assistant",
            "content": "first half  ",
        }
        assert seen_payloads[2]["messages"][-1] == {
            "role": "user",
            "content": LENGTH_RECOVERY_PROMPT,
        }
        assert [source for source, _ in notes] == ["length_recovery"]
        # Session-level disable is now latched on the provider.
        assert provider.supports_open_turn_continuation("qwen-32b") is False

        # A second cutoff in the same session skips prefill and goes straight
        # to the prompt-based nudge.
        second = await runner.run(_spec(model="qwen-32b"))
        assert second.stop_reason == "completed"
        assert second.final_content == "turn two part 2"
        assert len(seen_payloads) == 5
        assert "continue_final_message" not in seen_payloads[4]
        assert "add_generation_prompt" not in seen_payloads[4]
        assert seen_payloads[4]["messages"][-1] == {
            "role": "user",
            "content": LENGTH_RECOVERY_PROMPT,
        }
    finally:
        await provider.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "error_body"),
    [
        (
            400,
            {
                "error": {
                    "message": "This model's maximum context length is 8192 tokens.",
                    "type": "invalid_request_error",
                    "code": "context_length_exceeded",
                }
            },
        ),
        (
            422,
            {
                "error": {
                    "message": "request (9000 tokens) exceeds the available context size (8192 tokens)",
                    "type": "exceed_context_size_error",
                }
            },
        ),
    ],
)
async def test_context_overflow_does_not_disable_open_turn_prefill(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    error_body: dict[str, Any],
) -> None:
    seen_payloads: list[dict[str, Any]] = []
    call_index = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_index
        call_index += 1
        seen_payloads.append(json.loads(request.content))
        if call_index == 1:
            return httpx.Response(
                200,
                json=_chat_completion(
                    "partial before overflow", finish_reason="length"
                ),
            )
        if call_index == 2:
            return httpx.Response(status_code, json=error_body)
        return httpx.Response(
            200,
            json=_chat_completion("recovered after pruning", finish_reason="stop"),
        )

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("vllm"),
        auth_mode="none",
    )
    try:
        result = await AgentRunner(provider).run(
            _spec(
                model="qwen-32b",
                initial_messages=[
                    {"role": "system", "content": "sys"},
                    {"role": "user", "content": "old context " * 20},
                    {"role": "assistant", "content": "old reply"},
                    {"role": "user", "content": "continue"},
                ],
                context_window_tokens=8_000,
            )
        )
        assert result.stop_reason == "completed"
        assert result.final_content == "recovered after pruning"
        assert len(seen_payloads) == 3
        assert seen_payloads[1]["continue_final_message"] is True
        # Context overflow must NOT disable open-turn continuation.
        assert provider.supports_open_turn_continuation("qwen-32b") is True
    finally:
        await provider.aclose()


# ---------------------------------------------------------------------------
# Exclusions: hosted providers, tool-call cutoffs, thinking-only cutoffs
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_hosted_provider_keeps_existing_prompt_nudge_and_never_sends_prefill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_payloads: list[dict[str, Any]] = []
    responses = [
        _chat_completion("partial hosted ", finish_reason="length"),
        _chat_completion("continued hosted", finish_reason="stop"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content))
        return httpx.Response(200, json=responses[len(seen_payloads) - 1])

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_key="sk-test",
        api_base="https://api.deepseek.com",
        default_model="deepseek-chat",
        spec=find_by_name("deepseek"),
        protocol="openai_chat",
    )
    try:
        result = await AgentRunner(provider).run(_spec(model="deepseek-chat"))
        assert result.stop_reason == "completed"
        assert result.final_content == "continued hosted"
        assert len(seen_payloads) == 2
        for payload in seen_payloads:
            assert "continue_final_message" not in payload
            assert "add_generation_prompt" not in payload
        assert seen_payloads[1]["messages"][-1] == {
            "role": "user",
            "content": LENGTH_RECOVERY_PROMPT,
        }
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_direct_hosted_call_ignores_continue_final_message_flag() -> None:
    provider = OpenAICompatProvider(
        api_key="sk-test",
        api_base="https://api.openai.com/v1",
        default_model="gpt-4o",
        spec=find_by_name("openai"),
        protocol="openai_chat",
    )
    try:
        kwargs = provider._build_kwargs(
            [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "partial"},
            ],
            None,
            "gpt-4o",
            128,
            0.2,
            None,
            None,
            continue_final_message=True,
        )
        assert "extra_body" not in kwargs
        assert [m["role"] for m in kwargs["messages"]] == ["system", "user"]
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_tool_call_cutoff_does_not_use_open_turn_prefill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_payloads: list[dict[str, Any]] = []
    responses = [
        _chat_completion(
            "Let me call a tool",
            finish_reason="length",
            tool_calls=[
                {
                    "id": "call_1234",
                    "type": "function",
                    "function": {"name": "echo", "arguments": '{"text": "cut'},
                }
            ],
        ),
        _chat_completion("Recovered via normal nudge.", finish_reason="stop"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content))
        return httpx.Response(200, json=responses[len(seen_payloads) - 1])

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("vllm"),
        auth_mode="none",
    )
    try:
        result = await AgentRunner(provider).run(_spec(model="qwen-32b"))
        assert result.stop_reason == "completed"
        assert len(seen_payloads) == 2
        for payload in seen_payloads:
            assert "continue_final_message" not in payload
            assert "add_generation_prompt" not in payload
        assert seen_payloads[1]["messages"][-1] == {
            "role": "user",
            "content": LENGTH_RECOVERY_PROMPT,
        }
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_thinking_only_cutoff_does_not_use_open_turn_prefill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_payloads: list[dict[str, Any]] = []
    responses = [
        _chat_completion(
            "   \n",
            finish_reason="length",
            reasoning_content="Long chain of thought cut off before answer.",
        ),
        _chat_completion("Actual visible answer.", finish_reason="stop"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content))
        return httpx.Response(200, json=responses[len(seen_payloads) - 1])

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("vllm"),
        auth_mode="none",
    )
    try:
        result = await AgentRunner(provider).run(_spec(model="qwen-32b"))
        assert result.stop_reason == "completed"
        assert result.final_content == "Actual visible answer."
        assert len(seen_payloads) == 2
        for payload in seen_payloads:
            assert "continue_final_message" not in payload
            assert "add_generation_prompt" not in payload
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_open_turn_does_not_mutate_existing_compat_or_extra_body() -> None:
    provider = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="kimi-k2.5",
        spec=find_by_name("vllm"),
        auth_mode="none",
    )
    try:
        prefill_kwargs = provider._build_kwargs(
            [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "partial  "},
            ],
            None,
            "kimi-k2.5",
            128,
            0.2,
            "high",
            None,
            continue_final_message=True,
        )
        assert prefill_kwargs["extra_body"]["continue_final_message"] is True
        assert prefill_kwargs["extra_body"]["add_generation_prompt"] is False
        assert prefill_kwargs["extra_body"]["thinking"] == {"type": "enabled"}
        assert prefill_kwargs["messages"][-1] == {
            "role": "assistant",
            "content": "partial  ",
        }
        assert "reasoning_content" not in prefill_kwargs["messages"][-1]

        normal_kwargs = provider._build_kwargs(
            [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "next"},
            ],
            None,
            "kimi-k2.5",
            128,
            0.2,
            "high",
            None,
        )
        assert "continue_final_message" not in normal_kwargs.get("extra_body", {})
        assert "add_generation_prompt" not in normal_kwargs.get("extra_body", {})
        assert normal_kwargs["extra_body"] == {"thinking": {"type": "enabled"}}
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_streaming_rejection_falls_back_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_payloads: list[dict[str, Any]] = []
    call_index = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_index
        call_index += 1
        seen_payloads.append(json.loads(request.content))
        if call_index == 1:
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=_sse_stream(["part one  "], finish_reason="length"),
            )
        if call_index == 2:
            return httpx.Response(
                422,
                json={"detail": "continue_final_message is not supported"},
            )
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_sse_stream(["part two"], finish_reason="stop"),
        )

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("vllm"),
        auth_mode="none",
    )
    hook = _RecordingStreamHook()
    try:
        result = await AgentRunner(provider).run(_spec(model="qwen-32b", hook=hook))
        assert result.stop_reason == "completed"
        assert result.final_content == "part two"
        assert len(seen_payloads) == 3
        assert seen_payloads[1]["continue_final_message"] is True
        assert "continue_final_message" not in seen_payloads[2]
        assert hook.stream_ends == [(True, "part one  "), (False, "part two")]
        assert provider.supports_open_turn_continuation("qwen-32b") is False
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_open_turn_preserves_reasoning_in_history_and_executes_trailing_tool_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @tool_parameters(
        {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        }
    )
    class _EchoTool(Tool):
        @property
        def name(self) -> str:
            return "echo"

        @property
        def description(self) -> str:
            return "Echo text."

        async def execute(self, **kwargs: Any) -> str:
            return f"echo:{kwargs['text']}"

    seen_payloads: list[dict[str, Any]] = []
    responses = [
        _chat_completion(
            "Checking ",
            finish_reason="length",
            reasoning_content="initial reasoning",
        ),
        _chat_completion(
            "now.",
            finish_reason="tool_calls",
            tool_calls=[
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "echo", "arguments": '{"text": "ok"}'},
                }
            ],
        ),
        _chat_completion("All done.", finish_reason="stop"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content))
        return httpx.Response(200, json=responses[len(seen_payloads) - 1])

    _mock_sdk(monkeypatch, handler)
    provider = OpenAICompatProvider(
        api_base="http://127.0.0.1:8000/v1",
        default_model="qwen-32b",
        spec=find_by_name("vllm"),
        auth_mode="none",
    )
    tools = ToolRegistry()
    tools.register(_EchoTool())
    try:
        result = await AgentRunner(provider).run(_spec(model="qwen-32b", tools=tools))
        assert result.stop_reason == "completed"
        assert result.final_content == "All done."
        assert result.tools_used == ["echo"]
        # Continuation request sent clean text prefix without reasoning_content.
        assert seen_payloads[1]["messages"][-1] == {
            "role": "assistant",
            "content": "Checking ",
        }
        # Consolidated assistant message in history keeps text, reasoning, and tool call.
        assistant_with_tool = next(
            m
            for m in result.messages
            if m.get("role") == "assistant" and m.get("tool_calls")
        )
        assert assistant_with_tool["content"] == "Checking now."
        assert assistant_with_tool["reasoning_content"] == "initial reasoning"
    finally:
        await provider.aclose()
