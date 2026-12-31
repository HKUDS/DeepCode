"""The model-visible request window is pinned by a golden snapshot."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from core.agent_runtime.runner import AgentRunner, AgentRunSpec
from core.agent_runtime.tools.base import Tool, tool_parameters
from core.agent_runtime.tools.registry import ToolRegistry
from core.providers.base import LLMResponse, ToolCallRequest
from tests.support.context_snapshot import compare_snapshot, render_snapshot


@tool_parameters(
    {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    }
)
class EchoTool(Tool):
    @property
    def name(self) -> str:
        return "echo"

    @property
    def description(self) -> str:
        return "Echo the given text back."

    async def execute(self, **kwargs: Any) -> Any:
        return f"echo: {kwargs.get('text', '')}"


class ScriptedProvider:
    def __init__(self, responses: list[LLMResponse]) -> None:
        self.responses = list(responses)
        self.calls = 0
        self.requests: list[dict[str, Any]] = []

    def get_default_model(self) -> str:
        return "fake-model"

    async def chat_with_retry(self, **kwargs: Any) -> LLMResponse:
        self.requests.append(kwargs)
        index = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        return self.responses[index]


def _registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(EchoTool())
    return registry


@pytest.mark.parametrize("workspace_suffix", ["workspace"])
def test_request_window_matches_the_snapshot(tmp_path, workspace_suffix):
    workspace = tmp_path / workspace_suffix
    workspace.mkdir()
    provider = ScriptedProvider(
        [
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="call-1", name="echo", arguments={"text": "hello"}
                    )
                ],
                finish_reason="tool_calls",
            ),
            LLMResponse(content="done", finish_reason="stop"),
        ]
    )
    spec = AgentRunSpec(
        initial_messages=[
            {"role": "system", "content": "You are a test agent."},
            {"role": "user", "content": "say hello"},
        ],
        tools=_registry(),
        model=provider.get_default_model(),
        max_iterations=4,
        max_tool_result_chars=10_000,
        workspace=workspace,
    )

    asyncio.run(AgentRunner(provider).run(spec))
    rendered = render_snapshot(provider.requests, workspace=str(workspace))

    assert str(tmp_path) not in rendered
    assert "call-1" not in rendered
    assert rendered.count("echo: hello") == 1
    compare_snapshot("context_basic.txt", rendered)
