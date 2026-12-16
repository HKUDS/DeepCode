"""Compaction circuit breaker: stop paying for a summarizer that keeps failing."""

from __future__ import annotations

from typing import Any

import pytest

from core.agent_runtime.runner import AgentRunner, AgentRunSpec


class _Provider:
    def get_default_model(self) -> str:
        return "fake-model"


def _spec(**overrides: Any) -> AgentRunSpec:
    defaults: dict[str, Any] = {
        "initial_messages": [],
        "tools": None,
        "model": "fake-model",
        "max_iterations": 1,
        "max_tool_result_chars": 10_000,
        "context_window_tokens": 1_000,
        "context_block_limit": 100,
        "max_tokens": 50,
    }
    defaults.update(overrides)
    return AgentRunSpec(**defaults)


def _messages() -> list[dict[str, Any]]:
    return [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "u2"},
        {"role": "assistant", "content": "a2"},
    ]


def _wire(runner: AgentRunner) -> None:
    runner._estimate_prompt = lambda spec, messages: 1_000  # type: ignore[assignment]


class _ShrinkingStrategy:
    def build_history(
        self, messages: list[dict[str, Any]], summary: str, **kwargs: Any
    ):
        return messages[:2]


@pytest.mark.asyncio
async def test_breaker_stops_after_three_failed_summaries() -> None:
    runner = AgentRunner(_Provider())
    spec = _spec()
    messages = _messages()
    calls = 0

    async def no_summary(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1

    _wire(runner)
    runner._summarize = no_summary  # type: ignore[assignment]

    for index in range(4):
        messages.append({"role": "user", "content": f"next {index}"})
        await runner._maybe_compact(spec, messages)

    assert calls == 3
    assert runner._compaction_failures == 3


@pytest.mark.asyncio
async def test_success_resets_the_failure_count() -> None:
    runner = AgentRunner(_Provider())
    spec = _spec(compaction_strategy=_ShrinkingStrategy())
    messages = _messages()
    calls = 0

    async def no_summary(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1

    _wire(runner)
    runner._summarize = no_summary  # type: ignore[assignment]
    for index in range(2):
        messages.append({"role": "user", "content": f"next {index}"})
        await runner._maybe_compact(spec, messages)
    assert runner._compaction_failures == 2

    async def summarize(*args: Any, **kwargs: Any) -> str:
        nonlocal calls
        calls += 1
        return "summary"

    runner._summarize = summarize  # type: ignore[assignment]
    messages.append({"role": "user", "content": "next"})
    await runner._maybe_compact(spec, messages)

    assert runner._compaction_failures == 0
    assert calls == 3


@pytest.mark.asyncio
async def test_zero_disables_the_breaker() -> None:
    runner = AgentRunner(_Provider())
    spec = _spec(compaction_failure_limit=0)
    messages = _messages()
    calls = 0

    async def no_summary(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1

    _wire(runner)
    runner._summarize = no_summary  # type: ignore[assignment]

    for index in range(5):
        messages.append({"role": "user", "content": f"next {index}"})
        await runner._maybe_compact(spec, messages)

    assert calls == 5


@pytest.mark.asyncio
async def test_a_new_session_starts_with_a_clean_count() -> None:
    runner = AgentRunner(_Provider())
    spec = _spec(session_key="a")
    messages = _messages()
    calls = 0

    async def no_summary(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1

    _wire(runner)
    runner._summarize = no_summary  # type: ignore[assignment]

    for index in range(3):
        messages.append({"role": "user", "content": f"next {index}"})
        await runner._maybe_compact(spec, messages)
    assert calls == 3

    spec.session_key = "b"
    messages.append({"role": "user", "content": "other session"})
    await runner._maybe_compact(spec, messages)

    assert calls == 4


@pytest.mark.asyncio
async def test_breaker_still_allows_model_free_relief(monkeypatch) -> None:
    runner = AgentRunner(_Provider())
    spec = _spec(microcompact=object(), compaction_failure_limit=1)
    messages = _messages()
    runner._compaction_failures = 1
    runner._compaction_failure_key = spec.session_key
    runner._estimate_prompt = lambda spec, messages: 1_000  # type: ignore[assignment]
    micro_calls = 0

    class _Result:
        applied = True
        cleared = 1
        savings_tokens = 10

        def __init__(self, messages: list[dict[str, Any]]) -> None:
            self.messages = messages

    def apply_microcompact(messages: list[dict[str, Any]], *args: Any, **kwargs: Any):
        nonlocal micro_calls
        micro_calls += 1
        return _Result(messages)

    monkeypatch.setattr(
        "core.agent_runtime.runner._apply_microcompact", apply_microcompact
    )
    summarize_calls = 0

    async def summarize(*args: Any, **kwargs: Any) -> None:
        nonlocal summarize_calls
        summarize_calls += 1

    runner._summarize = summarize  # type: ignore[assignment]

    await runner._maybe_compact(spec, messages)

    assert micro_calls == 1
    assert summarize_calls == 0
