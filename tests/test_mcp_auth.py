"""MCP OAuth tool: URL handoff and automatic activation."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.mcp.auth_tools import McpAuthTool


class _Server:
    def __init__(self, server_id="demo", name="Demo", *, auth="oauth", kind="http"):
        self.server_id = server_id
        self.name = name
        self.definition = SimpleNamespace(auth=auth, type=kind)


class _Info:
    def __init__(
        self,
        status: str,
        *,
        url: str | None = None,
        flow_id: str = "flow-1",
        error: str | None = None,
    ):
        self.status = status
        self.authorization_url = url
        self.flow_id = flow_id
        self.expires_in_seconds = 300
        self.error = error


class _Manager:
    def __init__(self, info: _Info):
        self.info = info
        self.started: list[tuple[_Server, bool]] = []

    def start(self, server, *, open_browser=True):
        self.started.append((server, open_browser))
        return self.info


class _Runtime:
    def __init__(self, servers, info: _Info):
        self.plan = SimpleNamespace(servers=servers)
        self.oauth_manager = _Manager(info)
        self.tracked: list[tuple[str, str]] = []
        self.activated: list[str] = []

    def track_auth_flow(self, server_id: str, flow_id: str) -> None:
        self.tracked.append((server_id, flow_id))

    async def activate_server(self, server_id: str) -> bool:
        self.activated.append(server_id)
        return True


@pytest.mark.asyncio
async def test_url_is_returned_and_the_flow_is_tracked():
    server = _Server()
    runtime = _Runtime(
        [server],
        _Info("authorization_required", url="https://auth.example/start"),
    )
    tool = McpAuthTool(runtime)

    result = await tool.execute(server="demo")

    assert "https://auth.example/start" in result
    assert "activated automatically" in result
    assert runtime.oauth_manager.started == [(server, False)]
    assert runtime.tracked == [("demo", "flow-1")]


@pytest.mark.asyncio
async def test_authenticated_server_is_activated_immediately():
    runtime = _Runtime([_Server()], _Info("authenticated"))
    tool = McpAuthTool(runtime)

    result = await tool.execute(server="Demo")

    assert "already authenticated" in result
    assert runtime.activated == ["demo"]
    assert runtime.tracked == []


@pytest.mark.asyncio
async def test_non_oauth_server_is_rejected():
    runtime = _Runtime([_Server(auth="none")], _Info("authenticated"))
    tool = McpAuthTool(runtime)

    result = await tool.execute(server="demo")

    assert result.is_error is True
    assert "not configured for OAuth" in result


@pytest.mark.asyncio
async def test_stdio_server_is_rejected():
    runtime = _Runtime([_Server(kind="stdio")], _Info("authenticated"))
    tool = McpAuthTool(runtime)

    result = await tool.execute(server="demo")

    assert result.is_error is True
    assert "not configured for OAuth" in result


@pytest.mark.asyncio
async def test_unknown_server_lists_the_available_ids():
    runtime = _Runtime([_Server(server_id="other")], _Info("authenticated"))
    tool = McpAuthTool(runtime)

    result = await tool.execute(server="missing")

    assert result.is_error is True
    assert "other" in result


@pytest.mark.asyncio
async def test_a_flow_without_a_url_is_an_error():
    runtime = _Runtime(
        [_Server()],
        _Info("failed", error="provider refused"),
    )
    tool = McpAuthTool(runtime)

    result = await tool.execute(server="demo")

    assert result.is_error is True
    assert "did not produce a URL" in result
    assert "provider refused" in result
