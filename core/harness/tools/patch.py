"""``apply_patch`` — multi-file semantic-anchor patches (P2, L2).

The ``edit`` tool changes one span in one file. Real changes often touch
several files together — add a module, update two call sites, delete a dead
helper — and want to land atomically or not at all. ``apply_patch`` takes the
Codex/OpenAI patch envelope, anchored by context lines rather than line
numbers, and applies it as one unit::

    *** Begin Patch
    *** Add File: pkg/new.py
    +def f():
    +    return 1
    *** Update File: pkg/existing.py
    @@ def existing():
     def existing():
    -    return old()
    +    return new()
    *** Delete File: pkg/dead.py
    *** End Patch

Design decisions, all in service of reliability (mechanism, not model
judgement):

* **Anchors, not line numbers.** A hunk locates its span by surrounding
  context lines, so it survives the file drifting a few lines — the same
  motivation as the fuzzy ``edit``. We *reuse* that engine: each hunk's
  context+removed lines become ``old_string`` and its context+added lines
  become ``new_string``, fed to :func:`core.harness.tools.replace.replace`.
  No second matching implementation (anti-redundancy, /goal).
* **``@@`` headers are annotation, not literal content.** They name the
  enclosing scope (a function/class the hunk lives in) but are not adjacent
  to the changed lines, so using them as match context would break the
  match. They delimit hunks and are otherwise ignored; the context lines do
  the locating.
* **All-or-nothing.** Parse and compute every file's new content in memory
  first; only if *every* operation validates do we touch disk. A patch that
  fails on its third file leaves the first two untouched. Sections apply in
  order, each to what the earlier ones left, so two sections for one file
  compose. A write that still fails on disk (permissions, a file where a
  directory must go) puts back every file already changed.
* **Errors as data.** Every failure is returned as an ``"Error: ..."``
  string (never raised past the tool), matching the kernel contract.

Paths are fenced to the workspace exactly like ``write``/``edit``.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from core.agent_runtime.tools.base import Tool, tool_parameters
from core.harness.tools.diagnostics import format_diagnostics, run_diagnostics
from core.harness.tools.files import _resolve, _settings_refusal, _within
from core.harness.tools.replace import ReplaceError, replace

_BEGIN = "*** Begin Patch"
_END = "*** End Patch"
_ADD = "*** Add File: "
_UPDATE = "*** Update File: "
_DELETE = "*** Delete File: "
_MOVE = "*** Move to: "
_EOF = "*** End of File"

_LINE_ENDING_RE = re.compile(r"\r\n|\r|\n")
_TOOL_TIMEOUT_S = 120.0


class PatchError(ValueError):
    """A malformed patch envelope or hunk (surfaced to the model)."""


@dataclass(frozen=True)
class Hunk:
    """One contiguous change: context+removed → context+added."""

    before: str
    after: str
    at_eof: bool = False


@dataclass(frozen=True)
class FileOp:
    """A single file operation parsed from the envelope."""

    kind: str  # "add" | "update" | "delete"
    path: str
    move_to: str | None = None
    add_content: str | None = None
    hunks: list[Hunk] = field(default_factory=list)


def _hunk_from_lines(lines: list[tuple[str, str]]) -> Hunk | None:
    """Build a :class:`Hunk` from classified ``(op, text)`` lines.

    ``op`` is ``" "`` (context), ``"-"`` (removed) or ``"+"`` (added).
    ``before`` keeps context+removed; ``after`` keeps context+added. Returns
    ``None`` for a no-op hunk (only context, nothing changed).
    """
    before: list[str] = []
    after: list[str] = []
    changed = False
    for op, text in lines:
        if op == " ":
            before.append(text)
            after.append(text)
        elif op == "-":
            before.append(text)
            changed = True
        elif op == "+":
            after.append(text)
            changed = True
    if not changed:
        return None
    return Hunk(before="\n".join(before), after="\n".join(after))


def _classify(line: str) -> tuple[str, str]:
    """Split a body line into ``(op, text)``.

    Context lines carry a leading space; removals ``-``; additions ``+``. A
    genuinely empty line represents a blank context line.
    """
    if line == "":
        return " ", ""
    head, rest = line[0], line[1:]
    if head in (" ", "-", "+"):
        return head, rest
    # A body line with no recognised prefix is treated as context; this is
    # lenient toward models that drop the leading space on unchanged lines.
    return " ", line


def _flush_hunk(lines: list[tuple[str, str]], hunks: list[Hunk]) -> None:
    """Append the pending hunk body, if it changed anything."""
    if not lines:
        return
    hunk = _hunk_from_lines(lines)
    if hunk is not None:
        hunks.append(hunk)


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _split_lines(text: str) -> list[tuple[str, str]]:
    """Return ``(content, ending)`` pairs so each line keeps its own ending."""
    lines: list[tuple[str, str]] = []
    start = 0
    for match in _LINE_ENDING_RE.finditer(text):
        lines.append((text[start : match.start()], match.group()))
        start = match.end()
    if start < len(text) or not lines:
        lines.append((text[start:], ""))
    return lines


def _preferred_ending(text: str) -> str:
    """The file's dominant line ending, used only for newly inserted lines."""
    counts: dict[str, int] = {}
    for match in _LINE_ENDING_RE.finditer(text):
        counts[match.group()] = counts.get(match.group(), 0) + 1
    if not counts:
        return "\n"
    return max(counts, key=lambda ending: counts[ending])


