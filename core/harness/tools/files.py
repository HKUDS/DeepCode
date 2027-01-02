"""Native read / write / edit file tools (P2).

Built on the kernel's ``Tool`` base class. Paths resolve against a workspace
root; write and edit refuse to escape it (defense in depth on top of the P1
permission seam). Edit uses the nine-strategy fuzzy replacer so exact-string
edits survive whitespace/indentation drift.

Tools return errors as data (an ``"Error: ..."`` string) rather than raising,
matching the kernel contract so a bad edit never aborts the loop.
"""

from __future__ import annotations

import asyncio
import codecs
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from core.agent_runtime.tools.base import Tool, ToolResult, tool_parameters
from core.harness.permissions import is_user_settings_path
from core.harness.tools.diagnostics import format_diagnostics, run_diagnostics
from core.harness.tools.replace import ReplaceError, replace
from core.providers.pictures import (
    MAX_PICTURE_BYTES,
    PICTURE_NOT_SHOWN,
    TOOL_PICTURE,
    picture_type,
    picture_url,
)

# Read limits (mirror the proven opencode defaults).
_DEFAULT_READ_LIMIT = 2000
_MAX_LINE_CHARS = 2000
_MAX_READ_BYTES = 256 * 1024


def _resolve(workspace: str, file_path: str) -> Path:
    base = Path(workspace)
    p = Path(os.path.expanduser(file_path))
    return (p if p.is_absolute() else base / p).resolve()


def _special_refusal(target: Path, shown: str) -> str | None:
    """Why ``target`` is not opened, when it is a pipe or a device.

    A pipe keeps whoever opens it waiting and ``/dev/zero`` never ends, and a
    project can hold a link to one.
    """
    if target.is_file() or target.is_dir() or not target.exists():
        return None
    return f"Error: {shown} is a pipe or a device, not a file."


def _change_refusal(target: Path, shown: str) -> str | None:
    """Why ``target`` may not be changed: no ordinary file, or the user's settings.

    The settings file holds the user's permission rules, so no file tool writes it
    under any access preset (see ``permissions.is_user_settings_path``). The
    question is asked here, of the resolved path a tool is about to open, so
    no spelling of the path gets around it.
    """
    if refusal := _special_refusal(target, shown):
        return refusal
    if not is_user_settings_path(str(target)):
        return None
    return (
        f"Error: refusing to change {shown}: it is the user's DeepCode settings "
        "file, which holds their permission rules. Only the user changes it, in "
        "Settings or with the deepcode commands."
    )


def _is_binary(target: Path) -> bool:
    """Whether the file starts like a picture or another binary file.

    Text holds no NUL byte, except UTF-16: there it is a byte of every
    ASCII letter, with or without a byte order mark at the start.
    """
    with target.open("rb") as f:
        head = f.read(8192)
    return (
        b"\0" in head
        and not head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
        and any(head[::2])
        and any(head[1::2])
    )


def _read_picture(target: Path, shown: str) -> str:
    """The picture in a binary file, for the model to see."""
    with target.open("rb") as f:
        data = f.read(MAX_PICTURE_BYTES + 1)
    media_type = picture_type(data)
    if media_type is None:
        return (
            f"Error: {shown} is a picture or another binary file, "
            "not text, so its content cannot be shown to you."
        )
    if len(data) > MAX_PICTURE_BYTES:
        return (
            f"Error: {shown} is too large a picture to show you "
            f"({target.stat().st_size / 1e6:.1f} MB, at most "
            f"{MAX_PICTURE_BYTES / 1e6:.2f} MB). Make a smaller copy, for "
            "example 2000 pixels wide, and read that."
        )
    # Starts with a fixed word: a result that starts with "Error" is an error.
    return ToolResult(
        f"Picture {shown} ({media_type}, {len(data):,} bytes). {PICTURE_NOT_SHOWN}",
        metadata={TOOL_PICTURE: picture_url(media_type, data)},
    )


