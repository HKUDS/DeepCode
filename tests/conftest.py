"""Test-wide isolation for DeepCode's process-global SessionStore, and a
watch on a test run that never ends."""

from __future__ import annotations

import atexit
import faulthandler
import os
import re
import signal
import stat
import sys
import threading
from pathlib import Path

import pytest

RUN_LIMIT_ENV = "DEEPCODE_TEST_RUN_LIMIT"


def pytest_configure(config):
    """Stop a test run that hangs, and say where it hung.

    CI cuts a job off after 30 minutes and keeps no log of it, so a test that
    never returns leaves nothing to go by. A full run takes under ten minutes.
    Past the limit (15 minutes under CI, none elsewhere;
    ``DEEPCODE_TEST_RUN_LIMIT`` sets it in seconds, 0 for none) the stack of
    every thread is written to the terminal and the run ends as failed.

    When pytest is the program, the watch stays on until the process is gone,
    so a thread that keeps the interpreter from exiting after the last test is
    caught as well.
    """
    if os.environ.get("CI") and not hasattr(config, "workerinput"):
        atexit.register(_stop_what_still_holds_our_output)
    try:
        limit = float(
            os.environ.get(RUN_LIMIT_ENV) or (900 if os.environ.get("CI") else 0)
        )
    except ValueError:
        limit = 0.0
    if limit <= 0 or hasattr(config, "workerinput"):
        return

    def cut_off() -> None:
        try:  # give the terminal back: output is captured while tests run
            capture = config.pluginmanager.getplugin("capturemanager")
            if capture is not None:
                capture.suspend_global_capture(in_=True)
        except Exception:  # noqa: BLE001 - the run is being ended either way
            pass
        note = (
            f"\n\nThe test run is still going after {limit:g} s and is being "
            f"stopped ({RUN_LIMIT_ENV}). The stack of every thread follows.\n\n"
        )
        os.write(2, note.encode())
        faulthandler.dump_traceback(file=2, all_threads=True)
        _stop_what_still_holds_our_output()
        os._exit(3)

    watch = threading.Timer(limit, cut_off)
    watch.daemon = True
    watch.start()
    if not _pytest_is_the_program():
        config.add_cleanup(watch.cancel)  # the process has other work to do


