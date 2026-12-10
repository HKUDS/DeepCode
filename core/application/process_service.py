"""Live view of the bash subprocesses a Turn is running.

The shell tool registers each command here; this service streams merged
stdout/stderr to clients and exposes a mutable deadline so an interactive
frontend can extend a running command's timeout. Nothing is persisted:
processes die with the Turn, and a reconnecting client only needs the current
list.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from loguru import logger

from core.domain.common import utc_now

PROCESS_STARTED = "process.started"
PROCESS_OUTPUT = "process.output"
PROCESS_UPDATED = "process.updated"
PROCESS_EXITED = "process.exited"

_OUTPUT_FLUSH_SECONDS = 0.1
_OUTPUT_FLUSH_CHARS = 8_192


@dataclass
class LiveToolProcess:
    """One running bash command, addressable by pid from clients."""

    pid: int
    command: str
    thread_id: str
    turn_id: str | None
    timeout_ms: int
    service: "ProcessService"
    loop: asyncio.AbstractEventLoop
    started_at: datetime = field(default_factory=utc_now)
    deadline_at: datetime = field(default_factory=utc_now)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    timed_out: bool = False
    finished: bool = False
    _pending: str = ""
    _last_emit: float = 0.0

    def __post_init__(self) -> None:
        self._deadline = time.monotonic() + self.timeout_ms / 1000
        self.deadline_at = utc_now() + timedelta(milliseconds=self.timeout_ms)
        self._last_emit = time.monotonic()

    # -- tool side ----------------------------------------------------------

    def remaining_seconds(self) -> float:
        return max(0.0, self._deadline - time.monotonic())

    def output(self, text: str) -> None:
        if not text:
            return
        self._pending += text
        now = time.monotonic()
        if (
            len(self._pending) >= _OUTPUT_FLUSH_CHARS
            or now - self._last_emit >= _OUTPUT_FLUSH_SECONDS
        ):
            self._flush_output()

    def finish(self, exit_code: int | None, *, timed_out: bool) -> None:
        if self.finished:
            return
        self.finished = True
        self.timed_out = timed_out
        self._flush_output()
        self.service._remove(self)
        self.service._notify(
            PROCESS_EXITED,
            {
                "threadId": self.thread_id,
                "turnId": self.turn_id,
                "process": {**self.info(), "exitCode": exit_code},
            },
        )

    def _flush_output(self) -> None:
        if not self._pending:
            return
        chunk = self._pending
        self._pending = ""
        self._last_emit = time.monotonic()
        self.service._notify(
            PROCESS_OUTPUT,
            {
                "threadId": self.thread_id,
                "turnId": self.turn_id,
                "pid": str(self.pid),
                "chunk": chunk,
            },
        )

    # -- client side --------------------------------------------------------

    def extend(self, delta_ms: int) -> dict[str, Any]:
        """Move the deadline (called from the RPC thread, not the tool loop)."""
        self.timeout_ms = max(1_000, self.timeout_ms + int(delta_ms))
        delta_seconds = int(delta_ms) / 1000
        self.deadline_at = self.deadline_at + timedelta(seconds=delta_seconds)

        def _apply() -> None:
            self._deadline = (
                time.monotonic() + max(0.0, self.remaining_seconds()) + delta_seconds
            )
            self.wake.set()
            self.service._notify(
                PROCESS_UPDATED,
                {
                    "threadId": self.thread_id,
                    "turnId": self.turn_id,
                    "process": self.info(),
                },
            )

        self.loop.call_soon_threadsafe(_apply)
        return self.info()

    def info(self) -> dict[str, Any]:
        return {
            "pid": str(self.pid),
            "command": self.command,
            "startTime": self.started_at.isoformat(),
            "timeoutMs": self.timeout_ms,
            "deadlineAt": self.deadline_at.isoformat(),
            "timedOut": self.timed_out,
            "threadId": self.thread_id,
        }


class ProcessService:
    """Registry + notification fan-out for live bash processes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._processes: dict[int, LiveToolProcess] = {}
        self._listeners: list[Callable[[str, dict[str, Any]], None]] = []

    # -- listeners ----------------------------------------------------------

    def subscribe(
        self, listener: Callable[[str, dict[str, Any]], None]
    ) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(listener)

        def unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return unsubscribe

    def _notify(self, method: str, payload: dict[str, Any]) -> None:
        with self._lock:
            listeners = tuple(self._listeners)
        for listener in listeners:
            try:
                listener(method, payload)
            except Exception:  # noqa: BLE001 - notification boundary
                pass

    # -- registry -----------------------------------------------------------

    def _remove(self, process: LiveToolProcess) -> None:
        with self._lock:
            if self._processes.get(process.pid) is process:
                self._processes.pop(process.pid, None)

    def observe(self, thread_id: str, turn_id: str | None):
        """Return the callback the bash tool registers a process with."""

        def start(pid: int, command: str, timeout_seconds: float) -> LiveToolProcess:
            process = LiveToolProcess(
                pid=int(pid),
                command=command,
                thread_id=thread_id,
                turn_id=turn_id,
                timeout_ms=max(1_000, int(timeout_seconds * 1000)),
                service=self,
                loop=asyncio.get_running_loop(),
            )
            with self._lock:
                self._processes[process.pid] = process
            logger.debug(
                "live process pid={} thread={} timeout={}s command={!r}",
                process.pid,
                thread_id,
                timeout_seconds,
                command[:120],
            )
            self._notify(
                PROCESS_STARTED,
                {
                    "threadId": thread_id,
                    "turnId": turn_id,
                    "process": process.info(),
                },
            )
            return process

        return start

    def list(self, thread_id: str) -> list[dict[str, Any]]:
        with self._lock:
            processes = tuple(self._processes.values())
        return [
            process.info() for process in processes if process.thread_id == thread_id
        ]

    def adjust(self, thread_id: str, pid: str, delta_ms: int) -> dict[str, Any] | None:
        with self._lock:
            process = self._processes.get(int(pid))
        if process is None or process.thread_id != thread_id:
            return None
        return process.extend(delta_ms)


__all__ = ["ProcessService", "LiveToolProcess"]
