"""The retry loop adjusts max_tokens on overflow and refuses hour-long waits."""

from __future__ import annotations

from typing import Any

import pytest

from core.providers.base import GenerationSettings, LLMProvider, LLMResponse


class _ScriptedProvider(LLMProvider):
    """Returns scripted responses and records the request kwargs."""

    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.generation = GenerationSettings(max_tokens=4096)
        self.requests: list[dict[str, Any]] = []

    async def chat(self, messages, **kwargs):  # type: ignore[override]
        self.requests.append(dict(kwargs))
        return self._responses.pop(0)

    def get_default_model(self) -> str:
        return "fake-model"


def _overflow() -> LLMResponse:
    return LLMResponse(
        content=(
            "input length and `max_tokens` exceed context limit: 100000 + 4096 > 200000"
        ),
        finish_reason="error",
        error_status_code=400,
        error_kind="invalid_request",
    )


@pytest.mark.asyncio
async def test_overflow_retries_with_a_budget_that_fits():
    provider = _ScriptedProvider(
        [_overflow(), LLMResponse(content="short answer", finish_reason="stop")]
    )

    result = await provider.chat_with_retry(
        [{"role": "user", "content": "hi"}], max_tokens=4096
    )

    assert result.content == "short answer"
    assert len(provider.requests) == 2
    retried = provider.requests[1]["max_tokens"]
    assert retried == 99_997
    assert 100_000 + retried <= 200_000


@pytest.mark.asyncio
async def test_overflow_adjustments_are_bounded():
    provider = _ScriptedProvider([_overflow() for _ in range(6)])

    result = await provider.chat_with_retry(
        [{"role": "user", "content": "hi"}], max_tokens=4096
    )

    # One initial attempt plus three adjustments, then the error is returned.
    assert len(provider.requests) == 4
    assert result.finish_reason == "error"


@pytest.mark.asyncio
async def test_an_overflow_with_no_room_left_is_not_retried():
    provider = _ScriptedProvider(
        [
            LLMResponse(
                content=(
                    "input length and `max_tokens` exceed context limit: "
                    "199000 + 4096 > 200000"
                ),
                finish_reason="error",
                error_status_code=400,
            )
        ]
    )

    result = await provider.chat_with_retry(
        [{"role": "user", "content": "hi"}], max_tokens=4096
    )

    assert len(provider.requests) == 1
    assert result.finish_reason == "error"


@pytest.mark.asyncio
async def test_an_hour_long_retry_after_is_reported_not_slept():
    provider = _ScriptedProvider(
        [
            LLMResponse(
                content="rate limit exceeded",
                finish_reason="error",
                error_status_code=429,
                error_retry_after_s=3600.0,
            )
        ]
    )
    notes: list[str] = []

    async def on_wait(message: str) -> None:
        notes.append(message)

    result = await provider.chat_with_retry(
        [{"role": "user", "content": "hi"}],
        on_retry_wait=on_wait,
    )

    assert len(provider.requests) == 1
    assert result.finish_reason == "error"
    assert notes and "3600s" in notes[0]


@pytest.mark.asyncio
async def test_a_normal_transient_error_is_still_retried(monkeypatch):
    provider = _ScriptedProvider(
        [
            LLMResponse(content="503 unavailable", finish_reason="error"),
            LLMResponse(content="recovered", finish_reason="stop"),
        ]
    )
    waits: list[float] = []

    async def fake_sleep(self, delay, *, attempt, persistent, on_retry_wait=None):
        waits.append(delay)

    monkeypatch.setattr(LLMProvider, "_sleep_with_heartbeat", fake_sleep)

    result = await provider.chat_with_retry([{"role": "user", "content": "hi"}])

    assert result.content == "recovered"
    assert len(waits) == 1
    assert 0.5 <= waits[0] <= 0.625


@pytest.mark.asyncio
async def test_a_401_is_retried_twice_then_returned(monkeypatch):
    provider = _ScriptedProvider(
        [
            LLMResponse(
                content="invalid api key",
                finish_reason="error",
                error_status_code=401,
            )
            for _ in range(3)
        ]
    )
    waits: list[float] = []

    async def fake_sleep(self, delay, *, attempt, persistent, on_retry_wait=None):
        waits.append(delay)

    monkeypatch.setattr(LLMProvider, "_sleep_with_heartbeat", fake_sleep)

    result = await provider.chat_with_retry([{"role": "user", "content": "hi"}])

    assert len(provider.requests) == 3
    assert waits == [1.0, 1.0]
    assert result.error_status_code == 401


@pytest.mark.asyncio
async def test_a_401_that_clears_returns_the_good_response(monkeypatch):
    provider = _ScriptedProvider(
        [
            LLMResponse(
                content="stale token", finish_reason="error", error_status_code=403
            ),
            LLMResponse(content="recovered", finish_reason="stop"),
        ]
    )

    async def fake_sleep(self, delay, *, attempt, persistent, on_retry_wait=None):
        pass

    monkeypatch.setattr(LLMProvider, "_sleep_with_heartbeat", fake_sleep)

    result = await provider.chat_with_retry([{"role": "user", "content": "hi"}])

    assert result.content == "recovered"


@pytest.mark.asyncio
async def test_a_stale_connection_resets_the_transport(monkeypatch):
    provider = _ScriptedProvider(
        [
            LLMResponse(
                content="[Errno 104] ECONNRESET: connection reset by peer",
                finish_reason="error",
                error_kind="connection",
            ),
            LLMResponse(content="recovered", finish_reason="stop"),
        ]
    )
    resets: list[int] = []
    provider.reset_transport = lambda: resets.append(1)  # type: ignore[method-assign]

    async def fake_sleep(self, delay, *, attempt, persistent, on_retry_wait=None):
        pass

    monkeypatch.setattr(LLMProvider, "_sleep_with_heartbeat", fake_sleep)

    result = await provider.chat_with_retry([{"role": "user", "content": "hi"}])

    assert result.content == "recovered"
    assert resets == [1]


@pytest.mark.asyncio
async def test_an_ordinary_503_does_not_reset_the_transport(monkeypatch):
    provider = _ScriptedProvider(
        [
            LLMResponse(content="503 service unavailable", finish_reason="error"),
            LLMResponse(content="recovered", finish_reason="stop"),
        ]
    )
    resets: list[int] = []
    provider.reset_transport = lambda: resets.append(1)  # type: ignore[method-assign]

    async def fake_sleep(self, delay, *, attempt, persistent, on_retry_wait=None):
        pass

    monkeypatch.setattr(LLMProvider, "_sleep_with_heartbeat", fake_sleep)

    await provider.chat_with_retry([{"role": "user", "content": "hi"}])

    assert resets == []
