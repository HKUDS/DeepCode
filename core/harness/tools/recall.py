"""Read back tool output the runner spilled to ``.deepcode/tool-results``.

Oversized tool results never sit in the context in full: the runner writes
them to disk and leaves a short reference (path + preview) in the history.
That keeps prompts small, but the model then has no way back to the omitted
middle once even the preview is pruned or the task needs a detail that fell
outside it. This tool is that way back, and it only reads inside the spill
root, so it can never become a general-purpose file reader.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from core.agent_runtime.helpers import _TOOL_RESULTS_DIR
from core.agent_runtime.tools.base import Tool, tool_parameters

_DEFAULT_LIMIT = 400
_MAX_LIMIT = 2000
_DEFAULT_MAX_CHARS = 20_000
_MAX_MAX_CHARS = 50_000
_RECENT_FILES = 10


def _relative_to_root(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": (
                    "Spill file path from a `[tool output persisted]` reference "
                    "(absolute or relative to the workspace)."
                ),
            },
            "offset": {
                "type": "integer",
                "description": "1-indexed line to start reading from (default 1).",
            },
            "limit": {
                "type": "integer",
                "description": (
                    f"Max lines to return (default {_DEFAULT_LIMIT}, max {_MAX_LIMIT})."
                ),
            },
            "max_chars": {
                "type": "integer",
                "description": (
                    "Max characters to return (default "
                    f"{_DEFAULT_MAX_CHARS:,}, max {_MAX_MAX_CHARS:,})."
                ),
            },
        },
        "required": ["path"],
    }
)
class RecallToolResultTool(Tool):
    """Page through a spilled tool result, confined to the spill directory."""

    def __init__(self, workspace: str):
        self._workspace = Path(workspace)
        self._root = (self._workspace / _TOOL_RESULTS_DIR).resolve()

    @property
    def name(self) -> str:
        return "recall_tool_result"

    @property
    def description(self) -> str:
        return (
            "Read the full body of a tool result that was too large for the "
            "context and got saved under .deepcode/tool-results (the harness "
            "replaces such results with a `[tool output persisted]` reference "
            "containing the path). Use offset/limit to page through it when "
            "the preview or surviving head/tail is not enough. Only files "
            "inside the spill directory are readable."
        )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        path = str(kwargs.get("path") or "").strip()
        offset = max(1, int(kwargs.get("offset") or 1))
        limit = max(1, min(int(kwargs.get("limit") or _DEFAULT_LIMIT), _MAX_LIMIT))
        max_chars = max(
            1, min(int(kwargs.get("max_chars") or _DEFAULT_MAX_CHARS), _MAX_MAX_CHARS)
        )
        return await asyncio.to_thread(self._read, path, offset, limit, max_chars)

    def _resolve(self, raw: str) -> Path | None:
        if not raw:
            return None
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = self._workspace / candidate
        try:
            return candidate.resolve()
        except OSError:
            return None

    def _recent_files(self) -> list[str]:
        if not self._root.is_dir():
            return []
        files = sorted(
            (p for p in self._root.rglob("*") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        return [_relative_to_root(p, self._root) for p in files[:_RECENT_FILES]]

    def _read(self, raw: str, offset: int, limit: int, max_chars: int) -> str:
        target = self._resolve(raw)
        if target is None:
            return "Error: path is required"
        if self._root not in target.parents:
            return (
                "Error: recall_tool_result only reads inside the spill "
                f"directory ({_TOOL_RESULTS_DIR}). Use read for other files."
            )
        if not target.is_file():
            recent = self._recent_files()
            hint = (
                "\nRecent spills:\n" + "\n".join(f"  {name}" for name in recent)
                if recent
                else "\n(no spilled results exist in this workspace yet)"
            )
            return f"Error: spill file not found: {raw}{hint}"

        shown: list[str] = []
        used = 0
        total_lines = 0
        clipped_line = False
        more = False
        try:
            with target.open("r", encoding="utf-8", errors="replace") as handle:
                for line_no, line in enumerate(handle, start=1):
                    total_lines = line_no
                    if line_no < offset:
                        continue
                    if len(shown) >= limit or used >= max_chars:
                        more = True
                        continue
                    remaining = max_chars - used
                    if len(line) > remaining:
                        # Keep what fits, drop the rest of this one line, and
                        # continue on the next line so paging always advances.
                        shown.append(line[:remaining])
                        used += remaining
                        clipped_line = True
                        continue
                    shown.append(line.rstrip("\r\n"))
                    used += len(line)
        except OSError as exc:
            return f"Error: could not read {raw}: {exc}"

        if not shown:
            if total_lines < offset:
                return (
                    f"Error: offset {offset} is past the end of {raw} "
                    f"({total_lines} lines)"
                )
            return f"(empty file: {raw})"

        body = "\n".join(shown)
        end_line = offset + len(shown) - 1
        header = (
            f"[recall_tool_result] {_relative_to_root(target, self._root)}\n"
            f"Lines {offset}-{end_line} of {total_lines}"
        )
        if clipped_line:
            header += "\n… [line clipped at max_chars]"
        if more:
            header += f"\n… [more lines; use offset={end_line + 1} to continue]"
        return f"{header}\n{body}"
