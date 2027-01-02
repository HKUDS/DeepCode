"""Claude Code and Codex plugin packages, read as inert data.

Both keep a manifest in a folder of their own and share the component layout:
Skill folders, commands, a ``.mcp.json``, and parts DeepCode does not run. The
Skills, commands and MCP servers are used; every other part is listed as
unsupported, so nobody installs a plugin for something that will not work here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.plugins.domain import (
    PluginComponent,
    PluginComponentKind,
    PluginComponentStatus,
    PluginDiagnostic,
    PluginDiagnosticSeverity,
    PluginMetadata,
    PluginResourceReference,
    PluginValidationError,
)
from core.plugins.formats.agent_plugins_v1 import validate_plugin_name
from core.plugins.mcp import load_vendor_mcp

CLAUDE_PLUGIN_SCHEMA = "claude-plugin"
CODEX_PLUGIN_SCHEMA = "codex-plugin"
VENDOR_MANIFESTS = {
    CLAUDE_PLUGIN_SCHEMA: PluginResourceReference(".claude-plugin/plugin.json"),
    CODEX_PLUGIN_SCHEMA: PluginResourceReference(".codex-plugin/plugin.json"),
}
VENDOR_MCP_RESOURCE = PluginResourceReference(".mcp.json")


class VendorPluginAdapter:
    """Translate one vendor's package into the core domain models."""

    def __init__(self, schema: str) -> None:
        self.schema = schema

    def parse_metadata(
        self,
        raw: dict[str, Any],
    ) -> tuple[PluginMetadata, tuple[PluginDiagnostic, ...]]:
        name = _text(raw.get("name"))
        if name is None:
            raise PluginValidationError("Plugin name must be a non-empty string")
        validate_plugin_name(name)
        interface = raw.get("interface")
        interface = interface if isinstance(interface, dict) else {}
        author = raw.get("author")
        prompts = interface.get("defaultPrompt")
        return (
            PluginMetadata(
                name=name,
                version=_text(raw.get("version")),
                description=_text(raw.get("description")) or "",
                author_name=_text(
                    author.get("name") if isinstance(author, dict) else author
                ),
                homepage=_text(raw.get("homepage")),
                repository=_text(raw.get("repository")),
                license=_text(raw.get("license")),
                display_name=_text(raw.get("displayName"))
                or _text(interface.get("displayName")),
                prompts=tuple(
                    item
                    for item in (prompts if isinstance(prompts, list) else [prompts])
                    if isinstance(item, str) and item.strip()
                )[:5],
            ),
            (),
        )

    def discover_components(
        self, root: Path, raw: dict[str, Any]
    ) -> tuple[PluginComponent, ...]:
        found = (
            _skills(root, raw),
            _mcp(root, self.schema),
            _commands(root, raw.get("commands")),
            _unsupported(
                PluginComponentKind.AGENTS,
                _markdown_files(root, "agents", raw.get("agents")),
            ),
            _unsupported(
                PluginComponentKind.HOOKS,
                _entries(root, "hooks/hooks.json", raw.get("hooks"), "hooks"),
            ),
            _unsupported(
                PluginComponentKind.LSP,
                _entries(root, ".lsp.json", raw.get("lspServers"), "lspServers"),
            ),
            _unsupported(
                PluginComponentKind.APPS,
                _entries(root, ".app.json", raw.get("apps"), "apps"),
            ),
        )
        return tuple(component for component in found if component is not None)


def _skills(root: Path, raw: dict[str, Any]) -> PluginComponent | None:
    folders: list[str] = []
    diagnostics: list[PluginDiagnostic] = []
    declared = raw.get("skills")
    for value in ("skills", *(declared if isinstance(declared, list) else [declared])):
        if not isinstance(value, str):
            continue
        path = _inside(root, value)
        if path is None:
            diagnostics.append(
                _problem(
                    PluginComponentKind.SKILLS,
                    f"Skill folder is outside the plugin: {value}",
                )
            )
        elif path.is_dir():
            folder = path.relative_to(root).as_posix()
            if folder not in folders:
                folders.append(folder)
    if not folders and not diagnostics:
        return None
    count = sum(
        (root / folder / "SKILL.md").is_file()
        or sum(1 for _ in (root / folder).glob("*/SKILL.md"))
        for folder in folders
    )
    return PluginComponent(
        kind=PluginComponentKind.SKILLS,
        status=(
            PluginComponentStatus.READY if folders else PluginComponentStatus.INVALID
        ),
        item_count=count if folders else None,
        folders=tuple(folders),
        diagnostics=tuple(diagnostics),
    )


