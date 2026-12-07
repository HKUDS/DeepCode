"""Incremental tool-call assembly for streaming chat completions.

OpenAI-compatible providers stream a tool call as a sequence of deltas: the
name arrives once, then ``arguments`` arrives in fragments. The full response
parser can only hand back complete calls at the end. This buffer exposes the
same calls earlier — as soon as an index's JSON arguments parse and a later
index (or the end of the stream) proves no more fragments are coming — so the
runner can start a read-only tool while the model is still generating.

It only decides *when* a call is announced. The final response is still parsed
from the raw chunks, so the provider's canonical output is unchanged.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from core.providers.base import ToolCallRequest

__all__ = ["LiveToolCallBuffer"]


def _parse_json_object(
    raw: str,
    *,
    tool_name: str = "",
    truncated: bool = False,
) -> tuple[dict[str, Any], bool]:
    """Decode a complete argument payload without guessing.

    Returns ``(arguments, malformed)``. A speculative call is only announced
    when this returns a JSON object, so the early path can never run a tool
    with arguments the final parser would reject.
    """

    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}, True
    if not isinstance(value, dict):
        return {}, True
    return value, False


class LiveToolCallBuffer:
    """Assemble streamed tool-call deltas into ready-to-run calls."""

    def __init__(
        self,
        parse_arguments: Callable[
            ..., tuple[dict[str, Any], bool]
        ] = _parse_json_object,
    ) -> None:
        self._parse_arguments = parse_arguments
        self._bufs: dict[int, dict[str, Any]] = {}
        self._emitted: set[int] = set()

    @staticmethod
    def _get(obj: Any, key: str) -> Any:
        if isinstance(obj, dict):
            return obj.get(key)
        return getattr(obj, key, None)

    def feed(self, tc: Any, index_hint: int) -> int:
        index = self._get(tc, "index")
        index = index_hint if index is None else int(index)
        buf = self._bufs.setdefault(index, {"id": "", "name": "", "arguments": ""})
        tc_id = self._get(tc, "id")
        if tc_id:
            buf["id"] = str(tc_id)
        function = self._get(tc, "function")
        if function is not None:
            name = self._get(function, "name")
            if name:
                buf["name"] = str(name)
            arguments = self._get(function, "arguments")
            if arguments:
                buf["arguments"] += str(arguments)
        return index

    def _ready(self, index: int) -> ToolCallRequest | None:
        if index in self._emitted:
            return None
        buf = self._bufs.get(index)
        if buf is None or not buf["name"]:
            return None
        text = str(buf["arguments"]).strip()
        if text:
            args, malformed = self._parse_arguments(
                text, tool_name=buf["name"], truncated=False
            )
            if malformed:
                return None
        else:
            args = {}
        self._emitted.add(index)
        return ToolCallRequest(
            id=buf["id"],
            name=buf["name"],
            arguments=args if isinstance(args, dict) else {},
        )

    def ready_before(self, index: int) -> list[ToolCallRequest]:
        """Calls with a lower index than ``index`` that are complete."""
        return [
            call
            for idx in sorted(self._bufs)
            if idx < index
            if (call := self._ready(idx)) is not None
        ]

    def ready_at_end(self) -> list[ToolCallRequest]:
        """Every complete call still unannounced, in stream order."""
        return [
            call for idx in sorted(self._bufs) if (call := self._ready(idx)) is not None
        ]
