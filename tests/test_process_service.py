"""Live bash process view: registry, notifications, deadline extension."""

from __future__ import annotations

import asyncio
import shutil

import pytest

from core.application.process_service import (
    PROCESS_EXITED,
    PROCESS_OUTPUT,
    PROCESS_STARTED,
    PROCESS_UPDATED,
    ProcessService,
)
from core.harness.tools.shell import BashTool


def _bash_available() -> bool:
    return shutil.which("bash") is not None


requires_bash = pytest.mark.skipif(not _bash_available(), reason="bash not installed")


def test_observe_registers_and_notifies_started():
    async def scenario():
        service = ProcessService()
        events: list[tuple[str, dict]] = []
        service.subscribe(lambda method, payload: events.append((method, payload)))
        handle = service.observe("thr_1", "turn_1")(4242, "echo hi", 5)

        assert service.list("thr_1")[0]["pid"] == "4242"
        assert service.list("other") == []
        assert events[0][0] == PROCESS_STARTED
        assert events[0][1]["process"]["command"] == "echo hi"
        handle.finish(0, timed_out=False)
        assert service.list("thr_1") == []
        assert events[-1][0] == PROCESS_EXITED
        assert events[-1][1]["process"]["exitCode"] == 0

    asyncio.run(scenario())


def test_adjust_extends_the_deadline_and_notifies():
    async def scenario():
        service = ProcessService()
        events: list[tuple[str, dict]] = []
        service.subscribe(lambda method, payload: events.append((method, payload)))
        handle = service.observe("thr_1", None)(4242, "sleep 1", 1)
        before = handle.timeout_ms

        info = service.adjust("thr_1", "4242", 2000)
        await asyncio.sleep(0.05)

        assert info is not None
        assert info["timeoutMs"] == before + 2000
        assert any(method == PROCESS_UPDATED for method, _ in events)
        assert service.adjust("other", "4242", 1000) is None
        assert service.adjust("thr_1", "9999", 1000) is None
        handle.finish(None, timed_out=False)

    asyncio.run(scenario())


def test_output_is_flushed_and_attributed():
    async def scenario():
        service = ProcessService()
        chunks: list[str] = []
        service.subscribe(
            lambda method, payload: (
                chunks.append(payload.get("chunk", ""))
                if method == PROCESS_OUTPUT
                else None
            )
        )
        handle = service.observe("thr_1", None)(4242, "chatty", 5)
        handle.output("hello")
        handle.finish(0, timed_out=False)

        assert "".join(chunks) == "hello"
        assert all(item for item in chunks)

    asyncio.run(scenario())


@requires_bash
@pytest.mark.asyncio
async def test_bash_streams_output_through_the_observer():
    handles: list = []

    def observer(pid: int, command: str, timeout: float):
        handle = ProcessService().observe("thr_1", "turn_1")(pid, command, timeout)
        handles.append(handle)
        return handle

    tool = BashTool(".", process_observer=observer)
    result = await tool.execute(command="echo streamed-line")

    assert len(handles) == 1
    assert "streamed-line" in str(result)
    assert handles[0].finished is True
    assert handles[0].timed_out is False


@requires_bash
@pytest.mark.asyncio
async def test_bash_timeout_finishes_the_handle_as_timed_out():
    handles: list = []

    def observer(pid: int, command: str, timeout: float):
        handle = ProcessService().observe("thr_1", "turn_1")(pid, command, timeout)
        handles.append(handle)
        return handle

    tool = BashTool(".", process_observer=observer)
    result = await tool.execute(command="sleep 5", timeout=0.2)

    assert "timed out" in str(result)
    assert handles[0].finished is True
    assert handles[0].timed_out is True


@requires_bash
@pytest.mark.asyncio
async def test_extending_the_deadline_prevents_a_timeout():
    service = ProcessService()
    handles: list = []

    def observer(pid: int, command: str, timeout: float):
        handle = service.observe("thr_1", "turn_1")(pid, command, timeout)
        handles.append(handle)
        asyncio.get_running_loop().call_later(0.15, handle.extend, 5000)
        return handle

    tool = BashTool(".", process_observer=observer)
    result = await tool.execute(command="sleep 0.6", timeout=0.3)

    assert "timed out" not in str(result)
    assert handles[0].timed_out is False


@requires_bash
@pytest.mark.asyncio
async def test_a_missing_observer_keeps_the_historic_wait():
    tool = BashTool(".")
    result = await tool.execute(command="echo plain")

    assert "plain" in str(result)


def test_process_service_is_importable_without_an_event_loop():
    # Construction happens at application start, before any Turn loop exists.
    service = ProcessService()
    assert service.list("none") == []
