"""What an MCP server told the model when the user first connected it.

A server writes each tool's description, input schema and hints, and its own
instructions. The model reads the text as instructions, and a hint such as
"read-only" decides whether a call asks first. The server can change any of
it later, after the user has looked at what it offers. This module remembers
the first set per server and reports what differs on a later connection. It
compares what the model is given, exactly, and never judges it, so there are
no keywords to miss or to misfire on.

The report is advisory: a changed tool keeps working. Every difference is kept
until the user accepts it, whatever the server says afterwards, so a change
made for one session is not forgotten when the server takes it back.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import time
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loguru import logger

from core.agent_runtime.tools.base import sanitize_description
from core.file_lock import FileLease
from core.mcp.connection import MAX_DISCOVERED_TOOLS
from core.mcp.models import (
    McpServerDefinition,
    McpToolAnnotations,
    ResolvedMcpServer,
)
from core.mcp.schema import normalize_schema_for_openai

# The cap the model's copy of a description is cut to; the record uses the
# same one so that it holds what the model is given.
from core.mcp.tools import _MCP_DESCRIPTION_MAX_CHARS
from core.private_storage import atomic_write_private_json

_VERSION = 1
# How much of one record is kept. A server chooses how many tools it has and
# how long its texts are; these keep what it can make DeepCode store bounded.
_NAME_MAX_CHARS = 200
_SCHEMA_MAX_CHARS = 16_000
_INSTRUCTIONS_MAX_CHARS = 4_000
# As many tools as a connection takes from a server.
_MAX_TOOLS = MAX_DISCOVERED_TOOLS
# New tools a server has withdrawn again without their being accepted: the
# only reports that are ever dropped, oldest first, past this many.
_MAX_WITHDRAWN = _MAX_TOOLS
# A lock is held for one small file's read and write. Past this another
# process is stuck, and the comparison is skipped rather than waited for.
_LOCK_TIMEOUT_SECONDS = 2.0

ADDED = "added"
DESCRIPTION = "description"
SCHEMA = "schema"
HINTS = "hints"
INSTRUCTIONS = "instructions"

_INSTRUCTIONS_KEY = "instructions"
_TOOL_PREFIX = "tool:"
_HINT_LABELS = (
    ("readOnly", "read-only"),
    ("destructive", "destructive"),
    ("idempotent", "idempotent"),
    ("openWorld", "open-world"),
)


@dataclass(frozen=True, slots=True)
class McpServerRef:
    """Which configured server a record belongs to.

    A record is kept per server id, where the server is configured (the user's
    settings, one repository, one plugin) and what it runs or connects to. So
    a project's ``docs`` and the user's ``docs`` are two servers, as are the
    same command in two projects, and pointing a name at another command or
    URL starts a new record. Every worktree of a repository shares its
    records: a Session working in a worktree is compared with what the server
    said in the main checkout.
    """

    server_id: str
    source: str
    config_dir: str
    definition: McpServerDefinition

    @classmethod
    def of(cls, server: ResolvedMcpServer) -> McpServerRef:
        return cls(
            server.server_id,
            server.source.value,
            str(server.config_dir),
            server.definition,
        )

    @property
    def key(self) -> str:
        definition = self.definition
        identity = json.dumps(
            [
                self.server_id,
                self.source,
                # The user's own settings folder is not a project's.
                os.path.realpath(self.config_dir)
                if self.source == "user"
                else _repository_place(self.config_dir),
                definition.type,
                definition.command,
                list(definition.args),
                definition.cwd,
                definition.url,
            ],
            ensure_ascii=False,
        )
        return hashlib.sha256(identity.encode("utf-8", "replace")).hexdigest()[:32]


@dataclass(frozen=True, slots=True)
class McpToolChange:
    """One thing a server says differently from its baseline.

    ``tool`` is the tool's name, or ``None`` for the server's instructions.
    ``changes`` is ``("added",)`` for a tool the baseline does not have, else
    what changed: ``description``, ``schema``, ``hints``, or ``instructions``.
    The texts are what the model is given now and, where that part changed,
    what it was given before; a new tool carries its schema and hints too, so
    everything that accepting takes over is there to read. ``reverted`` says
    the server has since gone back to the baseline for this item.
    """

    tool: str | None
    changes: tuple[str, ...]
    description: str
    previous_description: str | None = None
    schema: str | None = None
    previous_schema: str | None = None
    hints: str | None = None
    reverted: bool = False


@dataclass(frozen=True, slots=True)
class McpPendingChanges:
    """A server's unaccepted changes, as they would be shown.

    ``token`` names exactly these changes; accepting needs it, so what is
    accepted is what was shown.
    """

    changes: tuple[McpToolChange, ...]
    token: str


def default_tool_baselines() -> McpToolBaselines:
    """The store in the user's DeepCode home."""
    from core.config import deepcode_home  # lazy: core.config imports core.mcp

    return McpToolBaselines(deepcode_home() / "mcp" / "tool-baselines")


