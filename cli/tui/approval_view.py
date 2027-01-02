"""The approval card: enough to decide on, and the keys to answer with.

An approval used to show the tool's name and an internal reason. A user
asked to allow ``rm -rf build && echo removed`` or an edit needs to see the
whole command and where it runs, or the change itself, before answering.

Pure presentation over the approval view the service sends
(``request.toolName``, ``request.arguments``, ``request.reason``,
``request.sessionScope``); the only thing it reads besides is the file an
edit would change, to show the change as a diff. What a screen would hide or
obey is spelled out, and whatever is left out is counted.
"""

from __future__ import annotations

import difflib
import os
import re
from collections.abc import Mapping
from pathlib import Path

from rich.console import Console, ConsoleOptions, Group, RenderableType, RenderResult
from rich.padding import Padding
from rich.text import Text

from cli.tui import theme
from cli.tui.text import workspace_path
from core.harness.approval_scope import requested_session_target
from core.harness.permissions import is_file_edit_tool, is_shell_tool
from core.mcp.tool_baseline import visible_text

_DIFF_LINES = 40  # lines of a change shown in the normal transcript
_DIFF_LINES_VERBOSE = 400  # and in the verbose one
_LINE_CHARS = 400  # of one line, wrapped, in the normal transcript
_LINE_CHARS_VERBOSE = 4000
_READ_LIMIT_BYTES = 1_000_000  # a larger file is not read for a diff
_COMPARE_LINES = 20_000  # nor one of more lines compared with new content
_CONTEXT_LINES = 2
_INDENT = 2
_BODY_INDENT = 4
# Joiners of emoji and scripts, and the spaces of prose: normal in a file.
_FILE_TEXT = re.compile("[^\u200c\u200d\ufe0e\ufe0f\u3000\xa0]+")


def _request(approval: Mapping) -> Mapping:
    request = approval.get("request")
    return request if isinstance(request, Mapping) else {}


def _arguments(request: Mapping) -> Mapping:
    arguments = request.get("arguments")
    return arguments if isinstance(arguments, Mapping) else {}


def session_target(approval: Mapping) -> str:
    """What "a" allows, e.g. "`git status …`" or "edits in this workspace"."""

    return visible_text(requested_session_target(_request(approval)))


def answer_hint(approval: Mapping) -> str:
    """The keys, as the prompt and the status line show them."""

    return (
        f"y allow once · a always allow {session_target(approval)} this Session"
        " · n deny"
    )


def outcome_text(status: str, approval: Mapping | None) -> str:
    """One line for the answer this terminal gave."""

    if status == "approved_once":
        return "Allowed once."
    if status == "approved_session":
        target = session_target(approval) if approval is not None else "this"
        return f"Allowed {target} for the rest of this Session."
    if status == "denied":
        return "Denied."
    return f"Approval {status.replace('_', ' ')}."


def approval_card(
    approval: Mapping,
    *,
    workspace: str,
    verbose: bool = False,
    keys: bool = True,
) -> RenderableType:
    """The card printed when an approval is requested. ``keys=False`` leaves
    the answers out, where they are given in another way."""

    request = _request(approval)
    workspace = str(request.get("workspace") or workspace)  # of this Session
    tool = str(request.get("toolName") or "tool")
    arguments = _arguments(request)
    reason = str(request.get("reason") or "").strip()
    if tool.startswith("mcp__"):
        # Whatever it is called, a server decides what it does, and where.
        title, body = tool, _argument_body(arguments, verbose=verbose)
    elif is_shell_tool(tool):
        title = "Run a command"
        body = _command_body(arguments, workspace, verbose=verbose)
    elif is_file_edit_tool(tool):
        title, body = _edit_body(tool, arguments, workspace, verbose=verbose)
    else:
        title, body = tool, _argument_body(arguments, verbose=verbose)
    heading = Text.assemble(
        ("◆ Approval needed", f"bold {theme.APPROVAL_STYLE}"),
        (" · ", theme.META_STYLE),
        (_one_row(title), "bold"),
    )
    parts: list[RenderableType] = [Text(""), heading]
    if reason:
        parts.append(Padding(_Row(Text(_one_row(reason))), (0, 0, 0, _INDENT)))
    parts.extend(Padding(_Row(line), (0, 0, 0, _BODY_INDENT)) for line in body)
    if keys:
        parts.append(
            Padding(
                Text(answer_hint(approval), style=f"bold {theme.APPROVAL_STYLE}"),
                (0, 0, 0, _INDENT),
            )
        )
    return Group(*parts)


