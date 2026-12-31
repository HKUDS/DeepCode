"""Claude-Code-compatible project prompt commands (``.claude/commands``).

A command is a Markdown file whose body becomes a prompt. Subdirectories
namespace with ``:`` (``frontend/component.md`` → ``/frontend:component``) and
optional YAML frontmatter supplies ``description`` / ``argument-hint``.

User commands load from ``~/.claude/commands`` (``CLAUDE_CONFIG_DIR`` wins).
Project commands (``.claude/commands`` and ``.deepcode/commands``) load only
for a trusted project: a command body is model input, so an untrusted checkout
must not be able to inject one. Built-in commands always win a name collision.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_FRONTMATTER = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)
_FIELD = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")
_PLACEHOLDER = re.compile(r"\$(ARGUMENTS|[1-9])\b")
_ARG = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')


class CustomCommand:
    __slots__ = ("name", "description", "argument_hint", "prompt", "source_path")

    def __init__(
        self,
        name: str,
        description: str,
        prompt: str,
        source_path: Path,
        argument_hint: str | None = None,
    ) -> None:
        self.name = name
        self.description = description
        self.prompt = prompt
        self.argument_hint = argument_hint
        self.source_path = source_path


def _parse_command(path: Path, name: str) -> CustomCommand | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    description = ""
    argument_hint: str | None = None
    body = text
    match = _FRONTMATTER.match(text)
    if match is not None:
        body = text[match.end() :]
        for line in match.group(1).splitlines():
            field = _FIELD.match(line.strip())
            if field is None:
                continue
            key = field.group(1).lower()
            value = field.group(2).strip().strip("\"'")
            if key == "description":
                description = value
            elif key in {"argument-hint", "argument_hint"}:
                argument_hint = value
    body = body.strip()
    if not body:
        return None
    return CustomCommand(name, description, body, path, argument_hint)


def _commands_from(root: Path, seen: set[str], into: dict[str, CustomCommand]) -> None:
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*.md")):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        name = ":".join(relative.with_suffix("").parts)
        if not name or name in seen:
            continue
        command = _parse_command(path, name)
        if command is None:
            continue
        seen.add(name)
        into[name] = command


def load_custom_commands(
    workspace: str | os.PathLike[str] | None,
    *,
    trusted: bool = False,
    home: str | os.PathLike[str] | None = None,
) -> dict[str, CustomCommand]:
    """All available commands, user first so user commands win collisions."""
    commands: dict[str, CustomCommand] = {}
    seen: set[str] = set()
    home_dir = Path(home) if home is not None else Path.home()
    override = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    config_dir = (
        Path(os.path.expanduser(override)) if override else home_dir / ".claude"
    )
    _commands_from(config_dir / "commands", seen, commands)
    if trusted and workspace is not None:
        ws = Path(workspace)
        _commands_from(ws / ".claude" / "commands", seen, commands)
        _commands_from(ws / ".deepcode" / "commands", seen, commands)
    return commands


def _split_arguments(text: str) -> list[str]:
    return [a or b or c for a, b, c in _ARG.findall(text)]


def expand_command(
    text: str,
    workspace: str | os.PathLike[str] | None,
    *,
    trusted: bool = False,
    home: str | os.PathLike[str] | None = None,
) -> str | None:
    """Expand ``/name args`` to its prompt body, or ``None`` if not custom."""
    if not text.startswith("/"):
        return None
    body = text[1:]
    name, _, arguments = body.partition(" ")
    if not name:
        return None
    command = load_custom_commands(workspace, trusted=trusted, home=home).get(name)
    if command is None:
        return None
    args = _split_arguments(arguments)
    has_placeholder = _PLACEHOLDER.search(command.prompt) is not None
    prompt = command.prompt.replace("$ARGUMENTS", arguments.strip())
    prompt = re.sub(
        r"\$([1-9])\b",
        lambda match: (
            args[int(match.group(1)) - 1] if int(match.group(1)) <= len(args) else ""
        ),
        prompt,
    )
    if not has_placeholder and arguments.strip():
        prompt = f"{prompt}\n\n{arguments.strip()}"
    return prompt


__all__ = ["CustomCommand", "expand_command", "load_custom_commands"]
