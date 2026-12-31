"""``lsp`` — ask the workspace language server for code intelligence.

The tool is read-only and position-based: diagnostics for a file, hover at a
position, go-to-definition, find references, and document symbols. Servers
are started lazily per language; a language with no installed server reports
that instead of failing the turn.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.agent_runtime.tools.base import Tool, tool_parameters
from core.harness.lsp import LSPClient, LSPError, LSPManager, _path_for

_ACTIONS = ("diagnostics", "hover", "definition", "references", "symbols")
_POSITIONAL = ("hover", "definition", "references")
_SEVERITY = {1: "error", 2: "warning", 3: "info", 4: "hint"}
_SYMBOL_KIND = {
    1: "file",
    2: "module",
    3: "namespace",
    4: "package",
    5: "class",
    6: "method",
    7: "property",
    8: "field",
    9: "constructor",
    10: "enum",
    11: "interface",
    12: "function",
    13: "variable",
    14: "constant",
    15: "string",
    16: "number",
    17: "boolean",
    18: "array",
    19: "object",
    20: "key",
    21: "null",
    22: "enum-member",
    23: "struct",
    24: "event",
    25: "operator",
    26: "type-parameter",
}
_MAX_LINES = 200
_MAX_CHARS = 20_000


def _cap(text: str) -> str:
    if len(text) > _MAX_CHARS:
        return text[:_MAX_CHARS] + "\n… (truncated)"
    return text


def _range_start(value: Any) -> tuple[int, int]:
    if not isinstance(value, dict):
        return 1, 1
    start = value.get("start")
    if not isinstance(start, dict):
        return 1, 1
    line = start.get("line")
    character = start.get("character")
    return (
        int(line) + 1 if isinstance(line, int) else 1,
        int(character) + 1 if isinstance(character, int) else 1,
    )


def _location_text(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    uri = value.get("uri") or value.get("targetUri")
    if not isinstance(uri, str):
        return None
    line, character = _range_start(
        value.get("range")
        or value.get("targetSelectionRange")
        or value.get("targetRange")
    )
    path = _path_for(uri)
    return f"{path}:{line}:{character}"


def _hover_text(result: Any) -> str:
    if not isinstance(result, dict):
        return ""
    contents = result.get("contents")
    if isinstance(contents, str):
        return contents.strip()
    if isinstance(contents, dict):
        value = contents.get("value")
        return str(value).strip() if value else ""
    if isinstance(contents, list):
        parts = []
        for item in contents:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("value"):
                parts.append(str(item["value"]))
        return "\n".join(parts).strip()
    return ""


def _symbol_lines(symbols: Any, *, indent: int = 0) -> list[str]:
    if not isinstance(symbols, list):
        return []
    lines: list[str] = []
    for symbol in symbols:
        if not isinstance(symbol, dict):
            continue
        name = symbol.get("name")
        if not isinstance(name, str):
            continue
        kind = _SYMBOL_KIND.get(symbol.get("kind"), "symbol")
        range_value = symbol.get("selectionRange") or symbol.get("range")
        location = symbol.get("location")
        if not range_value and isinstance(location, dict):
            range_value = location.get("range")
        line, character = _range_start(range_value)
        lines.append(f"{'  ' * indent}{kind} {name} ({line}:{character})")
        children = symbol.get("children")
        if isinstance(children, list):
            lines.extend(_symbol_lines(children, indent=indent + 1))
    return lines


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": list(_ACTIONS),
                "description": (
                    "diagnostics: errors/warnings for the file; hover: type/doc "
                    "at a position; definition: where the symbol is defined; "
                    "references: all uses; symbols: outline of the file."
                ),
            },
            "file_path": {
                "type": "string",
                "description": "File path, relative to the workspace or absolute.",
            },
            "line": {
                "type": "integer",
                "description": "One-based line for hover/definition/references.",
            },
            "character": {
                "type": "integer",
                "description": (
                    "One-based character index for hover/definition/references."
                ),
            },
        },
        "required": ["action", "file_path"],
    }
)
class LSPTool(Tool):
    """Read-only language-server queries for the workspace."""

    def __init__(
        self, workspace: str | Path, manager: LSPManager | None = None
    ) -> None:
        self._workspace = Path(workspace).resolve()
        self._manager = manager or LSPManager(self._workspace)

    @property
    def name(self) -> str:
        return "lsp"

    @property
    def description(self) -> str:
        return (
            "Ask the workspace language server for code intelligence: "
            "diagnostics, hover, definition, references, or document symbols. "
            "Read-only. A language with no installed server reports that; "
            "install pyright-langserver, typescript-language-server, gopls, "
            "rust-analyzer, clangd or jdtls to enable it."
        )

    @property
    def read_only(self) -> bool:
        return True

    async def aclose(self) -> None:
        await self._manager.close()

    def _resolve(self, raw: str) -> Path | None:
        path = Path(raw)
        if not path.is_absolute():
            path = self._workspace / path
        try:
            resolved = path.resolve()
        except OSError:
            return None
        if not resolved.is_relative_to(self._workspace):
            return None
        return resolved

    async def execute(self, **kwargs: Any) -> Any:
        action = str(kwargs.get("action") or "").lower()
        if action not in _ACTIONS:
            return (
                f"Error: unknown action {action!r}. Use one of {', '.join(_ACTIONS)}."
            )
        raw_path = str(kwargs.get("file_path") or "").strip()
        if not raw_path:
            return "Error: file_path is required."
        path = self._resolve(raw_path)
        if path is None:
            return "Error: file_path must be inside the workspace."
        if not path.is_file():
            return f"Error: no such file: {raw_path}"

        client = await self._manager.client_for(path)
        if client is None:
            server = self._manager.server_for(path)
            if server is None:
                return f"No language server is configured for {path.suffix or 'this file'}."
            return (
                f"Language server {server.command[0]!r} is not installed; "
                f"install it to use {action} on {path.suffix} files."
            )

        line = _one_based(kwargs.get("line"))
        character = _one_based(kwargs.get("character"))
        if action in _POSITIONAL and (line is None or character is None):
            return "Error: line and character are required for this action."

        try:
            if action == "diagnostics":
                return await self._diagnostics(client, path)
            if action == "hover":
                return await self._hover(client, path, line, character)
            if action == "definition":
                return await self._locations(
                    # The protocol is 0-based; the tool's arguments are not.
                    client.definition(path, line - 1, character - 1),
                    "No definition found.",
                )
            if action == "references":
                return await self._locations(
                    client.references(path, line - 1, character - 1),
                    "No references found.",
                )
            return await self._symbols(client, path)
        except LSPError as exc:
            return f"Error: {exc}"

    async def _diagnostics(self, client: LSPClient, path: Path) -> str:
        diagnostics = await client.diagnostics(path)
        if not diagnostics:
            return f"No diagnostics for {path.name}."
        lines = []
        for diagnostic in diagnostics[:_MAX_LINES]:
            line, character = _range_start(diagnostic.get("range"))
            severity = _SEVERITY.get(diagnostic.get("severity"), "info")
            message = str(diagnostic.get("message") or "").strip()
            source = diagnostic.get("source")
            suffix = f" [{source}]" if source else ""
            lines.append(f"{path}:{line}:{character}: {severity}: {message}{suffix}")
        if len(diagnostics) > _MAX_LINES:
            lines.append(f"… (+{len(diagnostics) - _MAX_LINES} more)")
        return _cap("\n".join(lines))

    async def _hover(
        self, client: LSPClient, path: Path, line: int, character: int
    ) -> str:
        result = await client.hover(path, line - 1, character - 1)
        text = _hover_text(result)
        if not text:
            return f"No hover information at {path}:{line}:{character}."
        return _cap(f"{path}:{line}:{character}\n{text}")

    async def _locations(self, awaitable: Any, empty: str) -> str:
        result = await awaitable
        if isinstance(result, dict):
            values = [result]
        elif isinstance(result, list):
            values = result
        else:
            values = []
        lines = [text for value in values if (text := _location_text(value))]
        unique = list(dict.fromkeys(lines))
        if not unique:
            return empty
        if len(unique) > _MAX_LINES:
            unique = unique[:_MAX_LINES] + [f"… (+{len(unique) - _MAX_LINES} more)"]
        return _cap("\n".join(unique))

    async def _symbols(self, client: LSPClient, path: Path) -> str:
        result = await client.symbols(path)
        lines = _symbol_lines(result)
        if not lines:
            return f"No document symbols for {path.name}."
        total = len(lines)
        if total > _MAX_LINES:
            lines = lines[:_MAX_LINES] + [f"… (+{total - _MAX_LINES} more)"]
        return _cap("\n".join(lines))


def _one_based(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return max(1, number)


__all__ = ["LSPTool"]