class _Row:
    """One line. Where it wraps, the rest is marked, so that no part of it
    passes for a line of its own."""

    def __init__(self, text: Text) -> None:
        self.text = text

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        first, *rest = self.text.wrap(console, max(options.max_width - 2, 1))
        yield first
        for row in rest:
            yield Text.assemble(("↪ ", theme.META_STYLE), row)


def _one_row(text: str) -> str:
    return visible_text(text).replace("\n", "\\n").replace("\t", "\\t")


def _split(text: str) -> list[str]:
    """The lines of ``text``. Only a line feed ends one: what else some program
    takes for a line break is shown as the character it is."""
    lines = text.replace("\r\n", "\n").split("\n")
    return lines if lines[-1] else lines[:-1]


# -- commands ---------------------------------------------------------------


def _command_body(arguments: Mapping, workspace: str, *, verbose: bool) -> list[Text]:
    rest = dict(arguments)
    command = ""
    for key in ("command", "cmd", "commands", "script"):
        value = arguments.get(key)
        if isinstance(value, (str, list, tuple)):
            command = value if isinstance(value, str) else "\n".join(map(str, value))
            del rest[key]
            break
    lines: list[Text] = []
    for index, line in enumerate(visible_text(command.strip()).split("\n")):
        lines.append(
            Text.assemble(
                ("$ " if index == 0 else "  ", theme.META_STYLE), (line, "bold")
            )
        )
    directory = next(
        (
            rest.pop(key)
            for key in ("cwd", "workdir", "working_directory", "directory")
            if isinstance(value := arguments.get(key), str) and value.strip()
        ),
        workspace,
    )
    shown = _one_row(_home_relative(directory))
    lines.append(Text(f"in {shown}", style=theme.META_STYLE))
    return lines + _argument_body(rest, verbose=verbose)


def _home_relative(path: str) -> str:
    home = str(Path.home())
    if path == home or path.startswith(home + os.sep):
        return "~" + path[len(home) :]
    return path


# -- file edits -------------------------------------------------------------


def _edit_body(
    tool: str, arguments: Mapping, workspace: str, *, verbose: bool
) -> tuple[str, list[Text]]:
    path = next(
        (
            value
            for key in ("file_path", "path", "filename", "target")
            if isinstance(value := arguments.get(key), str) and value.strip()
        ),
        None,
    )
    patch = arguments.get("patch") or arguments.get("input")
    if path is None and isinstance(patch, str):
        lines = [
            line
            for line in _split(patch)
            if line.strip() not in {"*** Begin Patch", "*** End Patch"}
        ]
        files = sum(1 for line in lines if line.startswith("*** "))
        title = "Apply a patch" + (f" to {files} files" if files > 1 else "")
        return title, _diff_lines(lines, verbose=verbose)
    if path is None:
        return tool, _argument_body(arguments, verbose=verbose)
    shown = workspace_path(path, workspace)
    target = Path(workspace, os.path.expanduser(path))
    current = _read(target)
    new_string = arguments.get("new_string")
    old_string = arguments.get("old_string")
    if isinstance(old_string, str) and isinstance(new_string, str):
        # Read as the tool does: a model may send it as text.
        every = str(arguments.get("replace_all")).lower() in {"true", "1", "yes"}
        note = ""
        if current is not None:
            # As the tool will do it: it also finds text that is a little off.
            from core.harness.tools.files import replace_keeping_line_endings

            try:
                after = replace_keeping_line_endings(
                    current, old_string, new_string, every
                )
                return f"Edit {shown}", _diff_lines(
                    _unified(current, after), verbose=verbose
                )
            except ValueError as exc:
                note = f"(this will fail: {exc})"
        elif os.path.exists(target):
            note = "(the file is too large, or cannot be read, to show the whole change"
            note += "; every match is replaced)" if every else ")"
        else:
            note = "(this will fail: there is no such file)"
        lines = _diff_lines(_unified(old_string, new_string), verbose=verbose)
        return f"Edit {shown}", [*lines, Text(note, style=theme.META_STYLE)]
    content = arguments.get("content")
    if isinstance(content, str):
        if current is None or current.count("\n") > _COMPARE_LINES:
            lines = _split(content)
            # A file too large to compare is there all the same.
            verb = "Overwrite" if os.path.exists(target) else "Create"
            title = (
                f"{verb} {shown} · {len(lines)} line{'s' if len(lines) != 1 else ''}"
            )
            return title, _diff_lines(
                [f"+{line}" for line in lines], verbose=verbose, none="(empty file)"
            )
        return f"Overwrite {shown}", _diff_lines(
            _unified(current, content), verbose=verbose
        )
    return f"{tool} {shown}", _argument_body(arguments, verbose=verbose)


