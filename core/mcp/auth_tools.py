"""User-initiated MCP OAuth from a model tool.

The tool starts the same loopback browser flow the CLI uses. It returns the
authorization URL immediately, keeps the flow alive in the runtime, and
activates the server automatically once the browser callback lands.
"""

from __future__ import annotations

import asyncio
from typing import Any

from core.agent_runtime.tools.base import Tool, ToolResult, tool_parameters


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "server": {
                "type": "string",
                "description": "The MCP server id (or name) to authenticate.",
            }
        },
        "required": ["server"],
    }
)
class McpAuthTool(Tool):
    """Start an OAuth flow for one MCP server."""

    def __init__(
        self,
        runtime: Any,
        *,
        visible_name: str = "mcp_authenticate",
    ) -> None:
        self._runtime = runtime
        self._name = visible_name

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return (
            "Start the OAuth flow for an MCP server that requires browser "
            "authorization. Returns an authorization URL to show the user. "
            "After the callback, the server is activated automatically and its "
            "tools become available."
        )

    async def execute(self, *, server: str) -> ToolResult:
        wanted = str(server or "").strip()
        if not wanted:
            return ToolResult("Error: server is required.", is_error=True)
        servers = list(getattr(self._runtime.plan, "servers", ()))
        match = next(
            (
                candidate
                for candidate in servers
                if getattr(candidate, "server_id", None) == wanted
                or getattr(candidate, "name", None) == wanted
            ),
            None,
        )
        if match is None:
            available = ", ".join(
                sorted(
                    str(getattr(candidate, "server_id", "")) for candidate in servers
                )
            )
            return ToolResult(
                f"Error: MCP server {wanted!r} not found. "
                f"Available: {available or '(none)'}",
                is_error=True,
            )
        definition = getattr(match, "definition", None)
        transport = getattr(definition, "type", None)
        if getattr(definition, "auth", None) != "oauth" or transport == "stdio":
            return ToolResult(
                f"Error: server {wanted!r} is not configured for OAuth.",
                is_error=True,
            )

        manager = self._runtime.oauth_manager
        info = await asyncio.to_thread(manager.start, match, open_browser=False)
        if info.status == "authenticated":
            activated = await self._runtime.activate_server(match.server_id)
            detail = "activated" if activated else "authentication stored"
            return ToolResult(
                f"MCP server {wanted!r} is already authenticated and {detail}.",
                metadata={"serverId": match.server_id, "status": info.status},
            )
        if info.authorization_url:
            self._runtime.track_auth_flow(match.server_id, info.flow_id)
            return ToolResult(
                "Open this URL to authorize "
                f"{wanted!r}:\n{info.authorization_url}\n"
                "The server is activated automatically after the callback. "
                f"Flow expires in {info.expires_in_seconds}s.",
                metadata={
                    "serverId": match.server_id,
                    "status": info.status,
                    "authorizationUrl": info.authorization_url,
                    "flowId": info.flow_id,
                },
            )
        return ToolResult(
            f"Error: OAuth for {wanted!r} did not produce a URL "
            f"(status: {info.status}). {info.error or ''}".rstrip(),
            is_error=True,
            metadata={"serverId": match.server_id, "status": info.status},
        )


__all__ = ["McpAuthTool"]
