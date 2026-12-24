"""``tool_search`` — load a deferred tool's full schema on demand.

The fixed prompt stays small by announcing deferred tools by name only
(MCP tools, in particular, are workflow-specific and often numerous). The
model calls this tool to fetch the exact JSONSchema before calling one. Two
query forms are supported:

* ``select:Read,Edit,Grep`` — exact names (the form prompts should use).
* ``notebook jupyter`` — keyword search over name and description.

The registry owns the disclosure set, so loading a schema here makes it
visible in every later request of the same conversation.
"""

from __future__ import annotations

import json
from typing import Any

from core.agent_runtime.tools.base import Tool, tool_parameters
from core.agent_runtime.tools.registry import ToolRegistry

_MAX_RESULTS = 10


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": (
                    "Tool query. Use 'select:Name,OtherName' to fetch exact "
                    "deferred tools, or keywords (e.g. 'slack send') to search "
                    "names and descriptions."
                ),
            },
            "max_results": {
                "type": "integer",
                "description": (
                    f"Keyword search limit (default 5, max {_MAX_RESULTS})."
                ),
            },
        },
        "required": ["query"],
    }
)
class ToolSearchTool(Tool):
    """Fetch full schemas for deferred tools and disclose them."""

    def __init__(self, registry: ToolRegistry):
        self._registry = registry

    @property
    def name(self) -> str:
        return "tool_search"

    @property
    def description(self) -> str:
        return (
            "Fetch full schema definitions for deferred tools so they can be "
            "called. Until fetched, only the name is known — there is no "
            "parameter schema, so the tool cannot be invoked. Query forms: "
            "'select:Read,Edit' for exact names, or keywords for ranked "
            "matches. Once a schema appears in the result, the tool is "
            "callable exactly like the tools defined at the top of the prompt."
        )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        query = str(kwargs.get("query") or "").strip()
        if not query:
            return "Error: query is required."
        try:
            limit = int(kwargs.get("max_results") or 5)
        except (TypeError, ValueError):
            limit = 5
        limit = max(1, min(limit, _MAX_RESULTS))

        deferred = self._registry.deferred_tool_names()
        undiscovered = set(self._registry.undiscovered_deferred_names())
        selected: list[str] = []
        if query.lower().startswith("select:"):
            wanted = [
                part.strip()
                for part in query.split(":", 1)[1].split(",")
                if part.strip()
            ]
            selected = [name for name in wanted if name in deferred]
            unknown = [name for name in wanted if name not in deferred]
            if unknown:
                selected_note = "Not deferred or not registered: " + ", ".join(unknown)
            else:
                selected_note = ""
        else:
            terms = [term.casefold() for term in query.split() if term.strip()]
            scored: list[tuple[int, str]] = []
            for name in sorted(deferred):
                tool = self._registry.get(name)
                if tool is None:
                    continue
                haystack = f"{name} {tool.description}".casefold()
                score = sum(1 for term in terms if term in haystack)
                if score:
                    scored.append((score, name))
            scored.sort(key=lambda item: (-item[0], item[1]))
            selected = [name for _, name in scored[:limit]]
            selected_note = ""

        if not selected:
            available = ", ".join(sorted(deferred)) or "(none)"
            hint = f" {selected_note}." if selected_note else ""
            return (
                f"No deferred tools matched {query!r}.{hint} "
                f"Deferred tools: {available}"
            )

        self._registry.mark_discovered(selected)
        lines = [
            "<functions>",
            *(
                "<function>"
                + json.dumps(
                    {
                        "name": name,
                        "description": self._registry.get(name).description,
                        "parameters": self._registry.get(name).parameters,
                    },
                    ensure_ascii=False,
                )
                + "</function>"
                for name in selected
                if self._registry.get(name) is not None
            ),
            "</functions>",
        ]
        already = [name for name in selected if name not in undiscovered]
        note = " Already loaded earlier: " + ", ".join(already) + "." if already else ""
        return "\n".join(lines) + f"\nLoaded {len(selected)} schema(s).{note}"


__all__ = ["ToolSearchTool"]