def _render_preserving_endings(original: str, updated: str) -> str:
    """Re-render ``updated`` so untouched lines keep their exact ending.

    ``updated`` is LF-normalized. Lines that the change did not touch are
    emitted from ``original`` verbatim, including a missing final newline;
    inserted or rewritten lines borrow the ending of the line they replace,
    falling back to the file's dominant ending.
    """
    old_lines = _split_lines(original)
    preferred = _preferred_ending(original)
    new_has_trailing = updated.endswith("\n")
    new_contents = updated.split("\n")
    if new_has_trailing:
        new_contents = new_contents[:-1]
    old_contents = [content for content, _ in old_lines]

    matcher = SequenceMatcher(None, old_contents, new_contents, autojunk=False)
    out: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for index in range(i1, i2):
                out.append(old_lines[index][0] + old_lines[index][1])
            continue
        for index_in_new in range(j1, j2):
            index = i1 + (index_in_new - j1)
            if i1 <= index < i2 and old_lines[index][1]:
                ending = old_lines[index][1]
            else:
                ending = preferred
            out.append(new_contents[index_in_new] + ending)

    text = "".join(out)
    if new_has_trailing:
        if text and not _LINE_ENDING_RE.search(text[-2:]):
            text += preferred
    else:
        text = re.sub(r"(?:\r\n|\r|\n)$", "", text)
    return text


def _apply_hunks(content: str, hunks: list[Hunk]) -> str:
    """Apply hunks on LF-normalized text, keeping per-line endings intact."""
    normalized = _normalize_newlines(content)
    for hunk in hunks:
        if hunk.at_eof:
            if normalized.endswith(hunk.before + "\n"):
                prefix = normalized[: -(len(hunk.before) + 1)]
                normalized = prefix + hunk.after + "\n"
            elif normalized.endswith(hunk.before):
                normalized = normalized[: -len(hunk.before)] + hunk.after
            else:
                raise PatchError(
                    "'*** End of File' hunk does not match the end of the file."
                )
            continue
        try:
            normalized = replace(normalized, hunk.before, hunk.after)
        except ReplaceError as exc:
            raise PatchError(str(exc)) from exc
        except ValueError as exc:
            raise PatchError(str(exc)) from exc
    return _render_preserving_endings(content, normalized)