def _read_window(
    target: Path, offset: int, limit: int
) -> tuple[list[str], int, bool, bool]:
    """Numbered lines from ``offset``, streamed from the start of the file.

    Returns ``(lines, lines_seen, more, capped)``: ``more`` when lines follow
    the window, ``capped`` when the output budget cut it short. An overlong
    line is read in pieces and only its start kept, so memory stays bounded.
    """
    out: list[str] = []
    size = 0
    lineno = 0
    at_line_start = True
    with target.open("rb") as f:
        for chunk in iter(lambda: f.readline(_MAX_READ_BYTES), b""):
            starts_line, at_line_start = at_line_start, chunk.endswith(b"\n")
            if not starts_line:
                continue  # the rest of an overlong line
            lineno += 1
            if lineno < offset:
                continue
            if len(out) >= limit:
                return out, lineno, True, False
            line = chunk.decode("utf-8", errors="replace").removesuffix("\n")
            if len(line) > _MAX_LINE_CHARS:
                line = line[:_MAX_LINE_CHARS] + "… [truncated]"
            entry = f"{lineno}: {line}"
            size += len(entry.encode("utf-8")) + 1
            if size > _MAX_READ_BYTES:
                return out, lineno, True, True
            out.append(entry)
    return out, lineno, False, False


def _within(workspace: str, target: Path) -> bool:
    try:
        target.relative_to(Path(workspace).resolve())
        return True
    except ValueError:
        return False


@contextmanager
def _fenced_parent(workspace: str, target: Path, *, create_parents: bool = False):
    """Open beneath the workspace without following a swapped directory link."""
    root = Path(workspace).resolve()
    try:
        relative = target.relative_to(root)
    except ValueError as exc:
        raise PermissionError(f"path left workspace: {target}") from exc
    if not relative.parts:
        raise IsADirectoryError(target)

    if (
        all(hasattr(os, flag) for flag in ("O_NOFOLLOW", "O_DIRECTORY"))
        and os.open in os.supports_dir_fd
    ):
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        if create_parents:
            root.mkdir(parents=True, exist_ok=True)
        root_fd = os.open(root, directory_flags)
        parent_fd = root_fd
        try:
            for part in relative.parts[:-1]:
                try:
                    next_fd = os.open(part, directory_flags, dir_fd=parent_fd)
                except FileNotFoundError:
                    if not create_parents:
                        raise
                    try:
                        os.mkdir(part, dir_fd=parent_fd)
                    except FileExistsError:
                        # A concurrent creator may have won. The open below
                        # still rejects a symlink in its place.
                        pass
                    next_fd = os.open(part, directory_flags, dir_fd=parent_fd)
                if parent_fd != root_fd:
                    os.close(parent_fd)
                parent_fd = next_fd
            yield parent_fd
            return
        finally:
            if parent_fd != root_fd:
                os.close(parent_fd)
            os.close(root_fd)

    # Platforms without directory-relative opens still recheck at the actual
    # open site, narrowing the interval after the earlier workspace check.
    if not _within(workspace, Path(os.path.realpath(target))):
        raise PermissionError(f"path left workspace: {target}")
    if create_parents:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not _within(workspace, Path(os.path.realpath(target))):
            raise PermissionError(f"path left workspace: {target}")
    yield None


