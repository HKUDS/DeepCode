"""Output styles: Markdown prompt fragments selected by name.

An output style is a Markdown file with optional YAML frontmatter::

    ---
    name: Explanatory
    description: Adds educational insight alongside the work
    keep-coding-instructions: true
    ---
    <style instructions>

Files are discovered in ``$CLAUDE_CONFIG_DIR/output-styles`` (or
``~/.claude/output-styles``) and, for trusted workspaces, in
``<workspace>/.claude/output-styles`` plus the native
``<workspace>/.deepcode/output-styles``. A project file wins a name collision
with a user file; both win over the built-ins.

The selection is the ``outputStyle`` key in the Claude settings files (user
first, then a trusted project; the later value wins), so a choice made for
Claude Code applies here too. ``default`` means "no style".

Composition deliberately differs from a plain replace: this agent never drops
its base instructions (tool contracts, security posture, reporting rules).
``keep-coding-instructions: true`` appends the style after the base; ``false``
places it before the base so the style leads without removing the safeguards.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

OUTPUT_STYLE_SETTING = "outputStyle"

_FRONTMATTER_RE = re.compile(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n?", re.DOTALL)

_EXPLANATORY_PROMPT = """\
You are in Explanatory mode: do the work, then teach alongside it.

- After finishing a task, briefly explain the approach you took, the trade-offs
  you weighed, and why this solution fits this codebase.
- While working, share a short insight when you discover something non-obvious:
  an unexpected constraint, a subtle bug, or a pattern worth reusing.
- When you choose between alternatives, say what you chose and why in one or
  two sentences.
- Keep explanations concrete and tied to the code you just touched, not general
  theory. Never let commentary slow down the actual work."""

_LEARNING_PROMPT = """\
You are in Learning mode: the user wants to learn by doing, not by watching.

- Work like a pair programmer. Break the task into small steps and invite the
  user to write key pieces themselves.
- Leave `TODO(human)` comments with a short hint where the user should
  implement a piece, and explain how you will verify their work.
- When a guess or prediction would help understanding, ask for one before
  revealing the solution.
- Do not silently fill in the parts you asked the user to write; revisit them
  with the user.
- Keep the normal coding workflow (tools, safety, honest reporting) intact."""


@dataclass(frozen=True, slots=True)
class OutputStyle:
    """One discovered output style."""

    name: str
    description: str
    prompt: str
    keep_coding_instructions: bool
    source: str


class OutputStyleError(ValueError):
    """The requested style does not exist."""


def builtin_output_styles() -> tuple[OutputStyle, ...]:
    return (
        OutputStyle(
            name="default",
            description="DeepCode's default behaviour",
            prompt="",
            keep_coding_instructions=True,
            source="built-in",
        ),
        OutputStyle(
            name="Explanatory",
            description="Adds educational insight alongside the work",
            prompt=_EXPLANATORY_PROMPT,
            keep_coding_instructions=True,
            source="built-in",
        ),
        OutputStyle(
            name="Learning",
            description="Learn by doing, with guided hands-on steps",
            prompt=_LEARNING_PROMPT,
            keep_coding_instructions=True,
            source="built-in",
        ),
    )


def _parse_style(path: Path) -> OutputStyle | None:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        logger.debug("output style %s is unreadable: %s", path, exc)
        return None
    match = _FRONTMATTER_RE.match(text)
    data: dict = {}
    body = text
    if match is not None:
        try:
            parsed = yaml.safe_load(match.group(1))
        except yaml.YAMLError as exc:
            logger.debug("output style %s has invalid frontmatter: %s", path, exc)
            return None
        if isinstance(parsed, dict):
            data = parsed
        body = text[match.end() :]
    prompt = body.strip()
    if not prompt:
        return None
    raw_name = data.get("name")
    name = (
        raw_name.strip()
        if isinstance(raw_name, str) and raw_name.strip()
        else path.stem
    )
    description = data.get("description")
    keep = data.get(
        "keep-coding-instructions", data.get("keep_coding_instructions", False)
    )
    return OutputStyle(
        name=name,
        description=description.strip() if isinstance(description, str) else "",
        prompt=prompt,
        keep_coding_instructions=keep is True,
        source=str(path),
    )


def _config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))


def _style_dirs(workspace: str | None, *, project_trusted: bool) -> list[Path]:
    dirs = [_config_dir() / "output-styles"]
    if project_trusted and workspace:
        root = Path(workspace)
        dirs.append(root / ".claude" / "output-styles")
        dirs.append(root / ".deepcode" / "output-styles")
    return dirs


def load_output_styles(
    workspace: str | None,
    *,
    project_trusted: bool = False,
) -> dict[str, OutputStyle]:
    """Every available style, keyed by casefolded name; later roots win."""
    styles: dict[str, OutputStyle] = {
        style.name.casefold(): style for style in builtin_output_styles()
    }
    for directory in _style_dirs(workspace, project_trusted=project_trusted):
        try:
            entries = sorted(directory.glob("*.md"))
        except OSError:
            continue
        for path in entries:
            style = _parse_style(path)
            if style is None:
                continue
            styles[style.name.casefold()] = style
    return styles


def _read_json(path: Path) -> dict | None:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    if not raw.strip():
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _settings_paths(
    workspace: str | None, *, project_trusted: bool
) -> tuple[list[Path], list[Path]]:
    user = [_config_dir() / "settings.json"]
    project: list[Path] = []
    if project_trusted and workspace:
        project = [Path(workspace) / ".claude" / "settings.json"]
    return user, project


def selected_output_style_name(
    workspace: str | None, *, project_trusted: bool = False
) -> str | None:
    """The configured style name, or ``None`` when nothing selects one."""
    user_paths, project_paths = _settings_paths(
        workspace, project_trusted=project_trusted
    )
    selected: str | None = None
    for path in [*user_paths, *project_paths]:
        data = _read_json(path)
        if data is None:
            continue
        value = data.get(OUTPUT_STYLE_SETTING)
        if isinstance(value, str) and value.strip():
            selected = value.strip()
    return selected


def resolve_output_style(
    workspace: str | None,
    *,
    project_trusted: bool = False,
    name: str | None = None,
) -> OutputStyle:
    """Resolve the selected style; ``default`` (empty prompt) when unset."""
    styles = load_output_styles(workspace, project_trusted=project_trusted)
    wanted = (name or "").strip() or selected_output_style_name(
        workspace, project_trusted=project_trusted
    )
    key = (wanted or "default").casefold()
    style = styles.get(key)
    if style is None:
        available = ", ".join(style.name for style in styles.values())
        raise OutputStyleError(
            f"unknown output style: {wanted!r} (available: {available})"
        )
    return style


def compose_system_prompt(base_prompt: str, style: OutputStyle) -> str:
    """Apply ``style`` to ``base_prompt`` without dropping the base.

    A style never removes the base instructions: it is appended when
    ``keep_coding_instructions`` is true, and placed first otherwise.
    """
    prompt = str(style.prompt or "").strip()
    base = str(base_prompt or "").strip()
    if not prompt:
        return base
    if not base:
        return prompt
    if style.keep_coding_instructions:
        return f"{base}\n\n{prompt}"
    return f"{prompt}\n\n{base}"


__all__ = [
    "OUTPUT_STYLE_SETTING",
    "OutputStyle",
    "OutputStyleError",
    "builtin_output_styles",
    "compose_system_prompt",
    "load_output_styles",
    "resolve_output_style",
    "selected_output_style_name",
]
