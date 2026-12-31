"""``config_read`` — inspect the resolved agent settings without leaking secrets.

Read-only on purpose. It exposes the resolved ``agents``, ``security`` and
``goal`` sections for the current workspace (user layer + project layer), and
recursively redacts anything whose key looks like a credential. Provider
credentials and MCP server environment blocks are not part of the projection.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from core.agent_runtime.tools.base import Tool, tool_parameters
from core.config import load_config_for_workspace

_SECTIONS = ("agents", "security", "goal")
_SENSITIVE = ("key", "token", "secret", "password", "credential", "auth")


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): "***redacted***"
            if any(marker in str(key).casefold() for marker in _SENSITIVE)
            else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _dump(value: Any) -> Any:
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump(mode="json")
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, dict):
        return dict(value)
    return value


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "section": {
                "type": "string",
                "enum": [*_SECTIONS, "all"],
                "description": (
                    "Which resolved section to return; 'all' returns agents, "
                    "security and goal."
                ),
            }
        },
        "required": [],
    }
)
class ConfigReadTool(Tool):
    """Read the resolved agent configuration, redacted."""

    def __init__(
        self,
        workspace: str | Path,
        loader: Callable[[str | Path], Any] | None = None,
    ) -> None:
        self._workspace = workspace
        self._loader = loader or load_config_for_workspace

    @property
    def name(self) -> str:
        return "config_read"

    @property
    def description(self) -> str:
        return (
            "Read the resolved agent configuration for this workspace "
            "(agents, security, goal). Read-only; credential-shaped keys are "
            "redacted. Provider credentials and MCP env blocks are excluded."
        )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        section = str(kwargs.get("section") or "all").lower()
        if section != "all" and section not in _SECTIONS:
            return (
                f"Error: unknown section {section!r}. "
                f"Use one of {', '.join((*_SECTIONS, 'all'))}."
            )
        try:
            config = self._loader(self._workspace)
        except Exception as exc:  # noqa: BLE001 - config errors are data here
            return f"Error: could not load configuration: {exc}"
        selected = _SECTIONS if section == "all" else (section,)
        payload: dict[str, Any] = {"workspace": str(self._workspace)}
        for name in selected:
            value = getattr(config, name, None)
            payload[name] = _redact(_dump(value)) if value is not None else None
        return json.dumps(payload, ensure_ascii=False, indent=2)


__all__ = ["ConfigReadTool"]
