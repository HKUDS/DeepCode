"""Native grep + glob tools (P2).

grep uses ripgrep when available (fast, respects .gitignore) and falls back to
a pure-Python regex walk otherwise — same output either way. glob uses a
pruned os.scandir walk so ignored directories are skipped before they are
entered and huge trees stop at a bounded entry/match count. Both are
read-only and scoped to the workspace. Unless protection is off (Full
access), neither returns anything from a protected credential file found
inside the searched directory: the permission engine only sees the directory
the model named.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import time
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

from core.agent_runtime.processes import run_captured
from core.agent_runtime.tools.base import Tool, tool_parameters
from core.harness.permissions import is_sensitive_path

_MAX_MATCHES = 200
_MAX_SCAN_ENTRIES = 50_000
_MAX_CONTEXT_LINES = 50
_MAX_CONTENT_LINES = 1_000
_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
_MODES = ("content", "files_with_matches", "count")

# The pure-Python fallback ignores .gitignore; an unbounded scan of a big
# workspace reads hundreds of thousands of files and pins the service.
_MAX_MATCHED_FILES = 1_000
_MAX_PY_SCAN_FILES = 50_000
_PY_SCAN_BUDGET_S = 30.0
_TOOL_TIMEOUT_S = 120.0


@dataclass(slots=True)
class _Match:
    path: Path
    rel: str
    line: int
    text: str


def _clamped(value: Any, *, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


_RG_UNREADABLE_PATH = re.compile(
    r"(permission denied|拒绝访问|access is denied|os error (?:5|13)\b)",
    re.IGNORECASE,
)


def _rg_failed_only_on_unreadable_paths(stderr: bytes) -> bool:
    """True when rg's error exit came only from paths it could not open.

    rg keeps searching the readable tree and exits 2 when any single path
    raises (permission denied, locked file); stdout is still complete for
    everything it could read. A workspace with unreadable temp directories
    therefore sent every whole-workspace grep into the pure-Python walk
    instead of answering from rg's output.
    """
    lines = [
        line.strip()
        for line in stderr.decode("utf-8", errors="replace").splitlines()
        if line.strip()
    ]
    return bool(lines) and all(_RG_UNREADABLE_PATH.search(line) for line in lines)


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Regular expression to search for.",
            },
            "path": {
                "type": "string",
                "description": "Directory to search (relative to workspace; default workspace root).",
            },
            "include": {
                "type": "string",
                "description": "Optional glob to limit files, e.g. '*.py'.",
            },
            "output_mode": {
                "type": "string",
                "enum": list(_MODES),
                "description": (
                    "content (default) returns matching lines; files_with_matches "
                    "returns only file paths; count returns per-file match counts."
                ),
            },
            "context": {
                "type": "integer",
                "description": (
                    "Lines of context before and after each match (like grep -C). "
                    "Default 0."
                ),
            },
            "context_before": {
                "type": "integer",
                "description": "Lines of context before each match (overrides context).",
            },
            "context_after": {
                "type": "integer",
                "description": "Lines of context after each match (overrides context).",
            },
            "case_insensitive": {
                "type": "boolean",
                "description": "Match case-insensitively (like grep -i). Default false.",
            },
            "head_limit": {
                "type": "integer",
                "description": (
                    f"Max matches to return (default {_MAX_MATCHES}); 0 means the "
                    "hard cap."
                ),
            },
        },
        "required": ["pattern"],
    }
)
class GrepTool(Tool):
    """Search file contents by regex, returning ``path:line:text`` matches."""

    def __init__(self, workspace: str, *, protect_sensitive_paths: bool = True):
        # Resolved like the search roots below, so results are relative to it
        # even when the workspace is reached through a link (/tmp on macOS).
        self._workspace = str(Path(workspace).resolve())
        self._protect = protect_sensitive_paths

    @property
    def name(self) -> str:
        return "grep"

    @property
    def description(self) -> str:
        return (
            "Search file contents by regular expression. Returns matching "
            "`path:line:text` lines, or file paths / per-file counts with "
            "`output_mode`. Optionally restrict files with `include` (e.g. "
            "'*.py'), add surrounding lines with `context`, and match "
            "case-insensitively."
        )

    @property
    def read_only(self) -> bool:
        return True

    @property
    def timeout_s(self) -> float:
        return _TOOL_TIMEOUT_S

    async def execute(self, **kwargs: Any) -> Any:
        pattern = kwargs.get("pattern", "")
        if not pattern:
            return "Error: pattern is required."
        mode = str(kwargs.get("output_mode") or "content")
        if mode not in _MODES:
            return f"Error: output_mode must be one of {', '.join(_MODES)}."
        rel = kwargs.get("path") or "."
        include = kwargs.get("include")
        root = (Path(self._workspace) / rel).resolve()
        if not root.exists():
            return f"Error: path not found: {rel}"

        context = _clamped(
            kwargs.get("context"), low=0, high=_MAX_CONTEXT_LINES, default=0
        )
        before = (
            context
            if kwargs.get("context_before") is None
            else _clamped(
                kwargs.get("context_before"),
                low=0,
                high=_MAX_CONTEXT_LINES,
                default=context,
            )
        )
        after = (
            context
            if kwargs.get("context_after") is None
            else _clamped(
                kwargs.get("context_after"),
                low=0,
                high=_MAX_CONTEXT_LINES,
                default=context,
            )
        )
        head_limit = _clamped(
            kwargs.get("head_limit"), low=0, high=_MAX_MATCHES * 5, default=_MAX_MATCHES
        )
        if head_limit == 0:
            head_limit = _MAX_MATCHES * 5
        ignore_case = bool(kwargs.get("case_insensitive"))

        # Either search can take seconds (rg is allowed 30). Neither runs on
        # the event loop, which the service shares with every other session.
        if shutil.which("rg"):
            outcome = await self._ripgrep(pattern, root, include, mode, ignore_case)
        else:
            outcome = await asyncio.to_thread(
                self._python_grep, pattern, root, include, mode, ignore_case
            )
        if outcome is None:
            return f"Error: invalid regular expression: {pattern}"
        found, stopped = outcome
        if mode == "content" and (before or after):
            rendered = await asyncio.to_thread(
                self._render, mode, found, before, after, head_limit
            )
        else:
            rendered = self._render(mode, found, before, after, head_limit)
        if stopped:
            return f"{rendered}\n... ({stopped})"
        return rendered

    # -- search backends -------------------------------------------------------

    async def _ripgrep(
        self,
        pattern: str,
        root: Path,
        include: str | None,
        mode: str,
        ignore_case: bool,
    ) -> tuple[list[_Match] | list[str] | dict[str, int], str | None] | None:
        argv = ["rg", "--no-heading", "--color", "never"]
        # Every match starts with its file's path, ended by NUL, so the path
        # can be checked against the protected-path guard below.
        argv += ["--with-filename", "--null"]
        if mode == "content":
            argv.append("--line-number")
        elif mode == "files_with_matches":
            argv.append("--files-with-matches")
        else:
            argv.append("--count")
        if ignore_case:
            argv.append("-i")
        # Both come from the model: attached with "=" they stay values, so a
        # pattern like "--pre=<program>" can't make rg run a program.
        if include:
            argv.append(f"--glob={include}")
        argv += [f"--regexp={pattern}", "--", str(root)]
        try:
            # An interrupted turn ends rg instead of leaving it searching.
            result = await run_captured(argv, timeout=30)
        except OSError:
            result = None
        if result is None:
            return await asyncio.to_thread(
                self._python_grep, pattern, root, include, mode, ignore_case
            )
        returncode, stdout, stderr = result
        if returncode not in (0, 1):  # 1 = no matches; >1 = error
            if b"regex parse error" in stderr.lower():
                return None
            # rg exits 2 when some path it skipped could not be opened
            # (permission denied, locked file) even though the search itself
            # completed — stdout is still complete for the readable tree.
            # Falling back to the Python walk here ignored .gitignore and
            # crawled the whole workspace (see _rg_failed_only_on_unreadable_paths).
            if not _rg_failed_only_on_unreadable_paths(stderr):
                return await asyncio.to_thread(
                    self._python_grep, pattern, root, include, mode, ignore_case
                )
        text = stdout.decode("utf-8", errors="replace")
        if mode == "files_with_matches":
            files: list[str] = []
            for path in text.split("\0"):
                if path and not (self._protect and is_sensitive_path(path)):
                    files.append(self._relativize(path))
            return files, None
        if mode == "count":
            counts: dict[str, int] = {}
            for line in text.splitlines():
                path, sep, number = line.partition("\0")
                if not sep or (self._protect and is_sensitive_path(path)):
                    continue
                try:
                    counts[self._relativize(path)] = int(number.strip() or 0)
                except ValueError:
                    continue
            return counts, None
        matches: list[_Match] = []
        for line in text.splitlines():
            path, sep, rest = line.partition("\0")
            if not sep or (self._protect and is_sensitive_path(path)):
                continue
            lineno, sep2, content = rest.partition(":")
            if not sep2:
                continue
            try:
                line_no = int(lineno)
            except ValueError:
                continue
            matches.append(
                _Match(
                    Path(path) if os.path.isabs(path) else root / path,
                    self._relativize(path),
                    line_no,
                    content,
                )
            )
        return matches, None

    def _python_grep(
        self,
        pattern: str,
        root: Path,
        include: str | None,
        mode: str = "content",
        ignore_case: bool = False,
    ) -> tuple[list[_Match] | list[str] | dict[str, int], str | None] | None:
        try:
            regex = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
        except re.error:
            return None
        stopped: list[str | None] = [None]

        def targets():
            # Bounded: this walk ignores .gitignore, so an unbounded scan of a
            # big workspace reads hundreds of thousands of files and pins the
            # service (one core) for tens of minutes.
            deadline = time.monotonic() + _PY_SCAN_BUDGET_S
            for scanned, file in enumerate(self._walk_targets(root, include), start=1):
                if scanned > _MAX_PY_SCAN_FILES:
                    stopped[0] = (
                        f"scan stopped after {_MAX_PY_SCAN_FILES} files; "
                        "narrow the path or pattern"
                    )
                    return
                if time.monotonic() > deadline:
                    stopped[0] = (
                        f"scan stopped after {_PY_SCAN_BUDGET_S:g}s; "
                        "narrow the path or pattern"
                    )
                    return
                yield file

        if mode == "files_with_matches":
            files: list[str] = []
            for file in targets():
                if self._protect and is_sensitive_path(str(file)):
                    continue
                try:
                    text = file.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                if any(regex.search(line) for line in text.splitlines()):
                    files.append(os.path.relpath(file, self._workspace))
                    if len(files) >= _MAX_MATCHED_FILES:
                        stopped[0] = (
                            f"stopped after {_MAX_MATCHED_FILES} matching files; "
                            "narrow the pattern"
                        )
                        break
            return files, stopped[0]
        if mode == "count":
            counts: dict[str, int] = {}
            for file in targets():
                if self._protect and is_sensitive_path(str(file)):
                    continue
                try:
                    text = file.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                count = sum(1 for line in text.splitlines() if regex.search(line))
                if count:
                    counts[os.path.relpath(file, self._workspace)] = count
                    if len(counts) >= _MAX_MATCHED_FILES:
                        stopped[0] = (
                            f"stopped after {_MAX_MATCHED_FILES} matching files; "
                            "narrow the pattern"
                        )
                        break
            return counts, stopped[0]
        results: list[_Match] = []
        for file in targets():
            if self._protect and is_sensitive_path(str(file)):
                continue
            try:
                text = file.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            rel = os.path.relpath(file, self._workspace)
            for i, line in enumerate(text.splitlines(), 1):
                if regex.search(line):
                    results.append(_Match(file, rel, i, line[:300]))
                    if len(results) > _MAX_MATCHES * 5:
                        return results, stopped[0]
        return results, stopped[0]

    def _walk_targets(self, root: Path, include: str | None):
        return [root] if root.is_file() else self._walk(root, include)

    def _walk(self, root: Path, include: str | None):
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            for name in filenames:
                if include and not Path(name).match(include):
                    continue
                yield Path(dirpath) / name

    # -- rendering -------------------------------------------------------------

    def _render(
        self,
        mode: str,
        found: list[_Match] | list[str] | dict[str, int],
        before: int,
        after: int,
        head_limit: int,
    ) -> str:
        if mode == "files_with_matches":
            files = list(found) if not isinstance(found, dict) else list(found)
            if not files:
                return "No matches."
            shown = files[:head_limit]
            suffix = (
                f"\n... ({len(files) - len(shown)} more files; refine the pattern)"
                if len(files) > len(shown)
                else ""
            )
            return "\n".join(shown) + suffix
        if mode == "count":
            counts = found if isinstance(found, dict) else {}
            if not counts:
                return "No matches."
            items = list(counts.items())
            shown = items[:head_limit]
            suffix = (
                f"\n... ({len(items) - len(shown)} more files; refine the pattern)"
                if len(items) > len(shown)
                else ""
            )
            total = sum(count for _, count in items)
            return (
                "\n".join(f"{rel}:{count}" for rel, count in shown)
                + f"\n(total {total} matches in {len(items)} files)"
                + suffix
            )

        matches = found if isinstance(found, list) else []
        if not matches:
            return "No matches."
        shown = matches[:head_limit]
        suffix = (
            f"\n... ({len(matches) - len(shown)} more matches; refine the pattern)"
            if len(matches) > len(shown)
            else ""
        )
        if before or after:
            body = self._render_context(shown, before, after)
        else:
            body = "\n".join(
                f"{match.rel}:{match.line}:{match.text}" for match in shown
            )
        return body + suffix

    def _render_context(self, matches: list[_Match], before: int, after: int) -> str:
        grouped: dict[str, list[_Match]] = {}
        for match in matches:
            grouped.setdefault(match.rel, []).append(match)

        lines_out: list[str] = []
        for rel, file_matches in grouped.items():
            try:
                file_lines = (
                    file_matches[0]
                    .path.read_text(encoding="utf-8", errors="replace")
                    .splitlines()
                )
            except OSError:
                continue
            match_lines = {match.line for match in file_matches}
            spans: list[tuple[int, int]] = []
            for line_no in sorted(match_lines):
                start = max(1, line_no - before)
                end = min(len(file_lines), line_no + after)
                if end < 1:
                    continue
                if spans and start <= spans[-1][1] + 1:
                    spans[-1] = (spans[-1][0], max(spans[-1][1], end))
                else:
                    spans.append((start, end))
            for start, end in spans:
                for line_no in range(start, end + 1):
                    marker = ":" if line_no in match_lines else "-"
                    text = file_lines[line_no - 1][:300]
                    lines_out.append(f"{rel}{marker}{line_no}{marker}{text}")
                    if len(lines_out) >= _MAX_CONTENT_LINES:
                        lines_out.append(
                            "... [context output capped; narrow the search or "
                            "lower the context size]"
                        )
                        return "\n".join(lines_out)
                lines_out.append("--")
        if lines_out and lines_out[-1] == "--":
            lines_out.pop()
        return "\n".join(lines_out)

    def _relativize(self, path: str) -> str:
        if os.path.isabs(path):
            try:
                return os.path.relpath(path, self._workspace)
            except ValueError:
                return path
        return path


class _GlobStop(Exception):
    """Internal control flow: stop a glob walk once a cap is reached."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _entry_is_link(entry: os.DirEntry) -> bool:
    try:
        if entry.is_symlink():
            return True
        is_junction = getattr(entry, "is_junction", None)
        return bool(is_junction()) if is_junction is not None else False
    except OSError:
        return True


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Glob pattern, e.g. '**/*.py' or 'src/*.ts'.",
            },
            "path": {
                "type": "string",
                "description": "Base directory (relative to workspace; default root).",
            },
        },
        "required": ["pattern"],
    }
)
class GlobTool(Tool):
    """List files matching a glob pattern, workspace-relative."""

    def __init__(self, workspace: str, *, protect_sensitive_paths: bool = True):
        # Resolved like the search roots below, so results are relative to it
        # even when the workspace is reached through a link (/tmp on macOS).
        self._workspace = str(Path(workspace).resolve())
        self._protect = protect_sensitive_paths

    @property
    def name(self) -> str:
        return "glob"

    @property
    def description(self) -> str:
        return (
            "List files matching a glob pattern (e.g. '**/*.py'), workspace-relative."
        )

    @property
    def read_only(self) -> bool:
        return True

    @property
    def timeout_s(self) -> float:
        return _TOOL_TIMEOUT_S

    async def execute(self, **kwargs: Any) -> Any:
        pattern = kwargs.get("pattern", "")
        if not pattern:
            return "Error: pattern is required."
        # A deep tree takes a while to walk: not on the event loop either.
        return await asyncio.to_thread(self._glob, pattern, kwargs.get("path"))

    def _glob(self, pattern: str, path: str | None) -> str:
        base = (Path(self._workspace) / (path or ".")).resolve()
        if not base.exists():
            return f"Error: path not found: {path}"
        if not base.is_dir():
            return "No files matched."
        normalized = str(pattern).strip().replace("\\", "/")
        if (
            not normalized
            or normalized.endswith("/")
            or normalized.startswith("/")
            or (len(normalized) >= 2 and normalized[1] == ":")
        ):
            return "No files matched."
        raw_parts = [part for part in normalized.split("/") if part not in ("", ".")]
        if not raw_parts or ".." in raw_parts:
            return "No files matched."
        parts: list[str] = []
        for part in raw_parts:
            if part == "**" and parts and parts[-1] == "**":
                continue
            parts.append(part)
        pattern_parts = tuple(parts)

        matches: list[str] = []
        entries_scanned = 0
        listings: dict[Path, tuple[list[tuple[Path, str]], list[tuple[Path, str]]]] = {}
        stop_reason: str | None = None

        def list_dir(
            directory: Path,
        ) -> tuple[list[tuple[Path, str]], list[tuple[Path, str]]]:
            nonlocal entries_scanned
            cached = listings.get(directory)
            if cached is not None:
                return cached
            files: list[tuple[Path, str]] = []
            dirs: list[tuple[Path, str]] = []
            try:
                with os.scandir(directory) as iterator:
                    raw_entries = []
                    for entry in iterator:
                        entries_scanned += 1
                        if entries_scanned > _MAX_SCAN_ENTRIES:
                            raise _GlobStop("scan")
                        raw_entries.append(entry)
            except OSError:
                listings[directory] = (files, dirs)
                return files, dirs
            raw_entries.sort(key=lambda entry: entry.name.casefold())
            for entry in raw_entries:
                try:
                    if _entry_is_link(entry):
                        # Never descend through links/junctions (loops and
                        # workspace escapes); a link to a file may still
                        # match, as pathlib's glob does.
                        if entry.is_file(follow_symlinks=True):
                            files.append((Path(entry.path), entry.name))
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name in _SKIP_DIRS:
                            continue
                        dirs.append((Path(entry.path), entry.name))
                    elif entry.is_file(follow_symlinks=False):
                        files.append((Path(entry.path), entry.name))
                except OSError:
                    continue
            listings[directory] = (files, dirs)
            return files, dirs

        def record(file_path: Path) -> None:
            if self._protect and is_sensitive_path(str(file_path)):
                return
            # POSIX-style separators: the model file-reads these paths and
            # Claude-Code-style tools report them this way on every OS.
            matches.append(Path(os.path.relpath(file_path, self._workspace)).as_posix())
            if len(matches) > _MAX_MATCHES:
                raise _GlobStop("capped")

        stack: list[tuple[Path, tuple[str, ...]]] = [(base, pattern_parts)]
        try:
            while stack:
                directory, remaining = stack.pop()
                head = remaining[0]
                rest = remaining[1:]
                if head == "**":
                    if not rest:
                        files, dirs = list_dir(directory)
                        for file_path, _name in files:
                            record(file_path)
                        for child, _name in reversed(dirs):
                            stack.append((child, remaining))
                    else:
                        _files, dirs = list_dir(directory)
                        # ``**`` may consume one directory: revisit each child
                        # with the same pattern tail.
                        for child, _name in reversed(dirs):
                            stack.append((child, remaining))
                        # ...or zero directories: match ``rest`` here next.
                        stack.append((directory, rest))
                else:
                    files, dirs = list_dir(directory)
                    if not rest:
                        for file_path, name in files:
                            if fnmatch(name, head):
                                record(file_path)
                    else:
                        for child, name in reversed(dirs):
                            if fnmatch(name, head):
                                stack.append((child, rest))
        except _GlobStop as exc:
            stop_reason = exc.reason

        if not matches:
            if stop_reason == "scan":
                return (
                    "No files matched "
                    f"(scan stopped after {_MAX_SCAN_ENTRIES} entries; "
                    "narrow the pattern or path)."
                )
            return "No files matched."
        out = matches[:_MAX_MATCHES]
        if stop_reason == "capped":
            suffix = (
                f"\n... (results capped at {_MAX_MATCHES}; narrow the pattern or path)"
            )
        elif stop_reason == "scan":
            suffix = (
                f"\n... (scan stopped after {_MAX_SCAN_ENTRIES} entries; "
                "refine the pattern or path)"
            )
        else:
            suffix = ""
        return "\n".join(out) + suffix
