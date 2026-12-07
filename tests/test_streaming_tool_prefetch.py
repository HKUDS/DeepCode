"""Streaming tool prefetch: only read-only calls may start early."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from core.agent_runtime.hook import AgentHook
from core.agent_runtime.runner import AgentRunner, AgentRunSpec
from core.agent_runtime.streaming_tools import EarlyToolPrefetch
from core.agent_runtime.tools.base import Tool, tool_parameters
from core.agent_runtime.tools.registry import ToolRegistry
from core.providers.base import LLMResponse, ToolCallRequest
from core.providers.stream_tool_calls import LiveToolCallBuffer


class _StreamingHook(AgentHook):
    def wants_streaming(self) -> bool:
        return True


@tool_parameters({"type": "object", "properties": {"x": {"type": "integer"}}})
class _SlowReadTool(Tool):
    def __init__(self, delay: float = 0.15) -> None:
        self.delay = delay
        self.starts = 0
        self.response_was_back: bool | None = None
        self.provider: Any = None

    @property
    def name(self) -> str:
        return "slow_read"

    @property
    def description(self) -> str:
        return "Read something slowly."

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        self.starts += 1
        self.response_was_back = bool(getattr(self.provider, "returned", False))
        await asyncio.sleep(self.delay)
        return "read-ok"


@tool_parameters({"type": "object", "properties": {"x": {"type": "integer"}}})
class _SlowWriteTool(Tool):
    def __init__(self) -> None:
        self.starts = 0
        self.response_was_back: bool | None = None
        self.provider: Any = None

    @property
    def name(self) -> str:
        return "slow_write"

    @property
    def description(self) -> str:
        return "Write something slowly."

    async def execute(self, **kwargs: Any) -> Any:
        self.starts += 1
        self.response_was_back = bool(getattr(self.provider, "returned", False))
        return "write-ok"


class _PrefetchProvider:
    """Announces the call while streaming, then returns the same call."""

    def __init__(self, call: ToolCallRequest, *, delay: float = 0.02) -> None:
        self.call = call
        self.delay = delay
        self.calls = 0
        self.returned = False

    def get_default_model(self) -> str:
        return "fake-model"

    async def chat_stream_with_retry(self, **kwargs: Any) -> LLMResponse:
        self.calls += 1
        if self.calls == 1:
            ready = kwargs.get("on_tool_call_ready")
            if ready is not None:
                await ready(self.call)
            await asyncio.sleep(self.delay)
            self.returned = True
            return LLMResponse(
                content="",
                tool_calls=[self.call],
                finish_reason="tool_calls",
            )
        self.returned = True
        return LLMResponse(content="done", finish_reason="stop")

    async def chat_with_retry(self, **kwargs: Any) -> LLMResponse:
        return await self.chat_stream_with_retry(**kwargs)


def _spec(provider: Any, registry: ToolRegistry, **overrides: Any) -> AgentRunSpec:
    defaults: dict[str, Any] = {
        "initial_messages": [
            {"role": "system", "content": "You are a test agent."},
            {"role": "user", "content": "go"},
        ],
        "tools": registry,
        "model": provider.get_default_model(),
        "max_iterations": 4,
        "max_tool_result_chars": 10_000,
        "hook": _StreamingHook(),
        "concurrent_tools": True,
        "streaming_tool_prefetch": True,
    }
    defaults.update(overrides)
    return AgentRunSpec(**defaults)


@pytest.mark.asyncio
async def test_read_only_tool_starts_before_response_returns() -> None:
    tool = _SlowReadTool()
    registry = ToolRegistry()
    registry.register(tool)
    call = ToolCallRequest(id="a", name="slow_read", arguments={"x": 1})
    provider = _PrefetchProvider(call)
    tool.provider = provider

    result = await AgentRunner(provider).run(_spec(provider, registry))

    assert tool.starts == 1
    assert tool.response_was_back is False
    assert result.final_content == "done"


@pytest.mark.asyncio
async def test_write_tool_is_not_prefetched() -> None:
    tool = _SlowWriteTool()
    registry = ToolRegistry()
    registry.register(tool)
    call = ToolCallRequest(id="a", name="slow_write", arguments={"x": 1})
    provider = _PrefetchProvider(call)
    tool.provider = provider

    result = await AgentRunner(provider).run(_spec(provider, registry))

    assert tool.starts == 1
    assert tool.response_was_back is True
    assert result.final_content == "done"


@pytest.mark.asyncio
async def test_prefetch_respects_the_tool_filter() -> None:
    tool = _SlowReadTool()
    registry = ToolRegistry()
    registry.register(tool)
    call = ToolCallRequest(id="a", name="slow_read", arguments={"x": 1})
    provider = _PrefetchProvider(call)
    tool.provider = provider

    result = await AgentRunner(provider).run(
        _spec(provider, registry, tool_filter=lambda: {"slow_write"})
    )

    assert tool.starts == 0
    assert result.final_content == "done"


@pytest.mark.asyncio
async def test_disabled_prefetch_waits_for_the_full_response() -> None:
    tool = _SlowReadTool(delay=0.01)
    registry = ToolRegistry()
    registry.register(tool)
    call = ToolCallRequest(id="a", name="slow_read", arguments={"x": 1})
    provider = _PrefetchProvider(call)
    tool.provider = provider

    result = await AgentRunner(provider).run(
        _spec(provider, registry, streaming_tool_prefetch=False)
    )

    assert tool.starts == 1
    assert tool.response_was_back is True
    assert result.final_content == "done"


def _delta(index: int, *, call_id: str = "", name: str = "", arguments: str = ""):
    function: dict[str, Any] = {}
    if name:
        function["name"] = name
    if arguments:
        function["arguments"] = arguments
    return {
        "index": index,
        "id": call_id,
        "function": function,
    }


def test_live_buffer_announces_a_call_when_the_next_index_starts() -> None:
    buffer = LiveToolCallBuffer()
    buffer.feed(_delta(0, call_id="a", name="read", arguments='{"file_path":'), 0)
    buffer.feed(_delta(0, arguments='"a.txt"}'), 0)

    assert buffer.ready_before(0) == []
    ready = buffer.ready_before(1)
    assert [call.name for call in ready] == ["read"]
    assert ready[0].arguments == {"file_path": "a.txt"}

    buffer.feed(_delta(1, call_id="b", name="glob", arguments='{"pattern":"*"}'), 1)
    assert [call.name for call in buffer.ready_at_end()] == ["glob"]


def test_live_buffer_does_not_announce_malformed_arguments() -> None:
    buffer = LiveToolCallBuffer()
    buffer.feed(_delta(0, call_id="a", name="read", arguments='{"file_path":'), 0)

    assert buffer.ready_at_end() == []


def test_live_buffer_emits_each_call_once() -> None:
    buffer = LiveToolCallBuffer()
    buffer.feed(_delta(0, call_id="a", name="read", arguments='{"file_path":"a"}'), 0)

    assert [call.name for call in buffer.ready_at_end()] == ["read"]
    assert buffer.ready_at_end() == []


@pytest.mark.asyncio
async def test_prefetch_deduplicates_by_name_and_arguments() -> None:
    class _ModelOnlyProvider:
        def get_default_model(self) -> str:
            return "m"

    tool = _SlowReadTool(delay=0)
    registry = ToolRegistry()
    registry.register(tool)
    spec = _spec(_ModelOnlyProvider(), registry)
    started: list[str] = []

    async def run_tool(call: Any) -> Any:
        started.append(call.name)
        return None

    prefetch = EarlyToolPrefetch(run_tool, spec)
    call = ToolCallRequest(id="a", name="slow_read", arguments={"x": 1})
    await prefetch.on_tool_call_ready(call)
    duplicate = ToolCallRequest(id="b", name="slow_read", arguments={"x": 1})
    await prefetch.on_tool_call_ready(duplicate)
    await asyncio.sleep(0)

    assert started == ["slow_read"]
    mapping = prefetch.take([call])
    assert set(mapping) == {0}
    await asyncio.gather(*mapping.values())
