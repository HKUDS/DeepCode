"""Tests for the L0 provider-stream event vocabulary."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.events.llm_events import (  # noqa: E402
    ReasoningDelta,
    StreamError,
    TextDelta,
    ToolCallEnd,
    UsageInfo,
    llm_response_to_events,
    serialize_llm_event,
)
from core.providers.base import LLMResponse, ToolCallRequest  # noqa: E402
from core.reasoning import ReasoningChannel  # noqa: E402


def test_text_only_response():
    events = llm_response_to_events(
        LLMResponse(content="hello", finish_reason="stop", usage={})
    )
    assert events == [TextDelta(text="hello")]


def test_reasoning_precedes_text():
    events = llm_response_to_events(
        LLMResponse(
            content="answer",
            reasoning_content="private raw chain of thought",
            reasoning_summary="safe summary",
            finish_reason="stop",
        )
    )
    assert isinstance(events[0], ReasoningDelta)
    assert events[0].channel is ReasoningChannel.SUMMARY
    assert isinstance(events[1], ReasoningDelta)
    assert events[1].channel is ReasoningChannel.PROVIDER_TRACE
    assert isinstance(events[2], TextDelta)


def test_provider_trace_stays_separate_from_visible_answer_text() -> None:
    events = llm_response_to_events(
        LLMResponse(content="answer", reasoning_content="provider trace")
    )

    assert events == [
        ReasoningDelta(
            text="provider trace",
            channel=ReasoningChannel.PROVIDER_TRACE,
        ),
        TextDelta(text="answer"),
    ]


def test_tool_calls_become_tool_call_end():
    resp = LLMResponse(
        content="",
        tool_calls=[
            ToolCallRequest(id="c1", name="write_file", arguments={"file_path": "a.py"})
        ],
        finish_reason="tool_calls",
        usage={"prompt_tokens": 10, "completion_tokens": 5},
    )
    events = llm_response_to_events(resp)
    tool_ends = [e for e in events if isinstance(e, ToolCallEnd)]
    assert tool_ends == [
        ToolCallEnd(id="c1", name="write_file", arguments={"file_path": "a.py"})
    ]
    usage = [e for e in events if isinstance(e, UsageInfo)][0]
    assert usage.total_tokens == 15  # derived when not provided


def test_usage_carries_provider_cache_hits():
    deepseek = llm_response_to_events(
        LLMResponse(
            content="hi",
            finish_reason="stop",
            usage={
                "prompt_tokens": 1000,
                "completion_tokens": 20,
                "prompt_cache_hit_tokens": 900,
            },
        )
    )
    usage = [e for e in deepseek if isinstance(e, UsageInfo)][0]
    assert usage.cached_tokens == 900
    assert serialize_llm_event(usage)["cached_tokens"] == 900

    openai = llm_response_to_events(
        LLMResponse(
            content="hi",
            finish_reason="stop",
            usage={
                "prompt_tokens": 1000,
                "completion_tokens": 20,
                "prompt_tokens_details": {"cached_tokens": 640},
            },
        )
    )
    assert [e for e in openai if isinstance(e, UsageInfo)][0].cached_tokens == 640

    uncached = llm_response_to_events(
        LLMResponse(
            content="hi",
            finish_reason="stop",
            usage={"prompt_tokens": 10, "completion_tokens": 2},
        )
    )
    assert [e for e in uncached if isinstance(e, UsageInfo)][0].cached_tokens == 0


def test_error_response_is_single_stream_error():
    events = llm_response_to_events(
        LLMResponse(content="boom", finish_reason="error", error_kind="timeout")
    )
    assert events == [StreamError(message="boom", kind="timeout")]


def test_serialize_includes_type_discriminator():
    assert serialize_llm_event(TextDelta(text="x")) == {
        "text": "x",
        "type": "text_delta",
    }
    assert serialize_llm_event(ToolCallEnd(id="c1", name="t", arguments={"a": 1})) == {
        "id": "c1",
        "name": "t",
        "arguments": {"a": 1},
        "type": "tool_call_end",
    }
    assert serialize_llm_event(StreamError(message="e"))["type"] == "error"


def test_type_field_is_stable_and_not_constructor_arg():
    # ``type`` is a fixed discriminator, not something callers pass in.
    ev = TextDelta(text="hi")
    assert ev.type == "text_delta"


def test_responses_cache_usage_reaches_events_with_and_without_streaming():
    import asyncio
    from types import SimpleNamespace
    from core.providers.openai_responses import (
        consume_sdk_stream,
        parse_response_output,
    )

    raw = {
        "input_tokens": 100,
        "output_tokens": 8,
        "total_tokens": 108,
        "input_tokens_details": {"cached_tokens": 60},
    }
    non_streaming = parse_response_output({"usage": raw, "status": "completed"})

    async def stream():
        usage = SimpleNamespace(
            **{**raw, "input_tokens_details": SimpleNamespace(cached_tokens=60)}
        )
        yield SimpleNamespace(
            type="response.completed",
            response=SimpleNamespace(status="completed", usage=usage),
        )

    _, _, _, streamed_usage, _, _ = asyncio.run(consume_sdk_stream(stream()))
    expected = UsageInfo(
        prompt_tokens=100, completion_tokens=8, total_tokens=108, cached_tokens=60
    )
    assert llm_response_to_events(non_streaming)[-1] == expected
    assert (
        llm_response_to_events(LLMResponse(content=None, usage=streamed_usage))[-1]
        == expected
    )
