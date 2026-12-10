"""Speculative read-only tool dispatch during a streaming model response.

Claude Code's streaming tool executor starts a tool as soon as its
arguments are complete, while the model is still producing the rest of the
response. DEEPCODE adopts the safe subset: only ``concurrency_safe``
(read-only) tools may start early. A write, a shell command, or an MCP
action always waits for the full response, so a speculative dispatch can
never mutate state the model has second thoughts about.

The prefetch is keyed by ``(name, canonical arguments)`` rather than
provider tool-call ids: some providers omit ids, and the final response may
synthesize them. The normal dispatch can therefore adopt a running task by
value and never runs the same call twice.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from core.agent_runtime.runner import AgentRunSpec

__all__ = ["EarlyToolPrefetch"]


class EarlyToolPrefetch:
    """Start read-only tool calls whose arguments have fully streamed."""

    def __init__(
        self,
        run_tool: Callable[[Any], Awaitable[Any]],
        spec: AgentRunSpec,
    ) -> None:
        self._run_tool = run_tool
        self._spec = spec
        self._tasks: dict[str, asyncio.Task[Any]] = {}

    @staticmethod
    def key(name: str, arguments: Mapping[str, Any]) -> str:
        try:
            encoded = json.dumps(
                dict(arguments), sort_keys=True, ensure_ascii=False, default=str
            )
        except (TypeError, ValueError):
            encoded = repr(arguments)
        return f"{name}\x00{encoded}"

    async def on_tool_call_ready(self, call: Any) -> None:
        name = getattr(call, "name", None)
        arguments = getattr(call, "arguments", None)
        if not isinstance(name, str) or not name.strip():
            return
        if getattr(call, "arguments_error", None):
            return
        if not isinstance(arguments, Mapping):
            return
        allowed = self._spec.allowed_tool_names()
        if allowed is not None and name not in allowed:
            return
        tool = self._spec.tools.get(name)
        if tool is None or not getattr(tool, "concurrency_safe", False):
            return
        key = self.key(name, arguments)
        if key in self._tasks:
            return
        task = asyncio.create_task(self._run_tool(call))
        # The response may never mention this call (error/blank/final
        # answer). Its result is then dropped; retrieve the exception so
        # asyncio does not report an unhandled task error.
        task.add_done_callback(self._consume)
        self._tasks[key] = task

    @staticmethod
    def _consume(task: asyncio.Task[Any]) -> None:
        if task.cancelled():
            return
        task.exception()

    def take(self, calls: list[Any]) -> dict[int, asyncio.Task[Any]]:
        """Map response call index → already-running prefetch task."""
        mapping: dict[int, asyncio.Task[Any]] = {}
        used: set[str] = set()
        for index, call in enumerate(calls):
            name = getattr(call, "name", None)
            arguments = getattr(call, "arguments", None)
            if not isinstance(name, str) or not isinstance(arguments, Mapping):
                continue
            key = self.key(name, arguments)
            task = self._tasks.get(key)
            if task is not None and key not in used:
                mapping[index] = task
                used.add(key)
        return mapping
