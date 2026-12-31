"""Just-in-time subdirectory instructions (Gemini CLI's context discovery).

Preloading a monorepo's whole instruction tree wastes tokens and buries the
rules that matter. Instead, when the agent first touches a file, load the
nearest not-yet-seen ``AGENTS.md`` / ``DEEPCODE.md`` / ``CLAUDE.md`` between
that file and the workspace root, once per session.

Boundaries: only files inside the workspace (a symlink escaping it is
ignored), a per-file cap and a session total cap, and no loading through a
path the agent has not touched.
"""

from __future__ import annotations

from pathlib import Path

_CANDIDATES = ("AGENTS.md", "DEEPCODE.md", "CLAUDE.md")
_MARKER = "\n\n--- Newly discovered project context ---\n\n"


class JitContextProvider:
    """Load each subdirectory's instructions when a tool first touches it."""

    def __init__(
        self,
        workspace: str | Path,
        *,
        max_file_chars: int = 6_000,
        max_total_chars: int = 10_000,
    ) -> None:
        self._workspace = Path(workspace).resolve()
        self._max_file_chars = max(0, max_file_chars)
        self._remaining = max(0, max_total_chars)
        self._loaded: set[str] = set()

    @property
    def loaded_paths(self) -> frozenset[str]:
        return frozenset(self._loaded)

    def _inside(self, target: Path) -> bool:
        return target == self._workspace or self._workspace in target.parents

    def _chain(self, start: Path) -> list[Path]:
        """Directories from ``start`` up to the workspace root, nearest first."""
        directories: list[Path] = []
        current = start
        while True:
            directories.append(current)
            if current == self._workspace:
                break
            if self._workspace not in current.parents:
                break
            current = current.parent
        if directories and directories[-1] != self._workspace:
            directories.append(self._workspace)
        return directories

    def discover(self, target: str | Path) -> str:
        """Return the new context for ``target``, or ``""`` when nothing is new."""
        if self._remaining <= 0:
            return ""
        try:
            path = Path(target)
            if not path.is_absolute():
                path = self._workspace / path
            path = path.resolve()
        except OSError:
            return ""
        if not self._inside(path):
            return ""
        start = path if path.is_dir() else path.parent
        if not self._inside(start):
            return ""

        sections: list[str] = []
        for directory in self._chain(start):
            for name in _CANDIDATES:
                candidate = directory / name
                if not candidate.is_file():
                    continue
                try:
                    resolved = candidate.resolve()
                except OSError:
                    continue
                if not self._inside(resolved):
                    continue
                key = str(resolved)
                if key in self._loaded:
                    continue
                try:
                    body = candidate.read_text(
                        encoding="utf-8", errors="replace"
                    ).strip()
                except OSError:
                    continue
                if not body:
                    self._loaded.add(key)
                    continue
                budget = min(self._max_file_chars, self._remaining)
                if budget <= 0:
                    return _join(sections)
                clipped = body[:budget]
                if len(body) > budget:
                    clipped += "\n… [truncated]"
                self._loaded.add(key)
                self._remaining -= len(clipped)
                try:
                    display = candidate.relative_to(self._workspace)
                except ValueError:
                    display = candidate
                sections.append(f"### {display}\n{clipped}")
                if self._remaining <= 0:
                    return _join(sections)
        return _join(sections)


def _join(sections: list[str]) -> str:
    if not sections:
        return ""
    return _MARKER + "\n\n".join(sections)


__all__ = ["JitContextProvider"]
