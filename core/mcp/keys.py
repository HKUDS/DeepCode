"""API keys a person typed for one MCP server.

Each is bound to where the server was configured, its ID, and the command or
address it was typed for. A project that reuses the name, or an entry that now
points somewhere else, gets nothing. Values are read only when a connection
starts; listings carry names alone.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core.file_lock import exclusive_file_lock
from core.mcp.models import McpServerDefinition, McpServerSource, ResolvedMcpServer
from core.mcp.private_store import auth_directory, read_store, write_store

MAX_KEY_CHARS = 8_192


def needed_keys(source: McpServerSource, definition: McpServerDefinition) -> set[str]:
    """Variables a server cannot start or sign in without."""

    needed = {*definition.required_env_vars, *definition.env_url_params.values()}
    if definition.bearer_token_env_var is not None:
        needed.add(definition.bearer_token_env_var)
    if source is McpServerSource.PLUGIN:
        needed.update(definition.env_http_headers.values())
    return needed


def stored_keys(
    source: McpServerSource, server_id: str, definition: McpServerDefinition
) -> dict[str, str]:
    if source is McpServerSource.PROJECT:
        return {}
    entry = read_store(_path())["servers"].get(
        _identity(source, server_id, definition), {}
    )
    keys = entry.get("keys") if isinstance(entry, dict) else None
    return dict(keys) if isinstance(keys, dict) else {}


def server_environment(server: ResolvedMcpServer) -> dict[str, str]:
    """The variables one server's configuration may name, typed keys first."""

    return {
        **os.environ,
        **stored_keys(server.source, server.server_id, server.definition),
    }


def save_keys(server: ResolvedMcpServer, values: Mapping[str, str | None]) -> None:
    """Keep the given keys; ``None`` forgets one."""

    if server.source is McpServerSource.PROJECT:
        raise ValueError(
            "Keys are kept for your own servers and plugins, not for a project's "
            "servers. Set the variable in the environment instead"
        )
    unknown = set(values) - needed_keys(server.source, server.definition)
    if unknown:
        raise ValueError(f"{server.name} does not use {min(unknown)}")
    clean = {name: value.strip() for name, value in values.items() if value is not None}
    for name, value in clean.items():
        if not value or len(value) > MAX_KEY_CHARS or not value.isprintable():
            raise ValueError(f"The value for {name} is not a usable key")

    def change(servers: dict[str, Any]) -> None:
        identity = _identity(server.source, server.server_id, server.definition)
        keys = {
            **stored_keys(server.source, server.server_id, server.definition),
            **clean,
        }
        for name in set(values) - set(clean):
            keys.pop(name, None)
        servers.pop(identity, None)
        if keys:
            servers[identity] = {
                "source": server.source.value,
                "server": server.server_id,
                "keys": keys,
            }

    _mutate(change)


def forget_keys(source: McpServerSource, server_id: str) -> None:
    """Drop every key of a server that was removed, whatever it pointed at."""

    def change(servers: dict[str, Any]) -> None:
        for identity, entry in tuple(servers.items()):
            if (
                isinstance(entry, dict)
                and entry.get("source") == source.value
                and entry.get("server") == server_id
            ):
                del servers[identity]

    if _path().is_file():
        _mutate(change)


def _mutate(change) -> None:
    path = _path()
    with exclusive_file_lock(path.with_suffix(".json.lock")):
        payload = read_store(path)
        change(payload["servers"])
        write_store(path, payload)


def _path() -> Path:
    return auth_directory() / "mcp-keys.json"


def _identity(
    source: McpServerSource, server_id: str, definition: McpServerDefinition
) -> str:
    target = definition.url or definition.command or ""
    return hashlib.sha256(
        "\0".join((source.value, server_id, definition.type, target)).encode()
    ).hexdigest()


__all__ = [
    "forget_keys",
    "needed_keys",
    "save_keys",
    "server_environment",
    "stored_keys",
]