def parse_patch(text: str) -> list[FileOp]:
    """Parse a patch envelope into a list of :class:`FileOp`.

    Pure and independently testable. Raises :class:`PatchError` on a missing
    envelope, an unknown directive, or a file section with no usable hunk.
    """
    raw = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = raw.split("\n")

    # Tolerate leading/trailing chatter around the sentinels.
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == _BEGIN)
    except StopIteration:
        raise PatchError(f"patch must start with '{_BEGIN}'")
    end = next(
        (i for i in range(len(lines) - 1, -1, -1) if lines[i].strip() == _END),
        len(lines),
    )
    body = lines[start + 1 : end]

    ops: list[FileOp] = []
    i = 0
    n = len(body)
    while i < n:
        line = body[i]
        if line.startswith(_ADD):
            path = line[len(_ADD) :].strip()
            i += 1
            added: list[str] = []
            while i < n and not body[i].startswith("*** "):
                op, txt = _classify(body[i])
                # Add File bodies are all "+"; accept context too, defensively.
                added.append(txt if op in ("+", " ") else body[i])
                i += 1
            ops.append(FileOp(kind="add", path=path, add_content="\n".join(added)))
            continue

        if line.startswith(_UPDATE):
            path = line[len(_UPDATE) :].strip()
            i += 1
            move_to: str | None = None
            if i < n and body[i].startswith(_MOVE):
                move_to = body[i][len(_MOVE) :].strip()
                i += 1
            hunk_lines: list[tuple[str, str]] = []
            hunks: list[Hunk] = []
            eof_seen = False

            while i < n and (not body[i].startswith("*** ") or body[i].strip() == _EOF):
                cur = body[i]
                if cur.strip() == _EOF:
                    if eof_seen:
                        raise PatchError(f"update for {path!r} repeats '{_EOF}'.")
                    _flush_hunk(hunk_lines, hunks)
                    hunk_lines = []
                    eof_seen = True
                    i += 1
                    continue
                if cur.startswith("@@"):
                    if eof_seen:
                        raise PatchError(
                            f"'{_EOF}' must end the last hunk of {path!r}."
                        )
                    _flush_hunk(hunk_lines, hunks)
                    hunk_lines = []
                    i += 1
                    continue
                hunk_lines.append(_classify(cur))
                i += 1
            _flush_hunk(hunk_lines, hunks)
            if not hunks:
                raise PatchError(
                    f"update for {path!r} has no change hunks (only context?)."
                )
            if eof_seen:
                last = hunks[-1]
                hunks[-1] = Hunk(before=last.before, after=last.after, at_eof=True)
            ops.append(FileOp(kind="update", path=path, move_to=move_to, hunks=hunks))
            continue

        if line.startswith(_DELETE):
            path = line[len(_DELETE) :].strip()
            ops.append(FileOp(kind="delete", path=path))
            i += 1
            continue

        if line.strip() == "":
            i += 1
            continue

        raise PatchError(f"unexpected patch directive: {line!r}")

    if not ops:
        raise PatchError("patch contains no file operations.")
    return ops