def _open_fenced(
    workspace: str,
    target: Path,
    mode: str,
    *,
    create_parents: bool = False,
    newline: str | None = None,
):
    with _fenced_parent(workspace, target, create_parents=create_parents) as parent_fd:
        if parent_fd is None:
            return target.open(mode, encoding="utf-8", newline=newline)
        flags = {
            "r": os.O_RDONLY,
            "r+": os.O_RDWR,
            "w": os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
        }[mode]
        fd = os.open(target.name, flags | os.O_NOFOLLOW, 0o666, dir_fd=parent_fd)
        try:
            return os.fdopen(fd, mode, encoding="utf-8", newline=newline)
        except BaseException:
            os.close(fd)
            raise


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Path to the file (relative to the workspace or absolute).",
            },
            "offset": {
                "type": "integer",
                "description": "1-indexed line to start reading from (default 1).",
            },
            "limit": {
                "type": "integer",
                "description": f"Max lines to read (default {_DEFAULT_READ_LIMIT}).",
            },
        },
        "required": ["file_path"],
    }
)
class ReadTool(Tool):
    """Read a file, returning line-numbered content (``<lineno>: <text>``)."""

    def __init__(self, workspace: str):
        self._workspace = str(workspace)

    @property
    def name(self) -> str:
        return "read"

    @property
    def description(self) -> str:
        return (
            "Read a file and return its contents with line numbers "
            "(`<lineno>: <text>`). Supports offset/limit for large files; "
            "long lines are truncated. A PNG, JPEG, GIF or WebP file is shown "
            "to you as a picture."
        )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        file_path = kwargs.get("file_path", "")
        offset = max(1, int(kwargs.get("offset") or 1))
        limit = max(1, int(kwargs.get("limit") or _DEFAULT_READ_LIMIT))
        # Streaming to a far offset of a large file takes a while: not on the
        # event loop, which the service shares with every other session.
        return await asyncio.to_thread(self._read, file_path, offset, limit)

    def _read(self, file_path: str, offset: int, limit: int) -> str:
        target = _resolve(self._workspace, file_path)
        if not target.exists():
            return f"Error: file not found: {file_path}"
        if target.is_dir():
            entries = sorted(
                p.name + ("/" if p.is_dir() else "") for p in target.iterdir()
            )
            return f"Directory {file_path}:\n" + "\n".join(entries)
        if refusal := _special_refusal(target, file_path):
            return refusal
        try:
            if _is_binary(target):
                return _read_picture(target, file_path)
            out, lines_seen, more, capped = _read_window(target, offset, limit)
        except OSError as exc:
            return f"Error: could not read {file_path}: {exc}"

        if not out:
            if lines_seen == 0:
                return "(empty file)"
            return (
                f"Error: offset {offset} is past the end of {file_path} "
                f"({lines_seen} lines)"
            )
        result = "\n".join(out)
        next_line = offset + len(out)
        if capped:
            result += (
                f"\n… [output capped at {_MAX_READ_BYTES // 1024} KB; "
                f"use offset={next_line} to continue]"
            )
        elif more:
            result += f"\n… [more lines; use offset={next_line} to continue]"
        return result


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Path to write (relative to the workspace or absolute).",
            },
            "content": {"type": "string", "description": "Full file content to write."},
        },
        "required": ["file_path", "content"],
    }
)
class WriteTool(Tool):
    """Create or overwrite a file with the given content."""

    def __init__(
        self,
        workspace: str,
        diagnostics=run_diagnostics,
        *,
        allow_outside_workspace: bool = False,
    ):
        self._workspace = str(workspace)
        # Injected async post-write checker (default: the declarative
        # registry). Pass one that returns [] to disable; a fake in tests to
        # assert wiring.
        self._diagnostics = diagnostics
        self._allow_outside_workspace = allow_outside_workspace

    @property
    def name(self) -> str:
        return "write"

    @property
    def description(self) -> str:
        scope = (
            " Absolute paths outside the workspace are allowed by Full Access."
            if self._allow_outside_workspace
            else ""
        )
        return (
            "Write content to a file, creating parent directories as needed. "
            f"Overwrites an existing file. Use edit for targeted changes.{scope}"
        )

    async def execute(self, **kwargs: Any) -> Any:
        file_path = kwargs.get("file_path", "")
        content = kwargs.get("content", "")
        target = _resolve(self._workspace, file_path)
        if not self._allow_outside_workspace and not _within(self._workspace, target):
            return (
                f"Error: refusing to write outside the workspace: {file_path}. "
                "Writes are fenced to the workspace directory."
            )
        if refusal := _change_refusal(target, file_path):
            return refusal
        try:
            if self._allow_outside_workspace:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            else:
                with _open_fenced(
                    self._workspace, target, "w", create_parents=True
                ) as output:
                    output.write(content)
        except OSError as exc:
            return f"Error: could not write {file_path}: {exc}"
        result = f"Wrote {len(content)} bytes to {file_path}"
        report = format_diagnostics(await self._diagnostics(str(target)))
        return f"{result}\n\n{report}" if report else result