def _stop_what_still_holds_our_output() -> None:
    """Name and stop processes this run started that still hold its output.

    A CI step is over when nothing holds its output pipe any more, not when
    its command exits: one child left running keeps the job going until it is
    cut off, with no log. Under CI such a process is named in the output, so
    the test that left it can be found, and stopped. Only where the output is
    a pipe and processes can be looked up (Linux).
    """
    for pid, command in _holding_our_output():
        note = f"\nStill holding this test run's output, and stopped: {pid} {command}\n"
        os.write(2, note.encode("utf-8", "replace"))
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _holding_our_output() -> list[tuple[int, str]]:
    """``(pid, command)`` of processes started after this one, other than
    those it descends from, that hold the writing end of the pipe this
    process writes its output to."""
    proc = Path("/proc")
    pipes = set()
    for descriptor in (1, 2):
        try:
            found = os.fstat(descriptor)
        except OSError:
            continue
        if stat.S_ISFIFO(found.st_mode):
            pipes.add((found.st_dev, found.st_ino))
    if not pipes or not (proc / "self" / "stat").is_file():
        return []

    def status(pid: int | str) -> list[str]:
        # /proc/PID/stat from its third field on: the command, which may
        # hold spaces, ends at the last ")".
        return (proc / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()

    def started(pid: int | str) -> int:
        return int(status(pid)[19])  # field 22: start time

    holders: list[tuple[int, str]] = []
    try:
        since = started("self")
        above: set[int] = set()  # this process and the ones that wait for it
        pid = os.getpid()
        while pid >= 1 and pid not in above:
            above.add(pid)
            pid = int(status(pid)[1])  # field 4: the parent, 0 above the first
        candidates = [int(name) for name in os.listdir(proc) if name.isdigit()]
    except (OSError, ValueError, IndexError):
        return []
    for pid in candidates:
        try:
            if pid in above or started(pid) < since:
                continue  # what this run did not start
            for descriptor in os.listdir(proc / str(pid) / "fd"):
                at = os.stat(proc / str(pid) / "fd" / descriptor)
                if (at.st_dev, at.st_ino) not in pipes:
                    continue
                info = (proc / str(pid) / "fdinfo" / descriptor).read_text()
                flags = re.search(r"^flags:\s*([0-7]+)", info, re.MULTILINE)
                if flags and int(flags.group(1), 8) & os.O_ACCMODE != os.O_RDONLY:
                    command = (proc / str(pid) / "cmdline").read_bytes()
                    holders.append(
                        (
                            pid,
                            command.replace(b"\0", b" ").decode("utf-8", "replace")[
                                :400
                            ],
                        )
                    )
                    break
        except (OSError, ValueError, IndexError):
            continue  # gone, or not ours to look at
    return holders


def _pytest_is_the_program() -> bool:
    spec = getattr(sys.modules.get("__main__"), "__spec__", None)
    if getattr(spec, "name", "") == "pytest.__main__":
        return True  # python -m pytest
    program = os.path.basename(sys.argv[0]) if sys.argv else ""
    return program in ("pytest", "py.test", "pytest.exe")


@pytest.fixture(autouse=True)
def _isolate_session_store(tmp_path, monkeypatch):
    home = tmp_path / "deepcode-home"
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.setenv("DEEPCODE_SESSIONS_DIR", str(home / "sessions"))
    from core.providers.registry import PROVIDERS

    credential_environment_names = {
        "ANTHROPIC_API_KEY",
        "AZURE_OPENAI_API_KEY",
        "DEEPSEEK_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GROQ_API_KEY",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        *(provider.env_key for provider in PROVIDERS if provider.env_key),
    }
    for name in credential_environment_names:
        monkeypatch.delenv(name, raising=False)
    # A developer's own command policy would decide commands in tests.
    monkeypatch.delenv("DEEPCODE_EXEC_POLICY", raising=False)
    import core.compat.runtime as runtime_module
    import core.sessions.store as store_module

    monkeypatch.setattr(store_module, "_DEFAULT_STORE", None)
    monkeypatch.setattr(runtime_module, "_runtime", None)
    yield


@pytest.fixture
def plain_shell(monkeypatch):
    """Open terminals in /bin/sh rather than the developer's login shell.

    An interactive login shell runs its rc files first (a conda hook alone
    takes seconds, far longer on a loaded machine), which used up the few
    seconds PTY tests allow for output from the command they type into it.
    """
    monkeypatch.setenv("SHELL", "/bin/sh")


@pytest.fixture
def shared_cli_service(monkeypatch):
    """Real HTTP/WS host in a test thread, so patched model providers stay local."""
    import asyncio
    import threading
    from core.application.agent_adapter import ConfiguredAgentSessionFactory
    from core.harness.permissions import PermissionMode
    from tests.app_server.support import control_server
    from tests.app_server.test_native_client import publish

    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    contexts = []
    lock = threading.Lock()

    async def open_host(files):
        context = control_server(
            files.database.parent,
            database_name=files.database.name,
            session_factory=ConfiguredAgentSessionFactory(
                default_permission_mode=PermissionMode.DEFAULT, streaming=False
            ),
        )
        control, _ = await context.__aenter__()
        published, lease = publish(control)
        contexts.append((context, published, lease))
        return await control.status()

    def start(files, **_kwargs):
        with lock:
            if not files.running():
                return asyncio.run_coroutine_threadsafe(open_host(files), loop).result(
                    20
                )

    monkeypatch.setattr("cli.service_cli.start_service", start)
    yield

    async def cleanup():
        for context, files, lease in reversed(contexts):
            try:
                await context.__aexit__(None, None, None)
            finally:
                files.clear()
                lease.close()

    try:
        asyncio.run_coroutine_threadsafe(cleanup(), loop).result(30)
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
        loop.close()
