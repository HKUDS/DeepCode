"""PowerShell exit-code semantics.

PowerShell-native cmdlets signal failure through terminating errors, not exit
codes: ``Select-String`` exits 0 on no match, ``Compare-Object`` exits 0
regardless. External executables invoked from PowerShell *do* set
``$LASTEXITCODE``, and several use non-zero codes to carry information:

* ``grep`` / ``rg`` / ``findstr``: 1 means "no match", 2+ is an error.
* ``robocopy``: 0-7 is success (the code is a bitfield), 8+ is a failure.

Interpreting those as errors makes an agent report a false failure and retry
work that already succeeded — the most common "CI failed but nothing is wrong"
Windows gotcha. The mapping is applied to the *last* pipeline segment, since
that is what determines the exit code of the whole line. It is deliberately
only used for interpretation: a wrong guess here changes a message, never a
permission decision.
"""

from __future__ import annotations

import re
from collections.abc import Callable

__all__ = ["CommandVerdict", "describe_exit"]

_SEMANTIC = Callable[[int], "CommandVerdict | None"]


class CommandVerdict:
    """What a non-zero exit code means for one command."""

    __slots__ = ("is_error", "message")

    def __init__(self, is_error: bool, message: str | None = None) -> None:
        self.is_error = is_error
        self.message = message

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"CommandVerdict(is_error={self.is_error}, message={self.message!r})"


def _grep(exit_code: int) -> CommandVerdict | None:
    if exit_code == 1:
        return CommandVerdict(False, "No matches found")
    if exit_code >= 2:
        return CommandVerdict(True, f"grep failed with exit code {exit_code}")
    return None


def _robocopy(exit_code: int) -> CommandVerdict | None:
    if exit_code == 0:
        return CommandVerdict(False, "No files copied (already in sync)")
    if 1 <= exit_code < 8:
        if exit_code & 1:
            return CommandVerdict(False, "Files copied successfully")
        return CommandVerdict(False, "Robocopy completed (no errors)")
    return CommandVerdict(True, f"robocopy failed with exit code {exit_code}")


# Keys are lowercase command names without the .exe suffix.
#
# Deliberately omitted: `diff`, `fc`, `find`. Windows PowerShell aliases them
# to native cmdlets (`diff` -> Compare-Object, `fc` -> Format-Custom), while
# Git for Windows may resolve them to real executables with different exit
# conventions. There is no reliable reading, so the default applies.
_SEMANTICS: dict[str, _SEMANTIC] = {
    "grep": _grep,
    "rg": _grep,
    "findstr": _grep,
    "robocopy": _robocopy,
}

_OPERATOR_PREFIX = re.compile(r"^[&.]\s+")
_SEGMENT_SPLIT = re.compile(r"\|\||&&|;|\|")


def _base_command(segment: str) -> str:
    text = _OPERATOR_PREFIX.sub("", segment.strip())
    token = text.split()[0] if text.split() else ""
    token = token.strip("\"'")
    token = re.split(r"[\\/]", token)[-1] or token
    return token.lower().removesuffix(".exe")


def primary_command(command: str) -> str:
    """The command whose exit code ends up as the process exit code."""
    segments = [segment for segment in _SEGMENT_SPLIT.split(command) if segment.strip()]
    if not segments:
        return ""
    return _base_command(segments[-1])


def describe_exit(command: str, exit_code: int) -> CommandVerdict:
    """Interpret ``exit_code`` for ``command``; default is 0 = success.

    Exit 0 goes through the table as well: ``robocopy`` reports 0 as "nothing
    to do", which is worth saying out loud rather than leaving the user to
    wonder whether anything happened.
    """
    semantic = _SEMANTICS.get(primary_command(command))
    if semantic is not None:
        verdict = semantic(exit_code)
        if verdict is not None:
            return verdict
    if exit_code == 0:
        return CommandVerdict(False)
    return CommandVerdict(True, f"Command failed with exit code {exit_code}")