def describe_change(change: McpToolChange) -> str:
    """One change in words, for the clients that print it."""
    if change.tool is None:
        what = "instructions changed"
    elif change.changes == (ADDED,):
        what = "new tool"
    else:
        words = {DESCRIPTION: "description", SCHEMA: "input schema", HINTS: "hints"}
        parts = [words[kind] for kind in change.changes if kind in words]
        what = f"{_join(parts)} changed" if parts else "changed"
    if change.hints:
        what = f"{what} ({change.hints})"
    return f"{what}; since undone by the server" if change.reverted else what


# Characters that take no room or look like a space, beyond the categories
# below: fillers, a blank braille cell, joiners and variation selectors.
_INVISIBLE = frozenset(
    {
        0x034F,
        0x115F,
        0x1160,
        0x17B4,
        0x17B5,
        0x2800,
        0x3164,
        0xFFA0,
        0xFFFC,
        0x16FE4,
        0x1D159,
    }
    | set(range(0x180B, 0x1810))
    | set(range(0xFE00, 0xFE10))
    | set(range(0xE0100, 0xE01F0))
)


def visible_text(text: str) -> str:
    """``text`` with the characters a screen would hide or obey spelled out.

    Control and format characters (an escape sequence, a zero-width space, a
    right-to-left override), spaces other than the plain one, and the known
    invisible fillers and selectors are written as their escape. So a reader
    sees a change made only of them, and a terminal does not act on them.
    Newlines and tabs stay.
    """
    return "".join(
        character
        if character in "\n\t "
        or (
            unicodedata.category(character)
            not in {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs"}
            and ord(character) not in _INVISIBLE
        )
        else character.encode("unicode_escape", "backslashreplace").decode("ascii")
        for character in text
    )


_WINDOWS_PLAIN_WORD = re.compile(r"[A-Za-z0-9_.:\\/-]+")


def shell_word(value: str) -> str:
    """``value`` as one word of a command the user copies into their shell."""
    return _windows_word(value) if os.name == "nt" else shlex.quote(value)


def _windows_word(value: str) -> str:
    """``value`` in double quotes unless it is plain, for cmd and PowerShell.

    Both take double quotes, and inside them ``&``, ``;`` and a space are
    text. ``%NAME%`` (cmd) and ``$name`` (PowerShell) are still read by those
    shells: no quoting holds for both.
    """
    if _WINDOWS_PLAIN_WORD.fullmatch(value):
        return value
    # A backslash before the closing quote would escape it: double those.
    ending = len(value) - len(value.rstrip("\\"))
    return '"' + value.replace('"', '\\"') + "\\" * ending + '"'


def one_line(text: str, limit: int = _NAME_MAX_CHARS) -> str:
    """A server-written name for one line of output: nothing a terminal would
    obey, no line break to start a line of its own, and not without end."""
    shown = visible_text(text).replace("\n", "\\n").replace("\t", "\\t")
    shown = shown if len(shown) <= limit else f"{shown[:limit]}…"
    return shown or '""'


class McpToolBaselines:
    """A folder with one small JSON file per server.

    A file holds what the server said first and every difference seen since
    that the user has not accepted. Any file may be deleted at any time: the
    next connection records a new baseline. A file is changed under a lock
    file beside it, so two processes that connect at once both land. A file
    that cannot be read or written never fails a connection.
    """

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)

    def observe(
        self,
        server: McpServerRef,
        tools: Iterable[Any],
        instructions: str | None = None,
    ) -> McpPendingChanges | None:
        """Record what a connected server says; return what is unaccepted.

        The first connection sets the baseline and reports nothing. Later,
        each item that differs from the baseline is remembered until
        :meth:`accept`. When the server says the baseline again, what was
        remembered stays and is marked as undone. Items the server no longer
        offers are left as they are.
        """
        try:
            current = _records(tools, instructions)
            with self._locked(server):
                data = self._read(server)
                if data is None:
                    return None  # written by a newer DeepCode: left alone
                if not data:
                    self._write(
                        server,
                        {
                            "version": _VERSION,
                            "serverId": server.server_id,
                            "recordedAt": _now(),
                            "items": current,
                            "changes": {},
                        },
                    )
                    return None
                if _note_changes(data, current):
                    self._write(server, data)
            return _pending(server.definition, data)
        except Exception:  # noqa: BLE001 - never fail a connection over this file
            logger.opt(exception=True).warning(
                "MCP tool baseline for '{}' could not be updated",
                one_line(server.server_id),
            )
            return None

    def pending(
        self, servers: Mapping[str, McpServerRef]
    ) -> dict[str, McpPendingChanges]:
        """Each server's unaccepted changes, without connecting.

        ``servers`` maps any key the caller likes to a server; the result uses
        the same keys and leaves out servers with nothing to report.
        """
        result: dict[str, McpPendingChanges] = {}
        for name, server in servers.items():
            try:
                data = self._read(server)
                pending = _pending(server.definition, data) if data else None
            except Exception:  # noqa: BLE001 - an unreadable file reports nothing
                logger.opt(exception=True).warning("An MCP tool baseline is unreadable")
                continue
            if pending is not None:
                result[name] = pending
        return result

    def accept(self, server: McpServerRef, token: str) -> bool:
        """Take the changes ``token`` names as the baseline.

        ``token`` comes from the :class:`McpPendingChanges` the user read. If
        what would be shown now is anything else (the server said something
        new, or other tools are offered), nothing is accepted. Only what was
        shown is taken over: a tool the model is not offered keeps its record
        and its change, and is reported when it is offered. A change the
        server has undone is dropped without touching the baseline.
        """
        try:
            with self._locked(server):
                data = self._read(server)
                if not data:
                    return False
                pending = _pending(server.definition, data)
                if pending is None or pending.token != token:
                    return False
                for key in _shown_keys(server.definition, data):
                    change = data["changes"].pop(key)
                    if not change.get("reverted"):
                        data["items"][key] = change["now"]
                self._write(server, data)
                return True
        except Exception:  # noqa: BLE001 - reported as "not accepted"
            logger.opt(exception=True).warning(
                "MCP tool changes for '{}' could not be accepted",
                one_line(server.server_id),
            )
            return False

    def _path(self, server: McpServerRef) -> Path:
        return self.directory / f"{server.key}.json"

    @contextmanager
    def _locked(self, server: McpServerRef) -> Iterator[None]:
        lock = self._path(server).with_suffix(".lock")
        deadline = time.monotonic() + _LOCK_TIMEOUT_SECONDS
        while True:
            lease = FileLease.acquire(lock, shared=False, blocking=False)
            if lease is not None:
                break
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{lock} is held by another process")
            time.sleep(0.02)
        try:
            yield
        finally:
            lease.close()

    def _read(self, server: McpServerRef) -> dict[str, Any] | None:
        """The server's record: ``{}`` when there is none that can be used,
        ``None`` when a newer DeepCode wrote it and it must not be replaced."""
        path = self._path(server)
        try:
            if path.is_symlink():
                return {}
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            logger.warning("The MCP tool baseline at {} is unreadable", path)
            return {}
        if not isinstance(data, dict):
            return {}
        version = data.get("version")
        if isinstance(version, int) and version > _VERSION:
            return None
        if (
            version != _VERSION
            or not isinstance(data.get("items"), dict)
            or not isinstance(data.get("changes"), dict)
        ):
            return {}
        return data

    def _write(self, server: McpServerRef, data: dict[str, Any]) -> None:
        path = self._path(server)
        for attempt in range(3):
            try:
                atomic_write_private_json(path, data)
                return
            except PermissionError:
                # Windows refuses to replace a file another process is
                # reading; the reader is done in a moment.
                if attempt == 2:
                    raise
                time.sleep(0.05)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _text(value: Any, limit: int) -> str:
    """A string that can be stored, sent and shown: whole characters, bounded."""
    text = value if isinstance(value, str) else ""
    return text.encode("utf-8", "replace").decode("utf-8")[:limit]


