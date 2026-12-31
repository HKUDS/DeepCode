from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from core.providers.anthropic import AnthropicProvider
from core.providers.openai_compat import OpenAICompatProvider
from core.providers.openai_responses import parse_response_output
from core.providers.protocol_config import ProviderCompat
from core.providers.reasoning import (
    ANTHROPIC_THINKING_BLOCKS,
    OPENAI_RESPONSE_REASONING_ITEMS,
    OPENROUTER_REASONING_DETAILS,
)
from core.providers.registry import find_by_name
from core.reasoning import ReasoningChannel


def _openai_compatible_provider(
    provider_name: str, default_model: str
) -> OpenAICompatProvider:
    spec = find_by_name(provider_name)
    assert spec is not None
    provider = object.__new__(OpenAICompatProvider)
    provider.api_key = None
    provider.extra_headers = {}
    provider.default_model = default_model
    provider._spec = spec
    provider.protocol = "auto"
    provider.compat = ProviderCompat()
    provider._effective_base = spec.default_api_base or None
    provider._responses_failures = {}
    provider._responses_tripped_at = {}
    return provider


def _openrouter_provider() -> OpenAICompatProvider:
    return _openai_compatible_provider("openrouter", "moonshotai/kimi-k3")


def _openai_provider() -> OpenAICompatProvider:
    return _openai_compatible_provider("openai", "gpt-5.4")


def _anthropic_provider() -> AnthropicProvider:
    # Request shaping and parsing are pure.  The Anthropic SDK is optional in
    # the default development environment, so these tests do not construct a
    # network client.
    provider = object.__new__(AnthropicProvider)
    provider.api_key = None
    provider.default_model = "claude-opus-4-6"
    provider.extra_headers = {}
    provider.compat = ProviderCompat()
    return provider


def test_openrouter_uses_unified_reasoning_request() -> None:
    provider = _openrouter_provider()

    kwargs = provider._build_kwargs(
        [{"role": "user", "content": "hello"}],
        None,
        "moonshotai/kimi-k3",
        1024,
        0.1,
        "high",
        None,
    )

    assert "reasoning_effort" not in kwargs
    assert kwargs["extra_body"]["reasoning"] == {"effort": "high"}


def test_openrouter_off_is_explicit_and_provider_state_round_trips() -> None:
    provider = _openrouter_provider()
    details = [{"type": "reasoning.encrypted", "data": "opaque", "id": "r1"}]

    kwargs = provider._build_kwargs(
        [
            {
                "role": "assistant",
                "content": "answer",
                "provider_state": {OPENROUTER_REASONING_DETAILS: details},
            },
            {"role": "user", "content": "continue"},
        ],
        None,
        "moonshotai/kimi-k3",
        1024,
        0.1,
        "none",
        None,
    )

    assert kwargs["extra_body"]["reasoning"] == {"enabled": False}
    assistant = next(msg for msg in kwargs["messages"] if msg["role"] == "assistant")
    assert assistant["reasoning_details"] == details
    assert "provider_state" not in assistant


def test_openrouter_provider_trace_stays_separate_from_visible_content() -> None:
    provider = _openrouter_provider()
    details = [{"type": "reasoning.text", "text": "private chain", "id": "r1"}]

    response = provider._parse(
        {
            "choices": [
                {
                    "message": {
                        "content": None,
                        "reasoning": "private chain",
                        "reasoning_details": details,
                    },
                    "finish_reason": "stop",
                }
            ]
        }
    )

    assert response.content is None
    assert response.reasoning_content == "private chain"
    assert response.reasoning_summary is None
    assert response.provider_state == {OPENROUTER_REASONING_DETAILS: details}


@pytest.mark.asyncio
async def test_openrouter_stream_reasoning_is_typed_without_model_checks() -> None:
    observed: list[tuple[str, ReasoningChannel]] = []

    async def on_reasoning(delta: str, channel: ReasoningChannel) -> None:
        observed.append((delta, channel))

    await OpenAICompatProvider._emit_stream_reasoning(
        {
            "reasoning_details": [
                {"type": "reasoning.summary", "summary": "Checked inputs."},
                {"type": "reasoning.text", "text": "provider trace"},
            ]
        },
        on_reasoning,
    )

    assert observed == [
        ("Checked inputs.", ReasoningChannel.SUMMARY),
        ("provider trace", ReasoningChannel.PROVIDER_TRACE),
    ]


