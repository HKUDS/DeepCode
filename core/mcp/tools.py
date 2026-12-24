"""MCP capabilities adapted to native DeepCode Tool contracts."""

from __future__ import annotations

import json
import time
from typing import Any

from loguru import logger

from core.agent_runtime.tools.base import Tool, ToolResult, sanitize_description

_MCP_DESCRIPTION_MAX_CHARS = 8_000
from core.mcp.connection import McpConnection
from core.mcp.models import (
    McpToolAnnotations,
    McpToolIdentity,
)
from core.mcp.naming import schema_digest
from core.mcp.schema import normalize_schema_for_openai
from core.observability import log_mcp_call


class McpToolAdapter(Tool):
    """One discovered MCP tool with authoritative raw identity metadata."""

    def __init__(
        self,
        connection: McpConnection,
        tool_definition: Any,
        *,
        visible_name: str,
    ) -> None:
        server = connection.server
        self.connection = connection
        self._name = visible_name
        # The schema is normalised before the identity is built: the digest is
        # part of the identity, and an identity without it cannot answer "is
        # this the same tool another provider is advertising?".
        raw_schema = getattr(tool_definition, "inputSchema", None)
        self._parameters = normalize_schema_for_openai(raw_schema)
        self.identity = McpToolIdentity(
            server_id=server.server_id,
            server_name=server.name,
            source=server.source,
            raw_name=str(tool_definition.name),
            schema_digest=schema_digest(self._parameters),
        )
        # Remote descriptions are untrusted and quality-uncontrolled — bound
        # length (they count against the prompt budget, keeping the historical
        # 8,000-character allowance) and replace degenerate/empty ones so the
        # model still has something to route on.
        self._description = sanitize_description(
            str(tool_definition.description or ""),
            name=visible_name,
            max_chars=_MCP_DESCRIPTION_MAX_CHARS,
        )
        self.annotations = McpToolAnnotations.from_sdk(
            getattr(tool_definition, "annotations", None)
        )
        self.approval_mode = server.definition.policy_for(self.identity.raw_name)

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return self._description

    @property
    def parameters(self) -> dict[str, Any]:
        return self._parameters

    def unknown_param_names(self, params: dict[str, Any]) -> list[str]:
        # Remote input schemas follow JSON Schema: additional properties are
        # allowed unless the server explicitly closes the object.
        if self._parameters.get("additionalProperties") is not False:
            return []
        return super().unknown_param_names(params)

    @property
    def read_only(self) -> bool:
        # MCP annotations are hints, not grants. Unknown is deliberately
        # mutating so default/writes policies fail toward confirmation.
        return self.annotations.read_only

    @property
    def concurrency_safe(self) -> bool:
        return self.connection.server.definition.supports_parallel_tool_calls

    def presentation_detail(self, arguments: dict[str, Any]) -> str | None:
        # Arbitrary remote tools may accept credentials or signed URLs under
        # innocent-looking argument names. Inventory identifies the tool; raw
        # arguments remain in protected observability only.
        return ""

    async def execute(self, **kwargs: Any) -> ToolResult:
        started = time.monotonic()
        try:
            result = await self.connection.call_tool(self.identity.raw_name, kwargs)
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            _log_call(
                self.identity,
                kwargs,
                started,
                status="error",
                error=f"{type(exc).__name__}: {exc}",
            )
            raise
        text = _result_text(result)
        is_error = bool(getattr(result, "isError", False))
        _log_call(
            self.identity,
            kwargs,
            started,
            status="error" if is_error else "ok",
            result=None if is_error else text,
            error=text if is_error else None,
        )
        return ToolResult(
            text,
            is_error=is_error,
            metadata={
                "origin": "mcp",
                "serverId": self.identity.server_id,
                "serverName": self.identity.server_name,
                "toolName": self.identity.raw_name,
                "source": self.identity.source.value,
                "readOnly": self.annotations.read_only,
                "approvalMode": self.approval_mode.value,
            },
        )


def _result_text(result: Any) -> str:
    parts: list[str] = []
    for block in getattr(result, "content", ()):
        text = getattr(block, "text", None)
        if isinstance(text, str):
            parts.append(text)
            continue
        dump = getattr(block, "model_dump", None)
        value = dump(mode="json", by_alias=True) if callable(dump) else str(block)
        parts.append(
            json.dumps(value, ensure_ascii=False)
            if not isinstance(value, str)
            else value
        )
    structured = getattr(result, "structuredContent", None)
    if structured is not None and not parts:
        parts.append(json.dumps(structured, ensure_ascii=False, sort_keys=True))
    return "\n".join(part for part in parts if part) or "(no output)"


def _log_call(
    identity: McpToolIdentity,
    arguments: dict[str, Any],
    started: float,
    *,
    status: str,
    result: str | None = None,
    error: str | None = None,
) -> None:
    try:
        log_mcp_call(
            server=identity.server_id,
            tool=identity.raw_name,
            duration_ms=int((time.monotonic() - started) * 1_000),
            status=status,
            arguments=arguments,
            result=result,
            error=error,
        )
    except Exception as exc:  # noqa: BLE001 - telemetry never changes tool outcome
        logger.debug("Unable to record MCP call telemetry: {}", type(exc).__name__)


class McpListResourcesTool(Tool):
    """List resources from the connected MCP servers."""

    def __init__(
        self,
        runtime: Any,
        *,
        visible_name: str = "mcp_list_resources",
    ) -> None:
        self._runtime = runtime
        self._name = visible_name

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return (
            "List the resources advertised by connected MCP servers. Each "
            "entry names the server, URI, MIME type and description. Use "
            "mcp_read_resource to read one."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "server": {
                    "type": "string",
                    "description": "Optional server id to filter by.",
                }
            },
            "required": [],
        }

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> ToolResult:
        server = kwargs.get("server")
        server_id = str(server).strip() if server is not None else None
        resources = await self._runtime.list_resources(server_id or None)
        if not resources:
            return ToolResult(
                "No MCP resources found.",
                metadata={"resources": []},
            )
        return ToolResult(
            json.dumps(resources, ensure_ascii=False, indent=2),
            metadata={"resources": resources},
        )


class McpReadResourceTool(Tool):
    """Read one resource from a connected MCP server."""

    def __init__(
        self,
        runtime: Any,
        *,
        visible_name: str = "mcp_read_resource",
    ) -> None:
        self._runtime = runtime
        self._name = visible_name

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return (
            "Read one MCP resource by server id and URI. Text content is "
            "returned inline; binary blobs are saved to .deepcode/mcp-resources "
            "and the path is returned instead."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "server": {
                    "type": "string",
                    "description": "The MCP server id.",
                },
                "uri": {
                    "type": "string",
                    "description": "The resource URI to read.",
                },
            },
            "required": ["server", "uri"],
        }

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> ToolResult:
        server_id = str(kwargs.get("server") or "").strip()
        uri = str(kwargs.get("uri") or "").strip()
        if not server_id or not uri:
            return ToolResult(
                "Error: server and uri are required.",
                is_error=True,
            )
        result = await self._runtime.read_resource(server_id, uri)
        if isinstance(result, dict) and result.get("error"):
            return ToolResult(
                str(result["error"]),
                is_error=True,
                metadata=result,
            )
        return ToolResult(
            json.dumps(result, ensure_ascii=False, indent=2),
            metadata=result if isinstance(result, dict) else {},
        )


__all__ = [
    "McpListResourcesTool",
    "McpReadResourceTool",
    "McpToolAdapter",
]
