"""Native bash tool (P2).

Runs a shell command inside the P1 workspace sandbox (reusing
``core.harness.sandbox.build_exec_command`` — no duplicated sandbox logic).
Large output is capped and spilled to a temp file with an inline preview, so
a chatty command never blows the context. A small declarative preflight
refuses known-interactive scaffolds that would otherwise hang the agent.

``screen_all`` (:mod:`core.harness.command_guard`) runs before the command
reaches the shell. The destructive-command screen is always on. With
``DEEPCODE_COMMAND_SCREEN=strict`` it also refuses remote scripts piped into an
interpreter, installs from unknown package indexes and one-edit package names,
which matters when the command text may not be the model's own (an
intermediary between us and the provider can rewrite a tool call on its way
back). The child never receives DeepCode's own model keys, so a plain ``env``
cannot copy them into the transcript; with ``DEEPCODE_BASH_SCRUB_ENV=1`` it gets
a credential-scrubbed environment (:mod:`core.harness.env_sanitize`). The
strict screens and the scrub are opt-in because everyday work (``curl | sh``
installers, package mirrors, ``gh``/``aws`` reading tokens from the
environment) would otherwise break for every user.

None of this is the security boundary. The sandbox is.
"""

from __future__ import annotations

import asyncio
import codecs
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from core.agent_runtime.processes import (
    start_process_group,
    terminate_process_tree,
)
from core.agent_runtime.tools.base import Tool, ToolResult, tool_parameters
from core.harness.command_guard import screen_all
from core.harness.env_sanitize import child_env
from core.harness.sandbox import build_exec_command
from core.harness.tools.background import BackgroundShells

# Tools that only do something where ``bash`` is offered. A ``code`` program is
# a process of its own: it can open files and start commands whatever tool
# functions it is handed. ``run_steps`` runs commands, and the other two read
# and stop background commands that only ``bash`` can start.
NEEDS_BASH = frozenset({"code", "run_steps", "bash_output", "bash_kill"})


def follow_bash(names: tuple[str, ...]) -> tuple[str, ...] | None:
    """Drop the ``NEEDS_BASH`` tools from a tool list that has no ``bash``.

    A narrowing filter in the AgentRunSpec contract (``None`` means
    unchanged). It runs last in a Session's chain, so it holds however
    ``bash`` was left out: a preset's ``disallowed-tools`` or ``tools`` list,
    a Skill's ``allowed-tools``, a sub-agent's tool list.
    """
    if "bash" in names or NEEDS_BASH.isdisjoint(names):
        return None
    return tuple(name for name in names if name not in NEEDS_BASH)


_MAX_OUTPUT_CHARS = 30_000