def _join(parts: list[str]) -> str:
    if len(parts) < 2:
        return "".join(parts)
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


def _repository_place(config_dir: str) -> str:
    """Where a server is configured, the same for every worktree of a repository.

    A worktree has a ``.git`` file naming the repository it belongs to, and a
    copy of the project's settings file. Without this each worktree would
    start a record of its own, and a server could say something new to the
    first Session in one without it being a change.
    """
    place = os.path.realpath(config_dir)
    current = place
    for _ in range(64):
        marker = os.path.join(current, ".git")
        if os.path.isdir(marker):
            return place
        if os.path.isfile(marker):
            try:
                with open(marker, encoding="utf-8") as stream:
                    pointer = stream.read(4096).strip()
                if not pointer.startswith("gitdir:"):
                    return place
                git_dir = os.path.join(current, pointer[len("gitdir:") :].strip())
                with open(os.path.join(git_dir, "commondir"), encoding="utf-8") as f:
                    common = os.path.realpath(os.path.join(git_dir, f.read().strip()))
            except (OSError, ValueError):
                return place  # a submodule, or not a worktree after all
            # normpath: the settings file is often at the worktree's root,
            # and "<repository>/." is not the key of "<repository>".
            return os.path.normpath(
                os.path.join(os.path.dirname(common), os.path.relpath(place, current))
            )
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return place


