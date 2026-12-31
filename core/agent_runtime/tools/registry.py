"""Tool registry for dynamic tool management (ported from nanobot)."""

import asyncio
import os
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Any

from core.agent_runtime.tools.base import Tool, ToolResult, format_invalid_input
from core.agent_runtime.tools.semantic_hint import build_miss_message
from core.agent_runtime.tools.model_notes import ERROR_HINT


class ToolRegistry:
    """Registry for agent tools with lazy MCP-server lifecycle ownership.

    Owns an optional ``AsyncExitStack`` so the high-level orchestration code
    can ``await registry.aclose()`` to tear down all stdio MCP processes the
    registry holds (populated by :func:`connect_mcp_servers`).
    """

    def __init__(self):
        self._tools: dict[str, Tool] = {}
        self._cached_definitions: list[dict[str, Any]] | None = None
        self._exit_stack: AsyncExitStack = AsyncExitStack()
        self._owned_server_stacks: dict[str, AsyncExitStack] = {}
        # Deferred tool names the model has loaded this session. The
        # registry owns this rather than a single run so a disclosure stays
        # valid across Turns of the same conversation.
        self._discovered_deferred: set[str] = set()
        self._discovery_version = 0
        self._cached_visible: tuple[int, list[dict[str, Any]]] | None = None

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool
        self._cached_definitions = None
        self._cached_visible = None

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)
        self._cached_definitions = None
        self._cached_visible = None

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def has(self, name: str) -> bool:
        return name in self._tools

    def deferred_tool_names(self) -> frozenset[str]:
        return frozenset(name for name, tool in self._tools.items() if tool.deferred)

    def discovered_deferred_names(self) -> frozenset[str]:
        return frozenset(self._discovered_deferred)

    @property
    def discovery_version(self) -> int:
        return self._discovery_version

    def mark_discovered(self, names: list[str] | tuple[str, ...]) -> None:
        added = {name for name in names if name in self._tools}
        if not added - self._discovered_deferred:
            return
        self._discovered_deferred |= added
        self._discovery_version += 1
        self._cached_definitions = None
        self._cached_visible = None

    def visible_definitions(self) -> list[dict[str, Any]]:
        """Full schemas for non-deferred tools plus discovered deferred ones."""
        if (
            self._cached_visible is not None
            and self._cached_visible[0] == self._discovery_version
        ):
            return self._cached_visible[1]
        deferred = self.deferred_tool_names()
        visible = [
            schema
            for schema in self.get_definitions()
            if self._schema_name(schema) not in deferred
            or self._schema_name(schema) in self._discovered_deferred
        ]
        self._cached_visible = (self._discovery_version, visible)
        return visible

    def undiscovered_deferred_names(self) -> list[str]:
        deferred = self.deferred_tool_names()
        return sorted(deferred - self._discovered_deferred)

    @staticmethod
    def _schema_name(schema: dict[str, Any]) -> str:
        fn = schema.get("function")
        if isinstance(fn, dict):
            name = fn.get("name")
            if isinstance(name, str):
                return name
        name = schema.get("name")
        return name if isinstance(name, str) else ""

    def get_definitions(self) -> list[dict[str, Any]]:
        if self._cached_definitions is not None:
            return self._cached_definitions

        definitions = [tool.to_schema() for tool in self._tools.values()]
        builtins: list[dict[str, Any]] = []
        mcp_tools: list[dict[str, Any]] = []
        for schema in definitions:
            name = self._schema_name(schema)
            if name.startswith("mcp_"):
                mcp_tools.append(schema)
            else:
                builtins.append(schema)

        builtins.sort(key=self._schema_name)
        mcp_tools.sort(key=self._schema_name)
        self._cached_definitions = builtins + mcp_tools
        return self._cached_definitions

    def prepare_call(
        self,
        name: str,
        params: dict[str, Any],
    ) -> tuple[Tool | None, dict[str, Any], str | None]:
        if not isinstance(params, dict) and name in ("write_file", "read_file"):
            return (
                None,
                params,
                (
                    f"Error: Tool '{name}' parameters must be a JSON object, got {type(params).__name__}. "
                    'Use named parameters: tool_name(param1="value1", param2="value2")'
                ),
            )

        tool = self._tools.get(name)
        if not tool:
            # A misremembered name gets the closest registered names first;
            # the full list still follows so the model can pick from it. The
            # hint never widens what is callable: execution still needs the
            # exact registered name.
            return (
                None,
                params,
                (
                    f"Error: {build_miss_message(name, self.tool_names)} "
                    f"Available: {', '.join(self.tool_names)}"
                ),
            )

        errors = []
        unknown = tool.unknown_param_names(params)
        if unknown:
            accepted = (
                ", ".join(sorted(tool.parameters.get("properties", {}))) or "none"
            )
            errors = [
                f"unknown parameter {key!r} is not declared (accepted: {accepted})"
                for key in unknown
            ]
        cast_params = tool.cast_params(params)
        errors.extend(tool.validate_params(cast_params))
        if errors:
            return tool, cast_params, format_invalid_input(name, errors)
        return tool, cast_params, None

    async def execute(self, name: str, params: dict[str, Any]) -> Any:
        tool, params, error = self.prepare_call(name, params)
        if error:
            return error + ERROR_HINT

        try:
            assert tool is not None
            result = await tool.execute(**params)
            if isinstance(result, ToolResult):
                if result.is_error and result.startswith("Error"):
                    return result.with_content(str(result) + ERROR_HINT)
                return result
            if isinstance(result, str) and result.startswith("Error"):
                return result + ERROR_HINT
            return result
        except Exception as e:
            return f"Error executing {name}: {str(e)}" + ERROR_HINT

    @property
    def tool_names(self) -> list[str]:
        return list(self._tools.keys())

    @property
    def read_only_tool_names(self) -> frozenset[str]:
        """Names whose tool implementation declares itself side-effect free."""
        return frozenset(name for name, tool in self._tools.items() if tool.read_only)

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def on_close(self, cleanup: Callable[[], Awaitable[None]]) -> None:
        """Release a session-owned resource when this registry closes."""
        self._exit_stack.push_async_callback(cleanup)

    def attach_server_stack(self, server_name: str, stack: AsyncExitStack) -> None:
        """Track a per-MCP-server :class:`AsyncExitStack` so :meth:`aclose` can drain it."""
        self._owned_server_stacks[server_name] = stack

    @staticmethod
    def _close_timeout_s() -> float:
        raw = os.environ.get("DEEPCODE_MCP_CLOSE_TIMEOUT_S", "8").strip()
        try:
            value = float(raw)
        except ValueError:
            return 8.0
        return max(value, 0.1)

    async def aclose(self) -> None:
        """Close every owned MCP server stack and forget all tools."""
        errors: list[BaseException] = []
        timeout_s = self._close_timeout_s()
        for name, stack in list(self._owned_server_stacks.items()):
            try:
                await asyncio.wait_for(stack.aclose(), timeout=timeout_s)
            except asyncio.TimeoutError:
                errors.append(
                    TimeoutError(
                        f"MCP server '{name}' close timed out after {timeout_s:g}s"
                    )
                )
            except BaseException as exc:  # noqa: BLE001 - log and continue
                errors.append(exc)
            finally:
                self._owned_server_stacks.pop(name, None)
        try:
            await asyncio.wait_for(self._exit_stack.aclose(), timeout=timeout_s)
        except asyncio.TimeoutError:
            errors.append(
                TimeoutError(
                    f"ToolRegistry exit stack close timed out after {timeout_s:g}s"
                )
            )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        self._tools.clear()
        self._cached_definitions = None
        if errors:
            from loguru import logger

            for exc in errors:
                # MCP stdio_client uses anyio cancel scopes that are isolated
                # to the supervisor task (see core/compat/agent.py). When that
                # supervisor is cancelled, anyio's stack teardown surfaces a
                # benign CancelledError / "exit cancel scope in a different
                # task" message — it does not affect the caller. Treat it as
                # DEBUG noise so logs only show genuine close failures.
                if _is_benign_cancel_teardown(exc):
                    logger.debug(
                        "ToolRegistry.aclose: benign anyio teardown noise: {}", exc
                    )
                else:
                    logger.warning("ToolRegistry.aclose: error draining stack: {}", exc)


def _is_benign_cancel_teardown(exc: BaseException) -> bool:
    """Return ``True`` if *exc* is the well-known anyio cancel-scope churn
    that fires during supervisor-task shutdown.

    These messages fire when the supervisor task wrapping the MCP stdio
    sessions is cancelled and anyio unwinds its task-scoped cancel stack.
    The caller pipeline is unaffected, so we don't want WARNING noise.
    """
    import asyncio

    if isinstance(exc, asyncio.CancelledError):
        return True
    msg = str(exc).lower()
    benign_markers = (
        "cancel scope in a different task",
        "isn't the current task",
        "cancelled via cancel scope",
    )
    return any(marker in msg for marker in benign_markers)
