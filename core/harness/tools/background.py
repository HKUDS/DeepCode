"""Background shell support: start, read, and stop long-running commands.

A coding agent needs to keep a dev server, watcher, or long build running
while it continues working. Foreground ``bash`` waits for exit, so this module
adds a small per-workspace registry: ``bash`` with ``run_in_background``
starts a process group, appends its output to a log file, and returns a shell
id; ``bash_output`` reads new output; ``bash_kill`` stops the whole tree.

Shells outlive a single Turn (the registry is process-global, keyed by
workspace) but not the service: an ``atexit`` hook terminates whatever is
still running so a restart never leaves orphan servers.
"""

from __future__ import annotations

import asyncio
import atexit
import codecs
import hashlib
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.agent_runtime.processes import (
    start_process_group,
    terminate_process_tree,
)
from core.agent_runtime.tools.base import Tool, ToolResult, tool_parameters

_MAX_SHELLS = 16
_MAX_FINISHED = 24
_OUTPUT_CAP = 30_000
_READ_CHUNK = 4 * 1024 * 1024
_WAIT_CAP_SECONDS = 30.0


@dataclass
class BackgroundShell:
    id: str
    command: str
    process: asyncio.subprocess.Process
    log_path: Path
    started_at: float = field(default_factory=time.monotonic)
    exit_code: int | None = None
    read_offset: int = 0
    waiter: asyncio.Task[None] | None = None
    wrapped: Any = None

    @property
    def running(self) -> bool:
        return self.exit_code is None

    def status(self) -> str:
        if self.exit_code is None:
            return f"running (pid {self.process.pid})"
        return f"exited (code {self.exit_code})"