def _replace_keeping_line_endings(
    content: str, old_string: str, new_string: str, replace_all: bool
) -> str:
    """``replace`` on ``content`` as read with ``newline=""``.

    A file that uses CRLF throughout is matched in its LF form, so an
    old_string written with ``\\n`` still matches exactly, and the result goes
    back with CRLF on every line, the replaced ones included. Any other file
    is edited as it is, so lines outside the edit keep their own endings.
    """
    if "\r\n" not in content or content.count("\r\n") != content.count("\n"):
        return replace(content, old_string, new_string, replace_all)
    updated = replace(
        content.replace("\r\n", "\n"),
        old_string.replace("\r\n", "\n"),
        new_string.replace("\r\n", "\n"),
        replace_all,
    )
    return updated.replace("\n", "\r\n")


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "Path to the file to edit.",
            },
            "old_string": {
                "type": "string",
                "description": "The exact text to replace (include enough surrounding context to be unique).",
            },
            "new_string": {
                "type": "string",
                "description": "The replacement text (must differ from old_string).",
            },
            "replace_all": {
                "type": "boolean",
                "description": "Replace every occurrence (default false).",
            },
        },
        "required": ["file_path", "old_string", "new_string"],
    }
)
class EditTool(Tool):
    """Replace ``old_string`` with ``new_string`` using fuzzy matching."""

    def __init__(
        self,
        workspace: str,
        diagnostics=run_diagnostics,
        *,
        allow_outside_workspace: bool = False,
    ):
        self._workspace = str(workspace)
        self._diagnostics = diagnostics
        self._allow_outside_workspace = allow_outside_workspace

    @property
    def name(self) -> str:
        return "edit"

    @property
    def description(self) -> str:
        scope = (
            " Absolute paths outside the workspace are allowed by Full Access."
            if self._allow_outside_workspace
            else ""
        )
        return (
            "Edit a file by replacing old_string with new_string. Matching is "
            "resilient to whitespace/indentation drift; provide enough context "
            f"for old_string to be unique, or set replace_all.{scope}"
        )

    async def execute(self, **kwargs: Any) -> Any:
        file_path = kwargs.get("file_path", "")
        old_string = kwargs.get("old_string", "")
        new_string = kwargs.get("new_string", "")
        replace_all = bool(kwargs.get("replace_all", False))

        target = _resolve(self._workspace, file_path)
        if not self._allow_outside_workspace and not _within(self._workspace, target):
            return (
                f"Error: refusing to edit outside the workspace: {file_path}. "
                "Edits are fenced to the workspace directory."
            )
        if refusal := _change_refusal(target, file_path):
            return refusal
        try:
            # newline="" reads and writes line endings as they are: text mode
            # would turn every CRLF into LF on read and every LF into the
            # platform's ending on write, rewriting lines the edit never touched.
            opened = (
                target.open("r+", encoding="utf-8", newline="")
                if self._allow_outside_workspace
                else _open_fenced(self._workspace, target, "r+", newline="")
            )
            with opened:
                content = opened.read()
                updated = _replace_keeping_line_endings(
                    content, old_string, new_string, replace_all
                )
                opened.seek(0)
                opened.write(updated)
                opened.truncate()
        except FileNotFoundError:
            return (
                f"Error: file not found: {file_path}. Use write to create a new file."
            )
        except ReplaceError as exc:
            return f"Error: {exc}"
        except ValueError as exc:
            return f"Error: {exc}"
        except OSError as exc:
            return f"Error: could not write {file_path}: {exc}"

        occurrences = 1
        if replace_all:
            # Report how many were changed for transparency.
            occurrences = content.count(old_string) or "multiple"
        result = f"Edited {file_path} ({occurrences} replacement(s))."
        report = format_diagnostics(await self._diagnostics(str(target)))
        return f"{result}\n\n{report}" if report else result
