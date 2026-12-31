"""Golden snapshots of the model-visible request window.

The runner has behavioral tests, but nothing pins the *shape* of what the
model sees: a system-prompt edit, a tool-schema change, or a compaction-prefix
change would pass them. This harness normalizes volatile values and renders
messages + tools in a stable order.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

SNAPSHOT_DIR = Path(__file__).resolve().parents[1] / "snapshots"

_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_TOOL_CALL_RE = re.compile(r"\bcall[_-][A-Za-z0-9_-]+\b")
_SESSION_RE = re.compile(r"\b(?:sess|session|thr|turn)[_-][A-Za-z0-9_-]+\b")
_WINDOWS_PATH_RE = re.compile(r"\b[A-Za-z]:\\(?:[^\\\s\"']+\\)*[^\\\s\"']*")
_POSIX_PATH_RE = re.compile(r"(?<![\w.])/(?:tmp|home|Users|var|private)/[^\s\"'`,;)]+")


def _normalize_text(text: str, workspace: str | None) -> str:
    if workspace:
        text = text.replace(workspace, "<workspace>")
        text = text.replace(workspace.replace("\\", "/"), "<workspace>")
    text = _UUID_RE.sub("<uuid>", text)
    text = _TOOL_CALL_RE.sub("<tool-call>", text)
    text = _SESSION_RE.sub("<session>", text)
    text = _WINDOWS_PATH_RE.sub("<path>", text)
    text = _POSIX_PATH_RE.sub("<path>", text)
    return text


def _normalize_value(value: Any, workspace: str | None) -> Any:
    if isinstance(value, str):
        return _normalize_text(value, workspace)
    if isinstance(value, list):
        return [_normalize_value(item, workspace) for item in value]
    if isinstance(value, dict):
        return {key: _normalize_value(item, workspace) for key, item in value.items()}
    return value


def render_request(request: dict[str, Any], workspace: str | None) -> str:
    """Render one provider request as stable, diffable text."""
    lines: list[str] = []
    for message in request.get("messages") or ():
        role = str(message.get("role", "?"))
        lines.append(f"{role}:")
        content = message.get("content")
        if isinstance(content, str):
            lines.append(_normalize_text(content, workspace))
        elif content is not None:
            lines.append(
                json.dumps(
                    _normalize_value(content, workspace),
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
        tool_calls = message.get("tool_calls")
        if tool_calls:
            lines.append(
                "tool_calls: "
                + json.dumps(
                    _normalize_value(tool_calls, workspace),
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
    tools = request.get("tools") or []
    names = sorted(
        str(tool.get("function", {}).get("name", tool.get("name", "?")))
        for tool in tools
        if isinstance(tool, dict)
    )
    lines.append("tools: " + ", ".join(names))
    if tools:
        lines.append(
            "tool_schemas: "
            + json.dumps(
                _normalize_value(tools, workspace),
                ensure_ascii=False,
                sort_keys=True,
            )
        )
    return "\n".join(lines)


def render_snapshot(
    requests: list[dict[str, Any]], workspace: str | None = None
) -> str:
    sections = [
        f"## request {index}\n{render_request(request, workspace)}"
        for index, request in enumerate(requests, start=1)
    ]
    return "\n\n".join(sections) + "\n"


def snapshot_path(name: str) -> Path:
    return SNAPSHOT_DIR / name


def compare_snapshot(name: str, actual: str) -> None:
    """Assert ``actual`` matches the stored snapshot, or update it on request."""
    path = snapshot_path(name)
    if os.environ.get("UPDATE_SNAPSHOTS") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8")
        return
    expected = path.read_text(encoding="utf-8") if path.exists() else ""
    if expected != actual:
        import difflib

        diff = "".join(
            difflib.unified_diff(
                expected.splitlines(keepends=True),
                actual.splitlines(keepends=True),
                fromfile=f"{name} (stored)",
                tofile=f"{name} (actual)",
            )
        )
        raise AssertionError(
            "model-visible context changed; review the diff and run with "
            f"UPDATE_SNAPSHOTS=1 if intended:\n{diff}"
        )