class BackgroundShells:
    """Own the background commands of one workspace."""

    def __init__(self, workspace: str) -> None:
        self.workspace = str(Path(workspace).resolve())
        digest = hashlib.sha1(self.workspace.encode("utf-8")).hexdigest()[:12]
        self.log_dir = Path(tempfile.gettempdir()) / "deepcode-shells" / digest
        self._shells: dict[str, BackgroundShell] = {}
        self._counter = 0

    def _ensure_log_dir(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != "nt":
            try:
                os.chmod(self.log_dir, 0o700)
            except OSError:
                pass

    async def start(
        self,
        *,
        command: str,
        argv: list[str],
        cwd: str,
        env: dict[str, str] | None,
        wrapped: Any,
    ) -> BackgroundShell:
        running = sum(1 for shell in self._shells.values() if shell.running)
        if running >= _MAX_SHELLS:
            raise RuntimeError(
                f"too many background shells ({running}); stop one with bash_kill"
            )
        self._ensure_log_dir()
        self._counter += 1
        shell_id = f"bash-{self._counter}"
        log_path = self.log_dir / f"{shell_id}-{os.getpid()}.log"
        log_handle = open(
            log_path, "w", encoding="utf-8", errors="replace", buffering=1
        )
        if os.name != "nt":
            try:
                os.chmod(log_path, 0o600)
            except OSError:
                pass
        try:
            process = await start_process_group(
                *argv,
                cwd=cwd,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except BaseException:
            log_handle.close()
            try:
                wrapped.cleanup()
            except Exception:  # noqa: BLE001 - cleanup is best effort
                pass
            raise
        shell = BackgroundShell(
            id=shell_id,
            command=command,
            process=process,
            log_path=log_path,
            wrapped=wrapped,
        )
        self._shells[shell_id] = shell
        shell.waiter = asyncio.create_task(self._drain(shell, log_handle))
        self._evict()
        return shell

    async def _drain(self, shell: BackgroundShell, log_handle: Any) -> None:
        stream = shell.process.stdout
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            if stream is not None:
                while True:
                    chunk = await stream.read(4096)
                    if not chunk:
                        break
                    text = decoder.decode(chunk)
                    if text:
                        log_handle.write(text)
                        log_handle.flush()
                tail = decoder.decode(b"", final=True)
                if tail:
                    log_handle.write(tail)
            await shell.process.wait()
        except asyncio.CancelledError:
            raise
        finally:
            shell.exit_code = shell.process.returncode
            try:
                log_handle.write(
                    f"\n[exit {shell.exit_code if shell.exit_code is not None else '?'}]\n"
                )
                log_handle.flush()
            except (OSError, ValueError):
                pass
            try:
                log_handle.close()
            except (OSError, ValueError):
                pass
            try:
                if shell.wrapped is not None:
                    shell.wrapped.cleanup()
            except Exception:  # noqa: BLE001 - cleanup is best effort
                pass
            shell.wrapped = None

    def get(self, shell_id: str) -> BackgroundShell | None:
        return self._shells.get(shell_id)

    def list(self) -> list[BackgroundShell]:
        return list(self._shells.values())

    async def kill(self, shell: BackgroundShell) -> None:
        if shell.running:
            await terminate_process_tree(shell.process)
            if shell.waiter is not None:
                try:
                    await asyncio.wait_for(asyncio.shield(shell.waiter), timeout=5)
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    pass
            if shell.exit_code is None:
                shell.exit_code = shell.process.returncode

    async def read_output(
        self,
        shell: BackgroundShell,
        *,
        filter_pattern: str | None = None,
        wait_seconds: float = 0.0,
    ) -> tuple[str, bool]:
        """Return new output since the last read and whether it was filtered."""
        regex = None
        if filter_pattern:
            try:
                regex = re.compile(filter_pattern, re.IGNORECASE)
            except re.error as exc:
                # Compile before consuming output, so a bad filter loses nothing.
                return f"Error: invalid filter regular expression: {exc}", False
        if wait_seconds > 0 and shell.running:
            await self._wait_for_change(shell, min(wait_seconds, _WAIT_CAP_SECONDS))
        start = shell.read_offset
        try:
            with open(shell.log_path, "rb") as handle:
                handle.seek(start)
                raw = handle.read(_READ_CHUNK)
                shell.read_offset = start + len(raw)
        except OSError as exc:
            return f"Error: could not read the shell log: {exc}", False
        text = raw.decode("utf-8", errors="replace")
        truncated = len(raw) == _READ_CHUNK
        filtered = False
        if regex is not None:
            lines = [line for line in text.splitlines() if regex.search(line)]
            text = "\n".join(lines)
            filtered = True
        if len(text) > _OUTPUT_CAP:
            text = text[-_OUTPUT_CAP:]
            truncated = True
        if truncated:
            text += "\n... [output truncated; read again for the remainder]"
        return text, filtered

    async def _wait_for_change(self, shell: BackgroundShell, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if (
                shell.exit_code is not None
                or _log_size(shell.log_path) > shell.read_offset
            ):
                return
            await asyncio.sleep(0.05)

    def _evict(self) -> None:
        finished = [shell for shell in self._shells.values() if not shell.running]
        if len(finished) <= _MAX_FINISHED:
            return
        finished.sort(key=lambda shell: shell.started_at)
        for shell in finished[: len(finished) - _MAX_FINISHED]:
            self._shells.pop(shell.id, None)
            try:
                shell.log_path.unlink()
            except OSError:
                pass

    def shutdown(self) -> None:
        """Best-effort synchronous kill for interpreter exit."""
        for shell in self._shells.values():
            if not shell.running:
                continue
            try:
                if os.name == "nt":
                    import subprocess

                    subprocess.run(
                        ["taskkill", "/PID", str(shell.process.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=5,
                    )
                else:
                    os.killpg(shell.process.pid, 9)
            except (OSError, ValueError):
                pass


def _log_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


_REGISTRIES: dict[str, BackgroundShells] = {}


def get_background_shells(workspace: str) -> BackgroundShells:
    key = str(Path(workspace).resolve())
    registry = _REGISTRIES.get(key)
    if registry is None:
        registry = BackgroundShells(key)
        _REGISTRIES[key] = registry
    return registry


@atexit.register
def _shutdown_registries() -> None:
    for registry in list(_REGISTRIES.values()):
        registry.shutdown()


# -- tools -------------------------------------------------------------------


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "shell_id": {
                "type": "string",
                "description": "The shell id returned by bash with run_in_background.",
            },
            "filter": {
                "type": "string",
                "description": "Optional regex; only matching output lines are returned.",
            },
            "wait_seconds": {
                "type": "number",
                "description": (
                    "Wait up to this many seconds for new output or exit "
                    f"(max {int(_WAIT_CAP_SECONDS)}). Default 0."
                ),
            },
        },
        "required": ["shell_id"],
    }
)
class BashOutputTool(Tool):
    """Read new output from a background shell."""

    def __init__(self, shells: BackgroundShells):
        self._shells = shells

    @property
    def name(self) -> str:
        return "bash_output"

    @property
    def description(self) -> str:
        return (
            "Read output produced by a background shell since the previous "
            "bash_output call. Reports whether the shell is still running. Use "
            "filter to keep only matching lines and wait_seconds to block until "
            "there is new output or the process exits."
        )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        shell_id = str(kwargs.get("shell_id") or "").strip()
        if not shell_id:
            return "Error: shell_id is required."
        shell = self._shells.get(shell_id)
        if shell is None:
            return f"Error: no background shell {shell_id!r} in this workspace."
        try:
            wait_seconds = float(kwargs.get("wait_seconds") or 0)
        except (TypeError, ValueError):
            wait_seconds = 0.0
        text, filtered = await self._shells.read_output(
            shell,
            filter_pattern=kwargs.get("filter"),
            wait_seconds=wait_seconds,
        )
        if text.startswith("Error:"):
            return text
        body = text or "(no new output)"
        return ToolResult(
            f"{shell_id}: {shell.status()}\n{body}",
            is_error=shell.exit_code not in (None, 0),
            metadata={
                "shell_id": shell_id,
                "exit_code": shell.exit_code,
                "filtered": filtered,
            },
        )


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "shell_id": {
                "type": "string",
                "description": "The shell id returned by bash with run_in_background.",
            },
        },
        "required": ["shell_id"],
    }
)
class BashKillTool(Tool):
    """Stop a background shell and its child processes."""

    def __init__(self, shells: BackgroundShells):
        self._shells = shells

    @property
    def name(self) -> str:
        return "bash_kill"

    @property
    def description(self) -> str:
        return (
            "Stop a background shell and all of its child processes. Use it for "
            "dev servers, watchers, and builds started with "
            "bash run_in_background=true when they are no longer needed."
        )

    @property
    def read_only(self) -> bool:
        return False

    async def execute(self, **kwargs: Any) -> Any:
        shell_id = str(kwargs.get("shell_id") or "").strip()
        if not shell_id:
            return "Error: shell_id is required."
        shell = self._shells.get(shell_id)
        if shell is None:
            return f"Error: no background shell {shell_id!r} in this workspace."
        was_running = shell.running
        await self._shells.kill(shell)
        return ToolResult(
            f"{shell_id}: {'stopped' if was_running else 'already exited'} "
            f"({shell.status()})",
            metadata={"shell_id": shell_id, "exit_code": shell.exit_code},
        )