def _commands(root: Path, declared: Any) -> PluginComponent | None:
    places = [
        value
        for value in (
            "commands",
            *(declared if isinstance(declared, list) else [declared]),
        )
        if isinstance(value, str)
        and (path := _inside(root, value)) is not None
        and path.exists()
    ]
    count = _markdown_files(root, "commands", declared)
    if not places or not count:
        return _unsupported(PluginComponentKind.COMMANDS, count)
    return PluginComponent(
        kind=PluginComponentKind.COMMANDS,
        status=PluginComponentStatus.READY,
        item_count=count,
        folders=tuple(dict.fromkeys(places)),
    )


def _mcp(root: Path, schema: str) -> PluginComponent | None:
    parsed = load_vendor_mcp(root, VENDOR_MANIFESTS[schema], codex=_is_codex(schema))
    if parsed is None:
        return None
    usable = not parsed.fatal and (parsed.servers or not parsed.diagnostics)
    return PluginComponent(
        kind=PluginComponentKind.MCP,
        status=(
            PluginComponentStatus.READY if usable else PluginComponentStatus.INVALID
        ),
        item_count=len(parsed.servers) if usable else None,
        revision=parsed.revision,
        diagnostics=parsed.diagnostics,
    )


def _is_codex(schema: str) -> bool:
    return schema == CODEX_PLUGIN_SCHEMA


def _unsupported(kind: PluginComponentKind, count: int) -> PluginComponent | None:
    if count == 0:
        return None
    return PluginComponent(
        kind=kind, status=PluginComponentStatus.UNSUPPORTED, item_count=count
    )


def _markdown_files(root: Path, folder: str, declared: Any) -> int:
    files: set[Path] = set()
    for value in (folder, *(declared if isinstance(declared, list) else [declared])):
        path = _inside(root, value) if isinstance(value, str) else None
        if path is not None and path.is_file():
            files.add(path)
        elif path is not None and path.is_dir():
            files.update(path.rglob("*.md"))
    # Claude Code also takes commands written into the manifest.
    return len(files) + (len(declared) if isinstance(declared, dict) else 0)


def _entries(root: Path, default: str, declared: Any, key: str) -> int:
    """How many entries a JSON map holds, in the manifest or the file it names."""

    if not isinstance(declared, dict):
        name = declared if isinstance(declared, str) else default
        declared = _read_json(_inside(root, name))
    if isinstance(declared, dict) and isinstance(declared.get(key), dict):
        declared = declared[key]
    return len(declared) if isinstance(declared, dict) else 0


def _read_json(path: Path | None) -> Any:
    try:
        if path is None or path.stat().st_size > 256 * 1024:
            return None
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None


def _inside(root: Path, value: str) -> Path | None:
    """The path a package names, or None when it leads out of the package."""

    try:
        path = (root / value).resolve(strict=False)
        path.relative_to(root)
    except (OSError, ValueError):
        return None
    return path


def _problem(kind: PluginComponentKind, message: str) -> PluginDiagnostic:
    return PluginDiagnostic(
        code="plugin.invalid_component",
        severity=PluginDiagnosticSeverity.ERROR,
        message=message[:2_000],
        component=kind,
    )


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


__all__ = [
    "CLAUDE_PLUGIN_SCHEMA",
    "CODEX_PLUGIN_SCHEMA",
    "VENDOR_MANIFESTS",
    "VENDOR_MCP_RESOURCE",
    "VendorPluginAdapter",
]
