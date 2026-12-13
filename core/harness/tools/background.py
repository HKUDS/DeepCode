"""Start, read, and stop shell processes owned by one live agent session."""

from __future__ import annotations

import asyncio
import atexit
import codecs
import os
import re
import signal
import uuid
from dataclasses import dataclass, field
from typing import Any

from core.agent_runtime.processes import start_process_group
from core.agent_runtime.tools.base import Tool, ToolResult, tool_parameters
from core.harness.sandbox import WrappedCommand, background_command_argv

_MAX_SHELLS = 16
_MAX_FINISHED = 24
_OUTPUT_CAP = 30_000
_WAIT_CAP_SECONDS = 30.0


@dataclass
class BackgroundShell:
    id: str
    process: asyncio.subprocess.Process
    output: str = ""
    truncated: bool = False
    tree_stopped: bool = False
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    exit_code: int | None = None
    waiter: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self.exit_code is None

    def status(self) -> str:
        return "running" if self.running else f"exited (code {self.exit_code})"

    def append(self, text: str) -> None:
        combined = self.output + text
        self.truncated |= len(combined) > _OUTPUT_CAP
        self.output = combined[-_OUTPUT_CAP:]
        self.changed.set()

    def stop_tree(self) -> None:
        if self.tree_stopped:
            return
        try:
            if os.name == "nt":
                # The registered process owns the kill-on-close Windows job.
                if self.process.returncode is None:
                    self.process.kill()
            else:
                os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.tree_stopped = True


class BackgroundShells:
    """A session capability. Output and handles never enter a workspace-wide table."""

    def __init__(self) -> None:
        self._shells: dict[str, BackgroundShell] = {}
        self._lock = asyncio.Lock()
        self._closed = False

    async def start(
        self, *, cwd: str, env: dict[str, str], wrapped: WrappedCommand
    ) -> BackgroundShell:
        async with self._lock:
            if self._closed:
                raise RuntimeError("this session is closed")
            if sum(shell.running for shell in self._shells.values()) >= _MAX_SHELLS:
                raise RuntimeError(
                    "background shell limit reached; stop one with bash_kill"
                )
            proc = await start_process_group(
                *background_command_argv(wrapped),
                cwd=cwd,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            shell = BackgroundShell(id=f"bash-{uuid.uuid4().hex}", process=proc)
            self._shells[shell.id] = shell
            atexit.register(shell.stop_tree)
            shell.waiter = asyncio.create_task(self._supervise(shell, wrapped))
            return shell

    async def _supervise(self, shell: BackgroundShell, wrapped: WrappedCommand) -> None:
        proc = shell.process

        async def drain() -> None:
            assert proc.stdout is not None
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            while chunk := await proc.stdout.read(8192):
                shell.append(decoder.decode(chunk))
            shell.append(decoder.decode(b"", final=True))

        reader = asyncio.create_task(drain())
        try:
            # Process.wait() can wait for pipe EOF after the leader has exited.
            # Reap its group before waiting for an inherited pipe to close.
            while proc.returncode is None:
                await asyncio.sleep(0.05)
        finally:
            try:
                shell.stop_tree()
                await asyncio.wait_for(reader, 2)
            except TimeoutError:
                pass
            finally:
                atexit.unregister(shell.stop_tree)
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
                if proc.returncode is None:
                    await proc.wait()
                shell.exit_code = proc.returncode
                shell.changed.set()
                wrapped.cleanup()
                finished = [item for item in self._shells.values() if not item.running]
                for item in finished[:-_MAX_FINISHED]:
                    self._shells.pop(item.id, None)

    def get(self, shell_id: str) -> BackgroundShell | None:
        return self._shells.get(shell_id)

    async def kill(self, shell: BackgroundShell) -> None:
        if shell.running:
            shell.stop_tree()
        if shell.waiter is not None:
            await asyncio.shield(shell.waiter)

    async def aclose(self) -> None:
        self._closed = True
        async with self._lock:
            shells = list(self._shells.values())
        await asyncio.gather(*(self.kill(shell) for shell in shells))
        self._shells.clear()

    async def read_output(
        self,
        shell: BackgroundShell,
        *,
        filter_pattern: str | None = None,
        wait_seconds: float = 0.0,
    ) -> tuple[str, bool]:
        try:
            regex = (
                re.compile(filter_pattern, re.IGNORECASE) if filter_pattern else None
            )
        except re.error as exc:
            return f"Error: invalid filter regular expression: {exc}", False
        if wait_seconds > 0 and not shell.output and shell.running:
            shell.changed.clear()
            try:
                await asyncio.wait_for(
                    shell.changed.wait(), min(wait_seconds, _WAIT_CAP_SECONDS)
                )
            except TimeoutError:
                pass
        text, shell.output = shell.output, ""
        truncated, shell.truncated = shell.truncated, False
        if regex is not None:
            text = "\n".join(line for line in text.splitlines() if regex.search(line))
        if truncated:
            text = "... [older unread output truncated]\n" + text
        return text, regex is not None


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
            return f"Error: no background shell {shell_id!r} in this session."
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
            return f"Error: no background shell {shell_id!r} in this session."
        was_running = shell.running
        await self._shells.kill(shell)
        return ToolResult(
            f"{shell_id}: {'stopped' if was_running else 'already exited'} "
            f"({shell.status()})",
            metadata={"shell_id": shell_id, "exit_code": shell.exit_code},
        )