def test_openrouter_only_projects_provider_designated_summary() -> None:
    provider = _openrouter_provider()

    response = provider._parse(
        {
            "choices": [
                {
                    "message": {
                        "content": "answer",
                        "reasoning_details": [
                            {"type": "reasoning.text", "text": "private"},
                            {
                                "type": "reasoning.summary",
                                "summary": "Checked inputs.",
                            },
                        ],
                    }
                }
            ]
        }
    )

    assert response.content == "answer"
    assert response.reasoning_summary == "Checked inputs."


def test_openai_responses_requests_summary_and_replays_opaque_item() -> None:
    provider = _openai_provider()
    item = {
        "type": "reasoning",
        "id": "rs_1",
        "summary": [],
        "encrypted_content": "opaque",
    }

    body = provider._build_responses_body(
        [
            {
                "role": "assistant",
                "content": "answer",
                "provider_state": {OPENAI_RESPONSE_REASONING_ITEMS: [item]},
            },
            {"role": "user", "content": "continue"},
        ],
        None,
        "gpt-5.4",
        1024,
        0.1,
        "high",
        None,
    )

    assert body["reasoning"] == {"summary": "auto", "effort": "high"}
    assert body["include"] == ["reasoning.encrypted_content"]
    assert item in body["input"]


def test_openai_responses_parser_separates_summary_and_state() -> None:
    item = {
        "type": "reasoning",
        "id": "rs_1",
        "summary": [{"type": "summary_text", "text": "Checked the constraints."}],
        "encrypted_content": "opaque",
    }

    response = parse_response_output(
        {
            "status": "completed",
            "output": [
                item,
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": "answer"}],
                },
            ],
        }
    )

    assert response.content == "answer"
    assert response.reasoning_summary == "Checked the constraints."
    assert response.provider_state == {OPENAI_RESPONSE_REASONING_ITEMS: [item]}