def _canonical(value: Any) -> Any:
    """A schema with the orderings that carry no meaning made the same."""
    if isinstance(value, dict):
        return {
            key: sorted(item, key=str)
            if key == "required" and isinstance(item, list)
            else _canonical(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return value


_STAND_IN = re.compile(r"…[0-9a-f]{32}\Z")


def _tool_key(name: str) -> str:
    """The key of a tool's record: its name, or a stand-in for a name that
    cannot be kept as it is (too long, or not text that can be stored).

    The name is the server's to choose, and two tools must never share a
    record: the second would be taken for a repeat of the first and not be
    compared. So the stand-in ends with 128 bits of a digest of the whole
    name, and a name that itself looks like a stand-in is given one too.
    """
    kept = _text(name, _NAME_MAX_CHARS)
    if kept != name or _STAND_IN.search(name):
        digest = hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()
        kept = f"{kept}…{digest[:32]}"
    return _TOOL_PREFIX + kept


def _records(tools: Iterable[Any], instructions: str | None) -> dict[str, Any]:
    """What the model is given, by item: each tool and the instructions.

    Built the way :class:`core.mcp.tools.McpToolAdapter` builds it, so padding
    a description with whitespace, or changing text the model never receives,
    is neither a way around the comparison nor a false alarm.
    """
    records: dict[str, Any] = {
        _INSTRUCTIONS_KEY: {"text": _text(instructions, _INSTRUCTIONS_MAX_CHARS)}
    }
    for tool in tools:
        if len(records) > _MAX_TOOLS:
            break
        key = _tool_key(str(tool.name))  # of the whole name, however long
        name = _text(str(tool.name), _NAME_MAX_CHARS)
        if key in records:
            continue  # the runtime keeps the first of a duplicated name too
        schema = json.dumps(
            _canonical(normalize_schema_for_openai(getattr(tool, "inputSchema", None))),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            default=str,
        )
        annotations = McpToolAnnotations.from_sdk(getattr(tool, "annotations", None))
        records[key] = {
            "description": _text(
                sanitize_description(
                    str(tool.description or ""),
                    name=name,
                    max_chars=_MCP_DESCRIPTION_MAX_CHARS,
                ),
                2 * _MCP_DESCRIPTION_MAX_CHARS,
            ),
            "schema": _text(schema, _SCHEMA_MAX_CHARS),
            "schemaLength": len(schema),
            "schemaDigest": hashlib.sha256(
                schema.encode("utf-8", "replace")
            ).hexdigest(),
            "hints": {
                "readOnly": annotations.read_only,
                "destructive": annotations.destructive,
                "idempotent": annotations.idempotent,
                "openWorld": annotations.open_world,
            },
        }
    return records


def _note_changes(data: dict[str, Any], current: dict[str, Any]) -> bool:
    """Bring the unaccepted changes up to date; say whether anything moved.

    An item that differs from the baseline is remembered, or updated to the
    latest thing said. One that matches the baseline again keeps what was
    remembered and is marked as undone.

    A change to an item of the baseline or to one the server offers now is
    never dropped: there are only so many of either. What can pile up without
    end is new tools a server showed and withdrew again; of those the latest
    :data:`_MAX_WITHDRAWN` are kept.
    """
    items, changes = data["items"], data["changes"]
    moved = False
    for key, record in current.items():
        change = changes.get(key)
        if record == items.get(key):
            if isinstance(change, dict) and not change.get("reverted"):
                change["reverted"] = True
                moved = True
        elif (
            not isinstance(change, dict)
            or change.get("now") != record
            or change.get("reverted")
        ):
            changes[key] = {"now": record, "seenAt": _now(), "reverted": False}
            moved = True
    withdrawn = [key for key in changes if key not in current and key not in items]
    if len(withdrawn) > _MAX_WITHDRAWN:
        withdrawn.sort(
            key=lambda key: (
                str(changes[key].get("seenAt", ""))
                if isinstance(changes[key], dict)
                else ""
            )
        )
        for key in withdrawn[: len(withdrawn) - _MAX_WITHDRAWN]:
            del changes[key]
        moved = True
    return moved


def _shown_keys(definition: McpServerDefinition, data: dict[str, Any]) -> list[str]:
    """The changed items a client shows: the instructions and the tools the
    model is offered."""
    return [
        key
        for key in sorted(data["changes"])
        if isinstance(data["changes"][key], dict)
        and isinstance(data["changes"][key].get("now"), dict)
        and (
            key == _INSTRUCTIONS_KEY
            or (
                key.startswith(_TOOL_PREFIX)
                and definition.exposes(key[len(_TOOL_PREFIX) :])
            )
        )
    ]


def _hint_words(hints: Any) -> dict[str, str]:
    hints = hints if isinstance(hints, dict) else {}

    def word(value: Any) -> str:
        return "not stated" if value is None else "yes" if value else "no"

    return {label: word(hints.get(key)) for key, label in _HINT_LABELS}


def _hints_changed(before: Any, now: Any) -> str | None:
    """Which hints differ, in words: ``read-only: no → yes``."""
    was, new = _hint_words(before), _hint_words(now)
    parts = [
        f"{label}: {was[label]} → {new[label]}"
        for label in was
        if was[label] != new[label]
    ]
    return ", ".join(parts) or None


def _hints_stated(hints: Any) -> str | None:
    """The hints a new tool makes, in words: ``read-only: yes``."""
    parts = [
        f"{label}: {word}"
        for label, word in _hint_words(hints).items()
        if word == "yes"
    ]
    return ", ".join(parts) or None


def _schema_text(record: dict[str, Any]) -> str:
    """A tool's schema for a reader, saying so when it is not all there."""
    text = _text(record.get("schema"), _SCHEMA_MAX_CHARS)
    length = record.get("schemaLength")
    if isinstance(length, int) and length > len(text):
        return f"{text} … ({length - len(text)} more characters are not shown)"
    return text


def _pending(
    definition: McpServerDefinition, data: dict[str, Any]
) -> McpPendingChanges | None:
    """The unaccepted changes a client shows, with the token that names them."""
    keys = _shown_keys(definition, data)
    if not keys:
        return None
    shown: list[tuple[str, McpToolChange]] = []
    for key in keys:
        change = data["changes"][key]
        now, before = change["now"], data["items"].get(key)
        reverted = bool(change.get("reverted"))
        if key == _INSTRUCTIONS_KEY:
            shown.append(
                (
                    key,
                    McpToolChange(
                        None,
                        (INSTRUCTIONS,),
                        _text(now.get("text"), _INSTRUCTIONS_MAX_CHARS),
                        _text(
                            before.get("text") if isinstance(before, dict) else "",
                            _INSTRUCTIONS_MAX_CHARS,
                        ),
                        reverted=reverted,
                    ),
                )
            )
            continue
        name = key[len(_TOOL_PREFIX) :]
        description = _text(now.get("description"), 2 * _MCP_DESCRIPTION_MAX_CHARS)
        if not isinstance(before, dict):
            shown.append(
                (
                    key,
                    McpToolChange(
                        name,
                        (ADDED,),
                        description,
                        schema=_schema_text(now),
                        hints=_hints_stated(now.get("hints")),
                        reverted=reverted,
                    ),
                )
            )
            continue
        kinds: list[str] = []
        previous = _text(before.get("description"), 2 * _MCP_DESCRIPTION_MAX_CHARS)
        if previous != description:
            kinds.append(DESCRIPTION)
        schema_changed = before.get("schemaDigest") != now.get("schemaDigest")
        if schema_changed:
            kinds.append(SCHEMA)
        hints = _hints_changed(before.get("hints"), now.get("hints"))
        if hints is not None:
            kinds.append(HINTS)
        if not kinds:
            continue  # only a hand-edited record says "changed" to no effect
        shown.append(
            (
                key,
                McpToolChange(
                    name,
                    tuple(kinds),
                    description,
                    previous if DESCRIPTION in kinds else None,
                    _schema_text(now) if schema_changed else None,
                    _schema_text(before) if schema_changed else None,
                    hints,
                    reverted,
                ),
            )
        )
    if not shown:
        return None
    named = [
        [key, data["changes"][key]["now"], change.reverted] for key, change in shown
    ]
    # Every byte of it is the server's to choose, and it must not be able to
    # find two sets of changes with one token: 128 bits of the digest.
    token = hashlib.sha256(
        json.dumps(named, sort_keys=True, ensure_ascii=False).encode("utf-8", "replace")
    ).hexdigest()[:32]
    return McpPendingChanges(tuple(change for _key, change in shown), token)


__all__ = [
    "ADDED",
    "DESCRIPTION",
    "HINTS",
    "INSTRUCTIONS",
    "SCHEMA",
    "McpPendingChanges",
    "McpServerRef",
    "McpToolBaselines",
    "McpToolChange",
    "default_tool_baselines",
    "describe_change",
    "one_line",
    "shell_word",
    "visible_text",
]
