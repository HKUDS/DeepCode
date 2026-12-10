"""Extract durable memories from a finished run.

``memory_selector`` reads the index and picks notes for a request; this is the
other half — it looks at what the run actually did and proposes notes worth
keeping. The side query is injected (same contract as the selector), so the
loop layer never chooses a provider.

Design constraints, learned from a system that had to be switched off:

* **Selection is authoritative.** The side query returns at most a few
  candidates; anything that fails validation is dropped, never guessed at.
* **Dedup by title.** A note whose title already exists in the index is not
  appended twice; the existing note is left alone rather than silently
  rewritten.
* **Bounded.** Each note body is capped, and at most ``limit`` notes are
  written per run.
* **Never fatal.** No side query, a refusal, malformed JSON or a write error
  degrade to "nothing was written"; the run's result is already decided.
* **Opt-in.** A host that does not wire ``AgentRunSpec.memory_extractor`` pays
  nothing and sees no behaviour change.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.harness.memory import memory_dir

__all__ = [
    "ExtractedMemory",
    "build_extraction_prompt",
    "extract_memories",
    "parse_extraction",
    "write_extracted",
]

_MAX_MESSAGES = 24
_MAX_MESSAGE_CHARS = 2_000
_MAX_BODY_CHARS = 2_000
_MAX_TITLE_CHARS = 120
_DEFAULT_LIMIT = 3

_SYSTEM = (
    "You extract durable memories from a finished coding session. Return only "
    "facts that will still matter in a later session: a decision and its "
    "reason, a project convention, a gotcha that cost time, or a user "
    "preference. Do not record status reports, what was built, or anything "
    "already obvious from the code. If nothing qualifies, return an empty "
    "list."
)


def _schema_hint(limit: int) -> str:
    return (
        'Reply with JSON: {"memories": [{"title": "...", "body": "...", '
        '"tags": ["..."]}]}. At most %d entries, each body under %d characters.'
        % (max(1, limit), _MAX_BODY_CHARS)
    )


@dataclass(frozen=True, slots=True)
class ExtractedMemory:
    title: str
    body: str
    tags: tuple[str, ...] = ()


def _message_text(message: Mapping[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(parts)
    return ""


def build_extraction_prompt(
    messages: Sequence[Mapping[str, Any]],
    *,
    limit: int = _DEFAULT_LIMIT,
    session_key: str | None = None,
) -> str:
    """The user-content half of the side query (the system prompt is constant).

    Only user and assistant text is included: tool results are large, mostly
    mechanical, and already summarised by whatever the assistant said about
    them.
    """
    lines: list[str] = []
    if session_key:
        lines.append(f"Session: {session_key}")
    lines.append(_schema_hint(limit))
    lines.append("")
    lines.append("Transcript:")
    for message in messages[-_MAX_MESSAGES:]:
        role = message.get("role")
        if role not in ("user", "assistant"):
            continue
        text = _message_text(message).strip()
        if not text:
            continue
        lines.append(f"[{role}] {text[:_MAX_MESSAGE_CHARS]}")
    return "\n".join(lines)


def parse_extraction(raw: Any, *, limit: int = _DEFAULT_LIMIT) -> list[ExtractedMemory]:
    """Validate the side query's answer; anything shape-invalid is dropped."""
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
            text = re.sub(r"\n?```$", "", text).strip()
        try:
            raw = json.loads(text)
        except (TypeError, ValueError):
            return []
    if not isinstance(raw, Mapping):
        return []
    items = raw.get("memories")
    if not isinstance(items, list):
        return []
    memories: list[ExtractedMemory] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, Mapping):
            continue
        title = " ".join(str(item.get("title") or "").split())[:_MAX_TITLE_CHARS]
        body = str(item.get("body") or "").strip()[:_MAX_BODY_CHARS]
        if not title or not body:
            continue
        key = title.casefold()
        if key in seen:
            continue
        tags = item.get("tags")
        tag_tuple = (
            tuple(str(tag).strip() for tag in tags if str(tag).strip())
            if isinstance(tags, list)
            else ()
        )
        memories.append(ExtractedMemory(title=title, body=body, tags=tag_tuple))
        seen.add(key)
        if len(memories) >= max(1, limit):
            break
    return memories


def _slug(title: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")
    return cleaned[:48] or "memory"


def _existing_pointer_targets(index: Path) -> set[str]:
    try:
        text = index.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    targets: set[str] = set()
    for line in text.splitlines():
        match = re.search(r"\]\(([^)]+)\)", line)
        if match:
            targets.add(match.group(1))
    return targets


def write_extracted(
    workspace: str | Path,
    memories: Sequence[ExtractedMemory],
    *,
    session_key: str | None = None,
) -> list[Path]:
    """Write new notes and append pointers; existing titles are skipped.

    Returns the files written. A note whose title already has a pointer is not
    rewritten: silently replacing a curated note with a freshly extracted one
    is how a memory store loses the knowledge its owner trusted.
    """
    if not memories:
        return []
    root = memory_dir(workspace)
    root.mkdir(parents=True, exist_ok=True)
    index = root / "MEMORY.md"
    existing = _existing_pointer_targets(index)
    existing_titles = {
        Path(target).stem.casefold() for target in existing if target.endswith(".md")
    }
    written: list[Path] = []
    pointers: list[str] = []
    for memory in memories:
        slug = _slug(memory.title)
        if slug.casefold() in existing_titles:
            continue
        target = root / f"{slug}.md"
        counter = 2
        while target.exists():
            target = root / f"{slug}-{counter}.md"
            counter += 1
        body = [f"# {memory.title}", "", memory.body]
        if memory.tags:
            body.extend(["", "Tags: " + ", ".join(memory.tags)])
        if session_key:
            body.extend(["", f"Session: {session_key}"])
        try:
            target.write_text("\n".join(body).rstrip() + "\n", encoding="utf-8")
        except OSError:
            continue
        written.append(target)
        hook = (
            memory.body.splitlines()[0].strip()[: _MAX_TITLE_CHARS // 2]
            if memory.body
            else ""
        )
        pointers.append(f"- [{memory.title}]({target.name}) — {hook}")
        existing_titles.add(slug.casefold())
    if pointers:
        try:
            current = index.read_text(encoding="utf-8", errors="replace")
        except OSError:
            current = "# Memory\n"
        if current and not current.endswith("\n"):
            current += "\n"
        index.write_text(current + "\n".join(pointers) + "\n", encoding="utf-8")
    return written


async def extract_memories(
    messages: Sequence[Mapping[str, Any]],
    side_query: Callable[[str, str], Awaitable[Any]],
    workspace: str | Path,
    *,
    limit: int = _DEFAULT_LIMIT,
    session_key: str | None = None,
) -> list[Path]:
    """Ask the side query for memories, then write the valid ones."""
    if not messages:
        return []
    prompt = build_extraction_prompt(messages, limit=limit, session_key=session_key)
    try:
        raw = await side_query(_SYSTEM, prompt)
    except Exception:  # noqa: BLE001 - extraction is optional by design
        return []
    memories = parse_extraction(raw, limit=limit)
    if not memories:
        return []
    try:
        return write_extracted(workspace, memories, session_key=session_key)
    except Exception:  # noqa: BLE001 - a write failure must not fail the run
        return []
