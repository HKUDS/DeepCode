"""``session_summary`` — leave a durable handoff for the next session."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.agent_runtime.tools.base import Tool, tool_parameters
from core.harness.session_summary import write_session_summary


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": "A short title for the summary.",
            },
            "summary": {
                "type": "string",
                "description": (
                    "What happened, what is still open, and where the next "
                    "session should look. This is written to persistent memory."
                ),
            },
            "tags": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional tags for the memory index.",
            },
        },
        "required": ["title", "summary"],
    }
)
class SessionSummaryTool(Tool):
    """Write a durable session handoff and index it in MEMORY.md."""

    def __init__(self, workspace: str | Path) -> None:
        self._workspace = workspace

    @property
    def name(self) -> str:
        return "session_summary"

    @property
    def description(self) -> str:
        return (
            "Write a durable handoff summary to .deepcode/memory/ and add a "
            "pointer to MEMORY.md. Use it at the end of a long task or before "
            "a session ends: record what changed, what is still open, and the "
            "next step. The summary survives compaction and resumes."
        )

    async def execute(self, **kwargs: Any) -> Any:
        title = str(kwargs.get("title") or "").strip()
        summary = str(kwargs.get("summary") or "").strip()
        tags = kwargs.get("tags")
        if not title:
            return "Error: title is required."
        if not summary:
            return "Error: summary is required."
        try:
            path = write_session_summary(
                self._workspace,
                title=title,
                summary=summary,
                tags=tags if isinstance(tags, (list, tuple)) else None,
            )
        except (OSError, ValueError) as exc:
            return f"Error: could not write the session summary: {exc}"
        return f"Saved session summary: {path}"


__all__ = ["SessionSummaryTool"]