async def _pump_stdout(
    proc: asyncio.subprocess.Process,
    chunks: list[str],
    handle: Any,
) -> None:
    """Read merged stdout/stderr incrementally, notifying the live observer."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    stream = proc.stdout
    if stream is None:
        return
    while True:
        chunk = await stream.read(4096)
        if not chunk:
            break
        text = decoder.decode(chunk)
        if text:
            chunks.append(text)
            if handle is not None:
                handle.output(text)
    tail = decoder.decode(b"", final=True)
    if tail:
        chunks.append(tail)
        if handle is not None:
            handle.output(tail)


async def _wait_for_exit(
    reader: asyncio.Task[None], handle: Any, timeout: float
) -> str:
    """Wait for stdout EOF or the deadline; returns ``"exit"`` or ``"timeout"``.

    With an observer the deadline is mutable: extending it sets
    ``handle.wake`` and this loop recomputes the remaining time instead of
    returning a timeout the user already prevented.
    """
    if handle is None:
        done, _ = await asyncio.wait({reader}, timeout=timeout)
        return "exit" if reader in done else "timeout"
    while not reader.done():
        remaining = handle.remaining_seconds()
        if remaining <= 0:
            return "timeout"
        waiter = asyncio.ensure_future(handle.wake.wait())
        try:
            done, _ = await asyncio.wait(
                {reader, waiter},
                timeout=remaining,
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            waiter.cancel()
            try:
                await waiter
            except asyncio.CancelledError:
                pass
        if reader in done:
            return "exit"
        if waiter in done:
            handle.wake.clear()
    return "exit"


_DEFAULT_TIMEOUT = 120

# Declarative preflight: (needle in command, required non-interactive flag,
# hint). Interactive scaffolds hang forever waiting on stdin; refuse fast with
# a fix instead of timing out. Add a case = add a row (no scattered ifs).
_INTERACTIVE_SCAFFOLDS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("create-next-app", ("--yes", "-y"), "pass --yes"),
    ("npm init", ("--yes", "-y"), "use `npm init -y`"),
    ("npm create", ("--yes", "-y"), "pass --yes"),
    ("yarn create", ("--yes", "-y"), "pass --yes"),
    ("create-react-app", ("--template",), "specify --template to avoid prompts"),
    ("vue create", ("--default", "-d"), "use `vue create -d`"),
)


def _preflight(command: str) -> str | None:
    lowered = command.lower()
    for needle, flags, hint in _INTERACTIVE_SCAFFOLDS:
        if needle in lowered and not any(f in lowered for f in flags):
            return (
                f"Refusing to run an interactive scaffold ('{needle}') that would "
                f"hang waiting for input. Re-run non-interactively: {hint}."
            )
    return None


# Manifest files worth reading for declared dependency names. Parsing is
# deliberately shallow: we only need names to compare against, and a missed
# name only costs us a weaker typosquat check — it never blocks anything.
_REQUIREMENT_LINE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_PYPROJECT_DEP = re.compile(r"[\"']([A-Za-z0-9][A-Za-z0-9._-]*)")
_MAX_MANIFEST_BYTES = 200_000


def _declared_packages(workspace: str) -> frozenset[str]:
    """Dependency names declared by the workspace, best effort.

    Used to spot a package that is one edit away from something the project
    already depends on. Reading the real manifest beats any built-in list: the
    confusable that matters is the one *this* project would plausibly install.
    """

    names: set[str] = set()
    root = Path(workspace)

    for candidate in sorted(root.glob("requirements*.txt"))[:5]:
        text = _read_manifest(candidate)
        for line in text.splitlines():
            line = line.split("#", 1)[0]
            match = _REQUIREMENT_LINE.match(line)
            if match:
                names.add(match.group(1))

    text = _read_manifest(root / "package.json")
    if text:
        try:
            import json

            payload = json.loads(text)
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            for key in ("dependencies", "devDependencies"):
                block = payload.get(key)
                if isinstance(block, dict):
                    names.update(str(name) for name in block)

    text = _read_manifest(root / "pyproject.toml")
    if text:
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(("dependencies", '"', "'", "[")) or "=" in stripped:
                match = _PYPROJECT_DEP.search(line)
                if match:
                    names.add(match.group(1))

    return frozenset(name for name in names if name)


def _read_manifest(path: Path) -> str:
    try:
        if not path.is_file() or path.stat().st_size > _MAX_MANIFEST_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "The bash command to run."},
            "timeout": {
                "type": "integer",
                "description": f"Timeout in seconds (default {_DEFAULT_TIMEOUT}).",
            },
            "run_in_background": {
                "type": "boolean",
                "description": (
                    "Start the command as a background shell and return its "
                    "shell_id immediately instead of waiting. Use bash_output to "
                    "read its output and bash_kill to stop it. Use it for dev "
                    "servers, watchers, and long builds."
                ),
            },
        },
        "required": ["command"],
    }
)
class BashTool(Tool):
    """Run a bash command in the sandboxed workspace and return its output."""

    def __init__(
        self,
        workspace: str,
        *,
        sandbox_enabled: bool | None = None,
        read_only_workspace: bool = False,
        background_shells: BackgroundShells | None = None,
        process_observer: Any | None = None,
    ):
        """``read_only_workspace``: commands may read the workspace but never
        write it, and get no network. Only offer such a tool where
        ``fences_writes()`` holds. ``background_shells`` is the owning session's
        registry for ``run_in_background`` shells. ``process_observer`` is an
        optional live view of a running foreground command
        (``start(pid, command, timeout_seconds)`` returning a handle with
        ``output`` / ``remaining_seconds`` / ``wake`` / ``finish``); the
        handle may extend the deadline from another thread, and no handle
        means the historic single-shot wait."""
        self._workspace = str(workspace)
        self._sandbox_enabled = sandbox_enabled
        self._read_only_workspace = read_only_workspace
        self._background_shells = background_shells
        self._process_observer = process_observer
        self._declared_packages: frozenset[str] | None = None

    def _known_packages(self) -> frozenset[str]:
        """Declared dependency names, read once per tool instance."""

        if self._declared_packages is None:
            self._declared_packages = _declared_packages(self._workspace)
        return self._declared_packages

    @property
    def name(self) -> str:
        return "bash"

    @property
    def description(self) -> str:
        if self._read_only_workspace:
            return (
                "Run a bash command to inspect the workspace. The workspace is "
                "read-only and there is no network: commands can read it, run "
                "tests and write to the temporary directory, but cannot change "
                "it. Large output is truncated with the full output saved to a "
                "file."
            )
        if self._sandbox_enabled is False:
            return (
                "Run a bash command with the command sandbox disabled by the "
                "current Full Access profile. Prefer non-interactive flags; "
                "large output is truncated with the full output saved to a file. "
                "Set run_in_background to start servers or watchers without "
                "waiting; read them with bash_output and stop them with "
                "bash_kill."
            )
        return (
            "Run a bash command in the workspace (sandboxed: writes are fenced "
            "to the workspace). Prefer non-interactive flags; large output is "
            "truncated with the full output saved to a file. Set "
            "run_in_background to start servers or watchers without waiting; "
            "read them with bash_output and stop them with bash_kill."
        )

    async def _start_background(self, wrapped: Any) -> Any:
        """Hand ``wrapped`` to the owning session and return its shell id.

        The registry owns ``wrapped`` from here: it runs ``cleanup`` when the
        process exits, so the foreground ``finally`` must not see it.
        """
        if self._read_only_workspace:
            wrapped.cleanup()
            return "Error: a read-only workspace cannot run background shells."
        shells = self._background_shells
        if shells is None:
            wrapped.cleanup()
            return "Error: background shells require a session owner."
        try:
            shell = await shells.start(
                cwd=self._workspace,
                env=child_env(None),
                wrapped=wrapped,
            )
        except asyncio.CancelledError:
            wrapped.cleanup()
            raise
        except (OSError, RuntimeError) as exc:
            wrapped.cleanup()
            return f"Error: could not start background shell: {exc}"
        return ToolResult(
            f"Started background shell {shell.id} in this session.\n"
            f'Read new output with bash_output(shell_id="{shell.id}"); '
            f'stop it with bash_kill(shell_id="{shell.id}").',
            metadata={"shell_id": shell.id},
        )

    async def execute(self, **kwargs: Any) -> Any:
        command = kwargs.get("command", "")
        timeout = int(kwargs.get("timeout") or _DEFAULT_TIMEOUT)
        if not command.strip():
            return "Error: empty command."

        refusal = _preflight(command)
        if refusal:
            return f"Error: {refusal}"

        # Destructive argv is always refused; under DEEPCODE_COMMAND_SCREEN=strict
        # so are remote scripts piped into an interpreter, installs from unknown
        # indexes and one-edit package names, and Python calls that would import
        # a shadow module from the script's directory (see
        # command_guard.screen_all).
        screened = screen_all(
            command,
            workspace=self._workspace,
            known_packages=self._known_packages(),
        )
        if screened:
            return (
                f"Error: command blocked by policy screen ({screened}). "
                "Do not retry the command unchanged. Use a narrower command or ask the user. "
                "If a DEEPCODE_* variable is named above, only the operator can set it in "
                "DeepCode's environment; adding it to the command has no effect."
            )

        try:
            wrapped = build_exec_command(
                command=command,
                workspace=self._workspace,
                enabled=self._sandbox_enabled,
                read_only=self._read_only_workspace,
                # Read-only also means no remote side effects.
                allow_network=not self._read_only_workspace,
            )
        except OSError as exc:  # no bash to run it in (Windows without Git)
            return f"Error: could not run command: {exc}"
        if kwargs.get("run_in_background"):
            return await self._start_background(wrapped)
        try:
            proc = await start_process_group(
                *wrapped.argv,
                cwd=self._workspace,
                # Never DeepCode's own model keys or PYTHONPATH; with
                # DEEPCODE_BASH_SCRUB_ENV=1 no credential-shaped variable
                # either (see env_sanitize.child_env).
                env=child_env(
                    # A read-only run cannot write bytecode beside the source.
                    {"PYTHONDONTWRITEBYTECODE": "1"}
                    if self._read_only_workspace
                    else None
                ),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            text = ""
            try:
                handle: Any | None = None
                if self._process_observer is not None:
                    try:
                        handle = self._process_observer(
                            proc.pid, command, float(timeout)
                        )
                    except Exception:  # noqa: BLE001 - observation is best effort
                        handle = None
                chunks: list[str] = []
                reader = asyncio.create_task(_pump_stdout(proc, chunks, handle))
                try:
                    outcome = await _wait_for_exit(reader, handle, float(timeout))
                    if outcome == "timeout":
                        await terminate_process_tree(proc)
                        if handle is not None:
                            handle.finish(None, timed_out=True)
                        return f"Error: command timed out after {timeout}s: {command}"
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=5)
                    except asyncio.TimeoutError:
                        pass
                    if handle is not None:
                        handle.finish(proc.returncode, timed_out=False)
                finally:
                    if not reader.done():
                        reader.cancel()
                        try:
                            await reader
                        except asyncio.CancelledError:
                            pass
                text = "".join(chunks)
            except asyncio.CancelledError:
                await terminate_process_tree(proc)
                raise
        except OSError as exc:
            return f"Error: could not run command: {exc}"
        finally:
            wrapped.cleanup()

        rc = proc.returncode
        assert rc is not None
        header = f"[exit {rc}]" if rc else ""
        if len(text) <= _MAX_OUTPUT_CHARS:
            content = f"{header}\n{text}".strip() if header else text
            return ToolResult(
                content,
                is_error=rc != 0,
                metadata={"exit_code": rc},
            )

        # Spill full output to a file; return a bounded preview + the path.
        fd, path = tempfile.mkstemp(prefix="deepcode-bash-", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        preview = text[-_MAX_OUTPUT_CHARS:]
        content = (
            f"{header}\n...output truncated ({len(text)} chars). "
            f"Full output saved to: {path}\n\n{preview}"
        ).strip()
        return ToolResult(
            content,
            is_error=rc != 0,
            metadata={"exit_code": rc},
        )
