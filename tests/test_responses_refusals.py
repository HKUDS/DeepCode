"""Responses model refusals must reach the user instead of looking empty."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import httpx
import pytest

from core.providers.openai_responses.parsing import (
    consume_sdk_stream,
    consume_sse,
    parse_response_output,
)


def test_response_preserves_refusal_text() -> None:
    response = parse_response_output(
        {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "refusal", "refusal": "I can't help."}],
                }
            ],
        }
    )

    assert response.content == "I can't help."
    assert response.finish_reason == "stop"


@pytest.mark.asyncio
@pytest.mark.parametrize("use_sdk", [True, False])
async def test_stream_emits_refusal_deltas_once(use_sdk: bool) -> None:
    events = [
        {"type": "response.refusal.delta", "delta": "I can't "},
        {"type": "response.refusal.delta", "delta": "help."},
        {"type": "response.refusal.done", "refusal": "I can't help."},
    ]
    on_delta = AsyncMock()

    async def stream():
        for event in events:
            yield SimpleNamespace(**event)
        yield SimpleNamespace(
            type="response.completed", response=SimpleNamespace(status="completed")
        )

    if use_sdk:
        content, _, reason, *_ = await consume_sdk_stream(stream(), on_delta)
    else:
        events.append(
            {"type": "response.completed", "response": {"status": "completed"}}
        )
        payload = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
        content, _, reason = await consume_sse(
            httpx.Response(200, content=payload.encode()), on_delta
        )

    assert content == "I can't help."
    assert reason == "stop"
    assert on_delta.await_args_list == [call("I can't "), call("help.")]
