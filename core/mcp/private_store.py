"""The private JSON files that hold MCP sign-ins and API keys."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from core.private_storage import (
    ensure_private_directory,
    open_existing_private_file,
    open_private_file,
)

_STORE_VERSION = 1


def auth_directory() -> Path:
    configured = os.environ.get("DEEPCODE_HOME")
    home = Path(configured).expanduser() if configured else Path.home() / ".deepcode"
    return home / "auth"


def _empty() -> dict[str, Any]:
    return {"version": _STORE_VERSION, "servers": {}, "generations": {}}


def read_store(path: Path) -> dict[str, Any]:
    try:
        descriptor = open_existing_private_file(path)
    except FileNotFoundError:
        return _empty()
    try:
        with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
            value = json.load(handle)
    except (json.JSONDecodeError, OSError, TypeError):
        return _empty()
    if not isinstance(value, dict) or value.get("version", 1) != _STORE_VERSION:
        return _empty()
    servers = value.get("servers")
    generations = value.get("generations")
    if not isinstance(servers, dict) or not isinstance(generations, dict):
        return _empty()
    return {"version": _STORE_VERSION, "servers": servers, "generations": generations}


def write_store(path: Path, value: dict[str, Any]) -> None:
    ensure_private_directory(path.parent)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    descriptor = open_private_file(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    try:
        payload = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


__all__ = ["auth_directory", "read_store", "write_store"]
