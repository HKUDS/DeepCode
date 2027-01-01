"""Deterministic import probe for packaged App Server capabilities."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

from core.application.workflow_adapter import BUNDLED_SERVERS
from core.mcp.presets import McpPresetCatalog
from core.skills import roots as skill_roots
from core.version import __version__

RUNTIME_MODULES = (
    "core.agent_setup",
    "core.providers.anthropic",
    "core.providers.openai_compat",
    "mcp.client.session",
    "mcp.client.sse",
    "mcp.client.stdio",
    "mcp.client.streamable_http",
    "pypdf",
    "tools.document_conversion",
    "tools.pdf_downloader",
    "workflows.agent_orchestration_engine",
)


def _verify_bundled_skills() -> list[str]:
    root = Path(skill_roots.__file__).resolve().parent / "builtin"
    manifest_path = root / "UPSTREAM_SOURCES.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        sources = manifest["skills"]
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("bundled Skill source manifest is invalid") from exc
    if manifest.get("schemaVersion") != 1 or not isinstance(sources, dict):
        raise RuntimeError("bundled Skill source manifest is unsupported")

    expected = set(sources)
    discovered = {
        directory.name
        for directory in root.iterdir()
        if directory.is_dir() and (directory / "SKILL.md").is_file()
    }
    if discovered != expected:
        missing = sorted(expected - discovered)
        untracked = sorted(discovered - expected)
        raise RuntimeError(
            "bundled Skill inventory does not match its source manifest "
            f"(missing={missing}, untracked={untracked})"
        )
    return sorted(discovered)


# Run as files by the frozen executable (core.platform_compat.script_command),
# so the build must ship them as data next to their modules.
HELPER_SCRIPTS = (
    "core/harness/windows_sandbox.py",
    "core/harness/code_mode/_runner.py",
    *(f"tools/{script}" for script in BUNDLED_SERVERS.values()),
)


def _helper_scripts_present() -> bool:
    import core

    root = Path(core.__file__).resolve().parents[1]
    return all((root / script).is_file() for script in HELPER_SCRIPTS)


def verify_runtime() -> dict[str, Any]:
    """Import every lazy capability that a packaged Desktop can activate."""

    for module in RUNTIME_MODULES:
        importlib.import_module(module)
    bundled_skills = _verify_bundled_skills()
    bundled_mcp_presets = [preset.id for preset in McpPresetCatalog().list()]
    from app_server.web_surface import ASSET_DIRECTORY, read_web_build

    return {
        "ok": True,
        "modules": list(RUNTIME_MODULES),
        "providers": ["anthropic", "openai_compat"],
        "paperFallback": "pypdf",
        "documentFormats": ["pdf", "md", "markdown", "txt", "docx", "html", "htm"],
        "bundledSkills": bundled_skills,
        "skillCreator": "skill-creator" in bundled_skills,
        "bundledMcpPresets": bundled_mcp_presets,
        "helperScripts": _helper_scripts_present(),
        "version": __version__,
        "webAssets": bool(
            read_web_build() and (ASSET_DIRECTORY / "index.html").is_file()
        ),
    }