def _restore(done: list[tuple[Path, bytes | None]]) -> list[Path]:
    """Put each file back as it was, newest change first; return failures."""
    failed: list[Path] = []
    for target, original in reversed(done):
        try:
            if original is None:
                if target.exists():
                    target.unlink()
            elif not target.exists() or target.read_bytes() != original:
                target.write_bytes(original)
        except OSError:
            failed.append(target)
    return failed


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "patch": {
                "type": "string",
                "description": (
                    "A patch in the '*** Begin Patch' / '*** End Patch' envelope "
                    "with '*** Add File:', '*** Update File:' (with @@ hunks of "
                    "space/-/+ lines), '*** Delete File:', and optional "
                    "'*** Move to:' directives."
                ),
            }
        },
        "required": ["patch"],
    }
)
class ApplyPatchTool(Tool):
    """Apply a multi-file patch atomically, with fuzzy hunk matching."""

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
        return "apply_patch"

    @property
    def description(self) -> str:
        scope = (
            " Absolute paths outside the workspace are allowed by Full Access."
            if self._allow_outside_workspace
            else ""
        )
        return (
            "Apply a multi-file patch (Add/Update/Delete/Move) atomically. "
            "Hunks locate their span by surrounding context, so they tolerate "
            "small drift. Prefer this over several edit calls when a change "
            f"spans files or must land all-or-nothing.{scope}"
        )

    @property
    def timeout_s(self) -> float:
        return _TOOL_TIMEOUT_S

    def _plan_and_commit(
        self, patch_text: str
    ) -> str | tuple[dict[Path, str | None], dict[Path, str], list[str]]:
        # Parsing, planning and committing are file IO (plus the pure-Python
        # fuzzy match in ``replace``): run off the event loop the service
        # shares with every session. Diagnostics stay async in ``execute``.
        try:
            ops = parse_patch(patch_text)
        except PatchError as exc:
            return f"Error: {exc}"

        # -- Phase 1: apply every op, in order, to an in-memory view of the --
        # -- files it touches (None = deleted); abort on the first problem. --
        planned: dict[Path, str | None] = {}
        displays: dict[Path, str] = {}

        def exists(target: Path) -> bool:
            if target in planned:
                return planned[target] is not None
            return target.exists()

        for op in ops:
            target = _resolve(self._workspace, op.path)
            if not self._allow_outside_workspace and not _within(
                self._workspace, target
            ):
                return (
                    f"Error: refusing to touch a path outside the workspace: {op.path}."
                )
            if refusal := _settings_refusal(target, op.path):
                return refusal

            if op.kind == "add":
                if exists(target):
                    return (
                        f"Error: cannot add {op.path}: it already exists. Use an "
                        "Update File hunk to change it."
                    )
                planned[target] = op.add_content or ""
                displays[target] = op.path
                continue

            if op.kind == "delete":
                if not exists(target):
                    return f"Error: cannot delete {op.path}: file not found."
                planned[target] = None
                displays[target] = op.path
                continue

            # update (optionally a move)
            if not exists(target):
                return (
                    f"Error: cannot update {op.path}: file not found. Use "
                    "Add File to create it."
                )
            content = planned.get(target)
            if content is None:
                try:
                    content = target.read_bytes().decode("utf-8")
                except UnicodeDecodeError as exc:
                    return f"Error: could not read {op.path} as UTF-8: {exc}"
                except OSError as exc:
                    return f"Error: could not read {op.path}: {exc}"
            try:
                content = _apply_hunks(content, op.hunks)
            except PatchError as exc:
                return f"Error: in {op.path}: {exc}"
            if op.move_to:
                dest = _resolve(self._workspace, op.move_to)
                if not self._allow_outside_workspace and not _within(
                    self._workspace, dest
                ):
                    return (
                        f"Error: refusing to move {op.path} outside the "
                        f"workspace: {op.move_to}."
                    )
                if refusal := _settings_refusal(dest, op.move_to):
                    return refusal
                # Set before the destination, so a move onto itself keeps it.
                planned[target] = None
                displays[target] = op.path
                planned[dest] = content
                displays[dest] = op.move_to
            else:
                planned[target] = content
                displays[target] = op.path

        # -- Phase 2: commit, remembering what each file held so a failure --
        # -- part way can put everything back.                              --
        done: list[tuple[Path, bytes | None]] = []
        touched: list[str] = []
        try:
            for target, content in planned.items():
                original = target.read_bytes() if target.exists() else None
                if content is None and original is None:
                    continue  # added and deleted within this patch
                done.append((target, original))
                if content is None:
                    target.unlink()
                    touched.append(f"{displays[target]} (deleted)")
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # Bytes, not text mode: text mode rewrites every line
                    # ending to the platform default on the way out, undoing
                    # the per-line preservation done above.
                    target.write_bytes(content.encode("utf-8"))
                    touched.append(displays[target])
        except OSError as exc:
            failed = _restore(done)
            if failed:
                names = ", ".join(displays[path] for path in failed)
                return (
                    f"Error: patch failed while writing: {exc}. These files "
                    f"could not be restored: {names}"
                )
            return f"Error: patch not applied, nothing was changed: {exc}"

        return planned, displays, touched

    async def execute(self, **kwargs: Any) -> Any:
        patch_text = kwargs.get("patch", "")
        if not isinstance(patch_text, str) or not patch_text.strip():
            return "Error: patch is empty."
        outcome = await asyncio.to_thread(self._plan_and_commit, patch_text)
        if isinstance(outcome, str):
            return outcome
        planned, displays, touched = outcome

        # -- Phase 3: diagnostics on every file we wrote. --
        reports: list[str] = []
        for target, content in planned.items():
            if content is None:
                continue
            report = format_diagnostics(await self._diagnostics(str(target)))
            if report:
                reports.append(f"{displays[target]}:\n{report}")
        summary = f"Applied patch: {len(touched)} change(s) — " + ", ".join(touched)
        if reports:
            return summary + "\n\n" + "\n\n".join(reports)
        return summary
