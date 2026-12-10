"""A Stop hook that never converges must not extend the Turn forever."""

from __future__ import annotations

from typing import Any

import pytest

from core.agent_runtime.runner import AgentRunner, AgentRunSpec
from core.agent_runtime.tools.registry import ToolRegistry
from core.providers.base import LLMResponse


class _Provider:
    def __init__(self) -> None:
        self.calls = 0

    def get_default_model(self) -> str:
        return "fake-model"

    async def chat_with_retry(self, **kwargs: Any) -> LLMResponse:
        self.calls += 1
        return LLMResponse(content=f"answer {self.calls}", finish_reason="stop")


class _Hook:
    """Always blocks, ignoring stop_hook_active."""

    def __init__(self) -> None:
        self.seen: list[bool] = []

    async def __call__(self, stop_hook_active: bool):
        self.seen.append(stop_hook_active)
        return "please keep going"


def _spec(**overrides: Any) -> AgentRunSpec:
    defaults: dict[str, Any] = {
        "initial_messages": [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "go"},
        ],
        "tools": ToolRegistry(),
        "model": "fake-model",
        "max_iterations": 40,
        "max_tool_result_chars": 1000,
    }
    defaults.update(overrides)
    return AgentRunSpec(**defaults)


@pytest.mark.asyncio
async def test_an_always_blocking_hook_ends_after_the_cap():
    provider = _Provider()
    hook = _Hook()

    result = await AgentRunner(provider).run(
        _spec(stop_hook=hook, stop_hook_block_cap=3)
    )

    # One initial answer + three continuations; the fourth block ends it.
    assert provider.calls == 4
    assert len(hook.seen) == 4
    assert result.final_content == "answer 4"


@pytest.mark.asyncio
async def test_the_cap_is_eight_by_default():
    provider = _Provider()
    hook = _Hook()

    result = await AgentRunner(provider).run(_spec(stop_hook=hook))

    assert provider.calls == 9
    assert result.final_content == "answer 9"


@pytest.mark.asyncio
async def test_a_zero_cap_disables_the_breaker():
    provider = _Provider()
    hook = _Hook()

    result = await AgentRunner(provider).run(
        _spec(stop_hook=hook, stop_hook_block_cap=0, max_iterations=5)
    )

    # Still bounded by max_iterations, which is the only other guard.
    assert provider.calls == 5
    assert result.final_content is not None


@pytest.mark.asyncio
async def test_a_hook_that_converges_is_not_interrupted():
    provider = _Provider()
    calls: list[bool] = []

    async def hook(stop_hook_active: bool):
        calls.append(stop_hook_active)
        return "keep going" if len(calls) == 1 else None

    result = await AgentRunner(provider).run(_spec(stop_hook=hook))

    assert provider.calls == 2
    assert result.final_content == "answer 2"
    assert calls == [False, True]


@pytest.mark.asyncio
async def test_the_block_cap_is_not_reached_for_a_short_loop():
    provider = _Provider()
    calls: list[bool] = []

    async def hook(stop_hook_active: bool):
        calls.append(stop_hook_active)
        return "again" if len(calls) <= 2 else None

    result = await AgentRunner(provider).run(
        _spec(stop_hook=hook, stop_hook_block_cap=2)
    )

    # Two blocks are allowed; the hook then stops on its own.
    assert provider.calls == 3
    assert result.final_content == "answer 3"