def test_anthropic_modern_reasoning_uses_adaptive_summary_contract() -> None:
    provider = _anthropic_provider()

    kwargs = provider._build_kwargs(
        [{"role": "user", "content": "hello"}],
        None,
        "claude-opus-4-6",
        4096,
        0.1,
        "high",
        None,
        supports_caching=False,
    )

    assert kwargs["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert kwargs["output_config"] == {"effort": "high"}
    assert "temperature" not in kwargs


def test_anthropic_none_disables_thinking() -> None:
    provider = _anthropic_provider()

    kwargs = provider._build_kwargs(
        [{"role": "user", "content": "hello"}],
        None,
        "claude-opus-4-6",
        4096,
        0.1,
        "none",
        None,
        supports_caching=False,
    )

    assert "thinking" not in kwargs
    assert kwargs["extra_body"]["temperature"] == 0.1


def test_anthropic_summary_is_safe_while_signed_block_is_replayable() -> None:
    block = SimpleNamespace(type="thinking", thinking="Safe summary", signature="sig")
    response = AnthropicProvider._parse_response(
        SimpleNamespace(
            content=[block, SimpleNamespace(type="text", text="answer")],
            stop_reason="end_turn",
            usage=None,
        ),
        expose_reasoning_summary=True,
    )

    expected = [{"type": "thinking", "thinking": "Safe summary", "signature": "sig"}]
    assert response.reasoning_summary == "Safe summary"
    assert response.provider_state == {ANTHROPIC_THINKING_BLOCKS: expected}
    assert (
        AnthropicProvider._assistant_blocks(
            {
                "content": "answer",
                "provider_state": response.provider_state,
            }
        )[0]
        == expected[0]
    )


def test_anthropic_redacted_thinking_is_replayed_before_tool_use() -> None:
    provider = _anthropic_provider()
    response = AnthropicProvider._parse_response(
        SimpleNamespace(
            content=[
                SimpleNamespace(type="redacted_thinking", data="encrypted-1"),
                SimpleNamespace(type="thinking", thinking="Plan", signature="sig"),
                SimpleNamespace(
                    type="tool_use",
                    id="toolu_1",
                    name="read_file",
                    input={"path": "a.py"},
                ),
            ],
            stop_reason="tool_use",
            usage=None,
        ),
        expose_reasoning_summary=True,
    )

    expected = [
        {"type": "redacted_thinking", "data": "encrypted-1"},
        {"type": "thinking", "thinking": "Plan", "signature": "sig"},
    ]
    assert response.provider_state == {ANTHROPIC_THINKING_BLOCKS: expected}
    assert response.reasoning_summary == "Plan"

    kwargs = provider._build_kwargs(
        [
            {"role": "user", "content": "fix a.py"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [tc.to_openai_tool_call() for tc in response.tool_calls],
                "provider_state": response.provider_state,
            },
            {"role": "tool", "tool_call_id": "toolu_1", "content": "print(1)"},
        ],
        [{"type": "function", "function": {"name": "read_file"}}],
        "claude-opus-4-6",
        4096,
        0.1,
        "high",
        None,
        supports_caching=False,
    )

    assistant = kwargs["messages"][1]["content"]
    assert assistant[:2] == expected
    assert assistant[2]["type"] == "tool_use"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("model", "expected_channel"),
    [
        ("claude-opus-4-6", ReasoningChannel.SUMMARY),
        ("claude-sonnet-4-20250514", ReasoningChannel.PROVIDER_TRACE),
    ],
)
async def test_anthropic_reasoning_events_keep_stream_alive_without_becoming_text(
    monkeypatch: pytest.MonkeyPatch,
    model: str,
    expected_channel: ReasoningChannel,
) -> None:
    provider = _anthropic_provider()
    provider.default_model = model
    visible_deltas: list[str] = []
    reasoning_deltas: list[tuple[str, ReasoningChannel]] = []
    events = [
        {"delta": {"type": "thinking_delta", "thinking": "private-1"}},
        {"delta": {"type": "thinking_delta", "thinking": "private-2"}},
        {"delta": {"type": "text_delta", "text": "visible"}},
    ]

    class FakeStream:
        def __init__(self) -> None:
            self._events = iter(events)

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        def __aiter__(self):
            return self

        async def __anext__(self):
            try:
                event = next(self._events)
            except StopIteration as exc:
                raise StopAsyncIteration from exc
            await asyncio.sleep(0.04)
            return event

        async def get_final_message(self):
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text="visible")],
                stop_reason="end_turn",
                usage=None,
            )

    class FakeMessages:
        def stream(self, **kwargs):
            return FakeStream()

    provider._client = SimpleNamespace(messages=FakeMessages())
    provider._build_kwargs = lambda *args, **kwargs: {}
    provider._emit_observability = lambda **kwargs: None
    # Three events span 120 ms, above the 80 ms idle limit, while each
    # 40 ms gap leaves real scheduler margin on loaded/containerized hosts.
    monkeypatch.setenv("DEEPCODE_STREAM_IDLE_TIMEOUT_S", "0.08")

    async def on_content(delta: str) -> None:
        visible_deltas.append(delta)

    async def on_reasoning(delta: str, channel: ReasoningChannel) -> None:
        reasoning_deltas.append((delta, channel))

    response = await provider.chat_stream(
        [{"role": "user", "content": "hello"}],
        reasoning_effort="high",
        on_content_delta=on_content,
        on_reasoning_delta=on_reasoning,
    )

    assert response.finish_reason == "stop"
    assert response.content == "visible"
    assert visible_deltas == ["visible"]
    assert reasoning_deltas == [
        ("private-1", expected_channel),
        ("private-2", expected_channel),
    ]


@pytest.mark.parametrize("compound_ids", [False, True])
def test_responses_parallel_tool_calls_preserve_distinct_identities(compound_ids):
    provider = _openai_provider()
    ids = [f"call_{i}|fc_{i}" if compound_ids else f"call_{i}" for i in range(2)]
    messages = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": identifier,
                    "type": "function",
                    "function": {"name": "probe", "arguments": "{}"},
                }
                for identifier in ids
            ],
        }
    ] + [
        {"role": "tool", "tool_call_id": identifier, "content": "ok"}
        for identifier in ids
    ]
    body = provider._build_responses_body(
        messages, None, "gpt-5.4", 1024, 0.1, None, None
    )
    calls = [item for item in body["input"] if item["type"] == "function_call"]
    outputs = [item for item in body["input"] if item["type"] == "function_call_output"]
    assert [item["call_id"] for item in calls] == ["call_0", "call_1"]
    assert [item["call_id"] for item in outputs] == ["call_0", "call_1"]
    assert len({item["id"] for item in calls}) == 2
    if compound_ids:
        assert [item["id"] for item in calls] == ["fc_0", "fc_1"]
