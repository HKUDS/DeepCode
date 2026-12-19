"""Durable session handoff summaries.

The memory tool writes a topic; this helper writes the one topic a long
session should always leave behind: what happened, what is still open, and
where the next session should look. It also adds the pointer to ``MEMORY.md``
so the summary is discoverable without loading it into every prompt.

The index is a pointer index when the workspace already uses that format;
any other content is preserved and the new pointer is appended. Writes are
atomic, and the summary filename is derived from the title with a timestamp,
never from a path the caller supplies.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path

from core.harness.memory import MemoryPointer, memory_dir, parse_memory_pointer

_INDEX_FILE = "MEMORY.md"
_MAX_TITLE = 120
_MAX_HOOK = 100


def _slug(title: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")
    return cleaned[:48] or "session"


def _hook(summary: str) -> str:
    for line in summary.splitlines():
        text = line.strip()
        if text:
            return text[:_MAX_HOOK]
    return "Session summary"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _update_index(memory: Path, pointer: MemoryPointer) -> None:
    index = memory / _INDEX_FILE
    try:
        existing = index.read_text(encoding="utf-8", errors="replace")
    except OSError:
        existing = "# DEEPCODE 记忆索引\n"
    lines = [
        line
        for line in existing.splitlines()
        if not (
            (candidate := parse_memory_pointer(line)) is not None
            and candidate.target == pointer.target
        )
    ]
    while lines and not lines[-1].strip():
        lines.pop()
    lines.append(pointer.render())
    _atomic_write(index, "\n".join(lines).rstrip() + "\n")


def write_session_summary(
    workspace: str | Path,
    *,
    title: str,
    summary: str,
    tags: list[str] | tuple[str, ...] | None = None,
    session_key: str | None = None,
) -> Path:
    """Write a summary topic and add its pointer to ``MEMORY.md``."""
    clean_title = " ".join(str(title or "").split())[:_MAX_TITLE]
    clean_summary = str(summary or "").strip()
    if not clean_title:
        raise ValueError("title is required")
    if not clean_summary:
        raise ValueError("summary is required")

    memory = memory_dir(workspace)
    memory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    base = f"session-{stamp}-{_slug(clean_title)}"
    target = memory / f"{base}.md"
    counter = 2
    while target.exists():
        target = memory / f"{base}-{counter}.md"
        counter += 1

    tag_list = [str(tag).strip() for tag in (tags or ()) if str(tag).strip()]
    body = [f"# {clean_title}", "", clean_summary]
    if tag_list:
        body.extend(["", "Tags: " + ", ".join(tag_list)])
    if session_key:
        body.extend(["", f"Session: {session_key}"])
    _atomic_write(target, "\n".join(body).rstrip() + "\n")

    pointer = MemoryPointer(
        title=clean_title,
        target=target.name,
        hook=_hook(clean_summary),
    )
    _update_index(memory, pointer)
    return target


__all__ = ["write_session_summary"]
