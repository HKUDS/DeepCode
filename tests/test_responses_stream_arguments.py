"""Responses streaming must match argument delta/done events by item_id."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from core.providers.openai_responses.parsing import (
    consume_sdk_stream,
    consume_sse,
)


@pytest.mark.asyncio
async def test_consume_sse_matches_argument_deltas_by_item_id() -> None:
    events = [
        {
            "type": "response.output_item.added",
            "item": {
                "type": "function_call",
                "id": "fc_item_1",
                "call_id": "call_1",
                "name": "lookup",
                "arguments": "",
            },
        },
        {
            "type": "response.function_call_arguments.delta",
            "item_id": "fc_item_1",
            "delta": '{"query": ',
        },
        {
            "type": "response.function_call_arguments.delta",
            "item_id": "fc_item_1",
            "delta": '"deepcode"}',
        },
        {
            "type": "response.output_item.done",
            "item": {
                "type": "function_call",
                "id": "fc_item_1",
                "call_id": "call_1",
                "name": "lookup",
                "arguments": "",
            },
        },
        {"type": "response.completed", "response": {"status": "completed"}},
    ]
    payload = "".join(f"data: {json.dumps(event)}\n\n" for event in events)

    _content, tool_calls, finish_reason = await consume_sse(
        httpx.Response(200, content=payload.encode("utf-8"))
    )

    assert finish_reason == "stop"
    assert len(tool_calls) == 1
    assert tool_calls[0].id == "call_1|fc_item_1"
    assert tool_calls[0].name == "lookup"
    assert tool_calls[0].arguments == {"query": "deepcode"}


@pytest.mark.asyncio
async def test_consume_sse_matches_argument_done_by_item_id() -> None:
    events = [
        {
            "type": "response.output_item.added",
            "item": {
                "type": "function_call",
                "id": "fc_item_2",
                "call_id": "call_2",
                "name": "lookup",
                "arguments": "",
            },
        },
        {
            "type": "response.function_call_arguments.done",
            "item_id": "fc_item_2",
            "arguments": '{"path": "README.md"}',
        },
        {
            "type": "response.output_item.done",
            "item": {
                "type": "function_call",
                "id": "fc_item_2",
                "call_id": "call_2",
                "name": "lookup",
                "arguments": "",
            },
        },
        {"type": "response.completed", "response": {"status": "completed"}},
    ]
    payload = "".join(f"data: {json.dumps(event)}\n\n" for event in events)

    _content, tool_calls, _finish_reason = await consume_sse(
        httpx.Response(200, content=payload.encode("utf-8"))
    )

    assert len(tool_calls) == 1
    assert tool_calls[0].arguments == {"path": "README.md"}


@pytest.mark.asyncio
async def test_consume_sdk_stream_matches_parallel_arguments_by_item_id() -> None:
    events = [
        SimpleNamespace(
            type="response.output_item.added",
            item=SimpleNamespace(
                type="function_call",
                id="fc_a",
                call_id="call_a",
                name="read",
                arguments="",
            ),
        ),
        SimpleNamespace(
            type="response.output_item.added",
            item=SimpleNamespace(
                type="function_call",
                id="fc_b",
                call_id="call_b",
                name="read",
                arguments="",
            ),
        ),
        SimpleNamespace(
            type="response.function_call_arguments.delta",
            item_id="fc_a",
            delta='{"path": "a.py"}',
        ),
        SimpleNamespace(
            type="response.function_call_arguments.done",
            item_id="fc_b",
            arguments='{"path": "b.py"}',
        ),
        SimpleNamespace(
            type="response.output_item.done",
            item=SimpleNamespace(
                type="function_call",
                id="fc_a",
                call_id="call_a",
                name="read",
                arguments="",
            ),
        ),
        SimpleNamespace(
            type="response.output_item.done",
            item=SimpleNamespace(
                type="function_call",
                id="fc_b",
                call_id="call_b",
                name="read",
                arguments="",
            ),
        ),
        SimpleNamespace(
            type="response.completed",
            response=SimpleNamespace(status="completed", usage=None, output=[]),
        ),
    ]

    async def stream():
        for event in events:
            yield event

    (
        _content,
        tool_calls,
        finish_reason,
        _usage,
        _reasoning,
        _state,
    ) = await consume_sdk_stream(stream())

    assert finish_reason == "stop"
    assert [(call.id, call.arguments) for call in tool_calls] == [
        ("call_a|fc_a", {"path": "a.py"}),
        ("call_b|fc_b", {"path": "b.py"}),
    ]


@pytest.mark.asyncio
async def test_consume_sse_preserves_call_id_fallback_when_item_id_absent() -> None:
    events = [
        {
            "type": "response.output_item.added",
            "item": {
                "type": "function_call",
                "call_id": "call_legacy",
                "name": "lookup",
                "arguments": "",
            },
        },
        {
            "type": "response.function_call_arguments.delta",
            "call_id": "call_legacy",
            "delta": '{"k": 1}',
        },
        {
            "type": "response.output_item.done",
            "item": {
                "type": "function_call",
                "call_id": "call_legacy",
                "name": "lookup",
                "arguments": "",
            },
        },
        {"type": "response.completed", "response": {"status": "completed"}},
    ]
    payload = "".join(f"data: {json.dumps(event)}\n\n" for event in events)

    _content, tool_calls, _finish_reason = await consume_sse(
        httpx.Response(200, content=payload.encode("utf-8"))
    )

    assert len(tool_calls) == 1
    assert tool_calls[0].arguments == {"k": 1}