def _read(target: Path) -> str | None:
    try:
        if not target.is_file() or target.stat().st_size > _READ_LIMIT_BYTES:
            return None
        return target.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return None


def _unified(before: str, after: str) -> list[str]:
    diff = difflib.unified_diff(
        _split(before),
        _split(after),
        lineterm="",
        n=_CONTEXT_LINES,
    )
    # The header names two sides the title already named. It goes by its place:
    # a removed "-- note" and an added "++i" look the same as its two lines.
    return list(diff)[2:]


def _diff_lines(
    lines: list[str],
    *,
    verbose: bool,
    none: str = "(same text; line endings may differ)",
) -> list[Text]:
    if not lines:
        return [Text(none, style=theme.META_STYLE)]
    return _cut([_diff_line(line, verbose=verbose) for line in lines], verbose=verbose)


def _cut(lines: list[Text], *, verbose: bool) -> list[Text]:
    limit = _DIFF_LINES_VERBOSE if verbose else _DIFF_LINES
    rendered = lines[:limit]
    hidden = len(lines) - limit
    if hidden > 0:
        more = f"… {hidden} more line{'s' if hidden != 1 else ''}"
        if not verbose:
            more += " (/transcript verbose shows up to 400)"
        rendered.append(Text(more, style=theme.META_STYLE))
    return rendered


def _fit(line: str, *, verbose: bool) -> str:
    limit = _LINE_CHARS_VERBOSE if verbose else _LINE_CHARS
    hidden = len(line) - limit
    return line if hidden <= 0 else f"{line[:limit]}… {hidden} more characters"


def _file_text(line: str) -> str:
    return _FILE_TEXT.sub(lambda part: visible_text(part[0]), line)


def _diff_line(line: str, *, verbose: bool) -> Text:
    text = _file_text(_fit(line, verbose=verbose)).replace("\t", "    ")
    if line.startswith("+"):
        style = theme.SUCCESS
    elif line.startswith("-"):
        style = theme.ERROR
    elif line.startswith(("@@", "*** ")):
        style = theme.ACCENT
        text = visible_text(text)  # the name of a file, in a patch
    else:
        style = theme.META_STYLE
    return Text(text, style=style)


# -- other tools ------------------------------------------------------------


def _argument_body(arguments: Mapping, *, verbose: bool) -> list[Text]:
    lines: list[Text] = []
    given = [
        (_one_row(str(name)), value if isinstance(value, str) else repr(value))
        for name, value in arguments.items()
    ]
    # Short ones first: a long text must not push them off the card.
    for name, value in sorted(given, key=lambda item: len(item[1])):
        if "\n" in value:
            lines.append(Text(f"{name}:", style=theme.META_STYLE))
            lines.extend(
                Text("  " + _file_text(_fit(line, verbose=verbose)))
                for line in value.split("\n")
            )
        else:
            text = visible_text(_fit(value, verbose=verbose))
            lines.append(Text.assemble((f"{name}: ", theme.META_STYLE), text))
    return _cut(lines, verbose=verbose)
