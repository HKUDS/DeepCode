"""Deferred tool schemas: announce names, load parameters on demand."""

from __future__ import annotations

from typing import Any

import pytest

from core.agent_runtime.runner import AgentRunner, AgentRunSpec
from core.agent_runtime.tools.base import Tool, tool_parameters
from core.agent_runtime.tools.mcp import MCPToolWrapper
from core.agent_runtime.tools.registry import ToolRegistry
from core.harness.tools.tool_search import ToolSearchTool
from core.providers.base import LLMResponse, ToolCallRequest


@tool_parameters(
    {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    }
)
class _DeferredTool(Tool):
    def __init__(self) -> None:
        self.starts = 0

    @property
    def name(self) -> str:
        return "mcp_demo_search"

    @property
    def description(self) -> str:
        return "Search the demo index."

    @property
    def read_only(self) -> bool:
        return True

    @property
    def deferred(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        self.starts += 1
        return "found"


class _Provider:
    def __init__(self, call: ToolCallRequest) -> None:
        self.call = call
        self.calls = 0

    def get_default_model(self) -> str:
        return "fake-model"

    async def chat_with_retry(self, **kwargs: Any) -> LLMResponse:
        self.calls += 1
        if self.calls == 1:
            return LLMResponse(
                content="",
                tool_calls=[self.call],
                finish_reason="tool_calls",
            )
        return LLMResponse(content="done", finish_reason="stop")

    async def chat_stream_with_retry(self, **kwargs: Any) -> LLMResponse:
        return await self.chat_with_retry(**kwargs)


def _spec(registry: ToolRegistry, **overrides: Any) -> AgentRunSpec:
    defaults: dict[str, Any] = {
        "initial_messages": [
            {"role": "system", "content": "You are a test agent."},
            {"role": "user", "content": "go"},
        ],
        "tools": registry,
        "model": "fake-model",
        "max_iterations": 4,
        "max_tool_result_chars": 10_000,
        "defer_tool_schemas": True,
    }
    defaults.update(overrides)
    return AgentRunSpec(**defaults)


def _names(registry: ToolRegistry) -> set[str]:
    return {
        ToolRegistry._schema_name(schema) for schema in registry.visible_definitions()
    }


def test_visible_definitions_hide_a_deferred_tool_until_loaded() -> None:
    registry = ToolRegistry()
    registry.register(_DeferredTool())
    registry.register(ToolSearchTool(registry))

    assert "mcp_demo_search" not in _names(registry)
    assert registry.undiscovered_deferred_names() == ["mcp_demo_search"]


def test_spec_announces_deferred_tools_by_name_only() -> None:
    registry = ToolRegistry()
    registry.register(_DeferredTool())
    registry.register(ToolSearchTool(registry))
    spec = _spec(registry)

    definitions = {
        ToolRegistry._schema_name(schema) for schema in spec.tool_definitions()
    }
    assert "mcp_demo_search" not in definitions
    assert "tool_search" in definitions

    notice = spec.deferred_tool_notice()
    assert notice is not None
    assert "mcp_demo_search" in notice
    assert "tool_search" in notice


def test_defer_off_keeps_the_full_schema_and_no_notice() -> None:
    registry = ToolRegistry()
    registry.register(_DeferredTool())
    registry.register(ToolSearchTool(registry))
    spec = _spec(registry, defer_tool_schemas=False)

    definitions = {
        ToolRegistry._schema_name(schema) for schema in spec.tool_definitions()
    }
    assert "mcp_demo_search" in definitions
    assert spec.deferred_tool_notice() is None


def test_tool_filter_narrows_the_deferred_notice() -> None:
    registry = ToolRegistry()
    registry.register(_DeferredTool())
    registry.register(ToolSearchTool(registry))
    spec = _spec(registry, tool_filter=lambda: {"other_tool"})

    assert spec.deferred_tool_notice() is None


@pytest.mark.asyncio
async def test_tool_search_select_loads_the_schema() -> None:
    registry = ToolRegistry()
    registry.register(_DeferredTool())
    registry.register(ToolSearchTool(registry))

    result = await registry.get("tool_search").execute(query="select:mcp_demo_search")

    assert "mcp_demo_search" in result
    assert '"query"' in result
    assert "mcp_demo_search" in _names(registry)
    assert registry.undiscovered_deferred_names() == []


@pytest.mark.asyncio
async def test_tool_search_keyword_finds_a_deferred_tool() -> None:
    registry = ToolRegistry()
    registry.register(_DeferredTool())
    registry.register(ToolSearchTool(registry))

    result = await registry.get("tool_search").execute(query="demo search")

    assert "mcp_demo_search" in result


@pytest.mark.asyncio
async def test_tool_search_reports_an_unknown_select() -> None:
    registry = ToolRegistry()
    registry.register(_DeferredTool())
    registry.register(ToolSearchTool(registry))

    result = await registry.get("tool_search").execute(query="select:missing")

    assert "No deferred tools matched" in result
    assert "mcp_demo_search" in result


@pytest.mark.asyncio
async def test_runner_denies_a_deferred_tool_before_its_schema_is_loaded() -> None:
    tool = _DeferredTool()
    registry = ToolRegistry()
    registry.register(tool)
    registry.register(ToolSearchTool(registry))
    call = ToolCallRequest(
        id="a",
        name="mcp_demo_search",
        arguments={"query": "demo"},
    )

    result = await AgentRunner(_Provider(call)).run(_spec(registry))

    assert tool.starts == 0
    assert result.final_content == "done"
    tool_messages = [
        message for message in result.messages if message.get("role") == "tool"
    ]
    assert "deferred" in tool_messages[0]["content"]


@pytest.mark.asyncio
async def test_loaded_deferred_tool_runs_normally() -> None:
    tool = _DeferredTool()
    registry = ToolRegistry()
    registry.register(tool)
    registry.register(ToolSearchTool(registry))
    registry.mark_discovered(["mcp_demo_search"])
    call = ToolCallRequest(
        id="a",
        name="mcp_demo_search",
        arguments={"query": "demo"},
    )

    result = await AgentRunner(_Provider(call)).run(_spec(registry))

    assert tool.starts == 1
    assert result.final_content == "done"


def test_mcp_tools_are_deferred_by_default() -> None:
    class _ToolDef:
        name = "search"
        description = "Search the server."
        inputSchema = {"type": "object", "properties": {}}

    wrapper = MCPToolWrapper(None, "demo", _ToolDef())

    assert wrapper.name == "mcp_demo_search"
    assert wrapper.deferred is True
