"""PowerShell tool for Windows workspaces.

DEEPCODE's shell tool speaks bash. On Windows that means Git Bash, which is a
good fit for POSIX scripts but the wrong host for the cmdlets Windows users
actually reach for (`Get-ChildItem`, `Select-String`, `robocopy`) and for
paths written `C:\\...`.

This tool runs a script with the host PowerShell, without going through bash:

* ``pwsh`` (PowerShell 7) is preferred, then ``powershell.exe`` (5.1)
* the script is passed as one ``-Command`` argument, so argv is never re-parsed
  by another shell
* the workspace is the working directory; nothing is sandboxed (the bash
  sandbox is POSIX-specific), so this tool is never offered in a read-only
  workspace
* output is capped like the bash tool's, and the process tree is terminated on
  timeout or cancellation

Exit codes are interpreted through :mod:`powershell_semantics`: a native
cmdlet exits 0 whether or not it found anything, while ``grep``/``rg``/
``findstr`` use 1 for "no match" and ``robocopy`` packs 0-7 as success.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from typing import Any

from core.agent_runtime.processes import (
    start_process_group,
    terminate_process_tree,
)
from core.agent_runtime.tools.base import Tool, ToolResult, tool_parameters
from core.harness.tools.powershell_semantics import describe_exit

_MAX_OUTPUT_CHARS = 30_000
_DEFAULT_TIMEOUT_S = 120.0
_MAX_TIMEOUT_S = 600.0
_AUTO = object()


def host_shell() -> tuple[str, ...] | None:
    """The PowerShell argv prefix, or ``None`` when no host is installed.

    ``pwsh`` first: it is the same language on every OS and has the operators
    (``&&``, ``||``, ternary) 5.1 lacks. ``powershell.exe`` is the Windows
    fallback that is always present there.
    """

    for candidate in ("pwsh", "powershell"):
        executable = shutil.which(candidate)
        if executable:
            return (
                executable,
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
            )
    return None


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The PowerShell script to run.",
            },
            "timeout": {
                "type": "number",
                "description": (
                    f"Timeout in seconds (default {int(_DEFAULT_TIMEOUT_S)}, "
                    f"max {int(_MAX_TIMEOUT_S)})."
                ),
            },
        },
        "required": ["command"],
    }
)
class PowerShellTool(Tool):
    """Run a PowerShell command in the workspace."""

    def __init__(
        self,
        workspace: str,
        *,
        shell: tuple[str, ...] | None | object = _AUTO,
        read_only_workspace: bool = False,
    ) -> None:
        self._workspace = str(workspace)
        self._shell = host_shell() if shell is _AUTO else shell
        self._read_only_workspace = read_only_workspace

    @property
    def name(self) -> str:
        return "powershell"

    @property
    def description(self) -> str:
        if self._shell and os.path.basename(self._shell[0]).lower().startswith("pwsh"):
            edition = (
                "PowerShell 7 (pwsh): `&&`/`||`, ternary and null-coalescing work."
            )
        else:
            edition = (
                "Windows PowerShell 5.1: `&&`/`||` are a parser error (use "
                "`A; if ($?) { B }`), and do not redirect a native exe's "
                "stderr with `2>&1`."
            )
        return (
            "Run a PowerShell script in the workspace and return its output. "
            f"{edition} Native cmdlets exit 0 regardless of results; grep/rg/"
            "findstr exit 1 on no match and robocopy uses 0-7 for success, "
            "which this tool accounts for. Prefer the bash tool for POSIX "
            "scripts."
        )

    async def execute(self, **kwargs: Any) -> Any:
        command = str(kwargs.get("command") or "")
        if not command.strip():
            return "Error: command is required."
        if self._shell is None:
            return (
                "Error: PowerShell is not installed (looked for pwsh and "
                "powershell). Use the bash tool instead."
            )
        if self._read_only_workspace:
            return (
                "Error: PowerShell is unavailable in a read-only workspace; "
                "it cannot be sandboxed like the bash tool."
            )
        try:
            timeout = float(kwargs.get("timeout") or _DEFAULT_TIMEOUT_S)
        except (TypeError, ValueError):
            timeout = _DEFAULT_TIMEOUT_S
        timeout = max(1.0, min(timeout, _MAX_TIMEOUT_S))

        try:
            process = await start_process_group(
                *self._shell,
                command,
                cwd=self._workspace,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as exc:
            return f"Error: could not start PowerShell: {exc}"

        try:
            output, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            await terminate_process_tree(process)
            return f"Error: PowerShell command timed out after {timeout:g}s."
        except asyncio.CancelledError:
            await terminate_process_tree(process)
            raise

        text = (output or b"").decode("utf-8", errors="replace")
        exit_code = process.returncode or 0
        verdict = describe_exit(command, exit_code)
        truncated = len(text) > _MAX_OUTPUT_CHARS
        if truncated:
            text = (
                text[:_MAX_OUTPUT_CHARS]
                + f"\n... (output truncated at {_MAX_OUTPUT_CHARS} characters)"
            )
        header = f"exit {exit_code}"
        if verdict.message:
            header = f"{header} ({verdict.message})"
        body = f"{header}\n{text}" if text else header
        return ToolResult(
            body,
            is_error=verdict.is_error,
            metadata={"exit_code": exit_code, "truncated": truncated},
        )


__all__ = ["PowerShellTool", "host_shell"]
