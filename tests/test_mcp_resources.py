"""Generic MCP resource list/read tools."""

from __future__ import annotations

import base64
import json

import pytest

from core.agent_runtime.tools.registry import ToolRegistry
from core.mcp.models import McpRuntimePlan
from core.mcp.runtime import McpSessionRuntime
from core.mcp.tools import McpListResourcesTool, McpReadResourceTool


class _Resource:
    def __init__(self, uri: str, name: str, mime_type: str | None = None):
        self.uri = uri
        self.name = name
        self.mimeType = mime_type
        self.description = f"{name} description"


class _ListResult:
    def __init__(self, resources):
        self.resources = resources


class _Content:
    def __init__(
        self,
        uri: str,
        *,
        text: str | None = None,
        blob: str | None = None,
        mime_type: str | None = None,
    ):
        self.uri = uri
        self.text = text
        self.blob = blob
        self.mimeType = mime_type


class _ReadResult:
    def __init__(self, contents):
        self.contents = contents


class _Connection:
    ready = True
    resources_supported = True

    def __init__(self, *, fail: bool = False):
        self.fail = fail

    async def list_resources(self):
        if self.fail:
            raise RuntimeError("server unavailable")
        return (
            _Resource("file:///a.txt", "a", "text/plain"),
            _Resource("file:///b.json", "b", "application/json"),
        )

    async def read_resource(self, uri: str):
        if self.fail:
            raise RuntimeError("server unavailable")
        if uri.endswith(".bin"):
            return _ReadResult(
                [
                    _Content(
                        uri,
                        blob=base64.b64encode(b"binary-data").decode(),
                        mime_type="application/octet-stream",
                    )
                ]
            )
        return _ReadResult([_Content(uri, text="hello", mime_type="text/plain")])


def _runtime(tmp_path, connection: _Connection | None = None) -> McpSessionRuntime:
    plan = McpRuntimePlan(workspace=tmp_path, servers=(), revision="test")
    runtime = McpSessionRuntime(plan, ToolRegistry())
    runtime._connections["fake"] = connection or _Connection()
    runtime._started = True
    return runtime


@pytest.mark.asyncio
async def test_list_resources_collects_every_server(tmp_path):
    runtime = _runtime(tmp_path)

    resources = await runtime.list_resources()

    assert resources[0]["server"] == "fake"
    assert resources[0]["uri"] == "file:///a.txt"
    assert resources[0]["mimeType"] == "text/plain"
    assert resources[1]["name"] == "b"


@pytest.mark.asyncio
async def test_list_resources_reports_one_server_failure(tmp_path):
    runtime = _runtime(tmp_path, _Connection(fail=True))

    resources = await runtime.list_resources()

    assert resources[0]["server"] == "fake"
    assert "server unavailable" in resources[0]["error"]


@pytest.mark.asyncio
async def test_read_text_resource_inline(tmp_path):
    runtime = _runtime(tmp_path)

    result = await runtime.read_resource("fake", "file:///a.txt")

    assert result["contents"][0]["text"] == "hello"
    assert result["contents"][0]["mimeType"] == "text/plain"


@pytest.mark.asyncio
async def test_read_binary_resource_is_persisted(tmp_path):
    runtime = _runtime(tmp_path)

    result = await runtime.read_resource("fake", "file:///a.bin")

    saved = result["contents"][0]["blobSavedTo"]
    assert saved.endswith(".bin")
    assert (tmp_path / ".deepcode" / "mcp-resources").is_dir()
    assert "Binary content saved" in result["contents"][0]["text"]


@pytest.mark.asyncio
async def test_unknown_server_is_an_error(tmp_path):
    runtime = _runtime(tmp_path)

    result = await runtime.read_resource("missing", "file:///a.txt")

    assert "not connected" in result["error"]


@pytest.mark.asyncio
async def test_tools_serialize_the_runtime_results(tmp_path):
    runtime = _runtime(tmp_path)
    list_tool = McpListResourcesTool(runtime, visible_name="mcp_list_resources")
    read_tool = McpReadResourceTool(runtime, visible_name="mcp_read_resource")

    listed = await list_tool.execute()
    assert json.loads(str(listed))[0]["server"] == "fake"

    read = await read_tool.execute(server="fake", uri="file:///a.txt")
    assert json.loads(str(read))["contents"][0]["text"] == "hello"

    missing = await read_tool.execute(server="fake", uri="")
    assert missing.is_error is True


def test_resource_tools_are_registered_once(tmp_path):
    plan = McpRuntimePlan(workspace=tmp_path, servers=(), revision="test")
    registry = ToolRegistry()
    runtime = McpSessionRuntime(plan, registry)

    names = runtime._ensure_resource_tools(set())

    assert names == [
        "mcp__deepcode_mcp__list_resources",
        "mcp__deepcode_mcp__read_resource",
    ]
    assert all(registry.has(name) for name in names)
    assert runtime._ensure_resource_tools(set()) == []
