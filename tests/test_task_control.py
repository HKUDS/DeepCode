"""Task-output/stop tools over the background-shell registry."""

from __future__ import annotations

import asyncio
import json

import pytest

from core.harness.tools.task_control import TaskOutputTool, TaskStopTool


class _Shell:
    def __init__(self, shell_id: str = "bash-1", *, output: str = "hello"):
        self.id = shell_id
        self.output = output
        self.exit_code: int | None = None

    @property
    def running(self) -> bool:
        return self.exit_code is None


class _Shells:
    def __init__(self, shell: _Shell | None):
        self.shell = shell
        self.killed: list[str] = []

    def get(self, shell_id: str):
        if self.shell is not None and self.shell.id == shell_id:
            return self.shell
        return None

    async def kill(self, shell: _Shell) -> None:
        self.killed.append(shell.id)
        shell.exit_code = 0


@pytest.mark.asyncio
async def test_output_returns_the_current_state_without_blocking():
    shell = _Shell(output="partial")
    tool = TaskOutputTool(_Shells(shell))

    result = await tool.execute(task_id="bash-1", block=False)
    payload = json.loads(str(result))

    assert payload["status"] == "running"
    assert payload["retrieval_status"] == "success"
    assert payload["output"] == "partial"


@pytest.mark.asyncio
async def test_output_waits_for_completion():
    shell = _Shell()
    tool = TaskOutputTool(_Shells(shell))

    async def finish():
        await asyncio.sleep(0.05)
        shell.exit_code = 0
        shell.output = "done"

    asyncio.create_task(finish())
    result = await tool.execute(task_id="bash-1", block=True, timeout=1000)
    payload = json.loads(str(result))

    assert payload["status"] == "exited (code 0)"
    assert payload["exit_code"] == 0
    assert payload["output"] == "done"


@pytest.mark.asyncio
async def test_output_reports_a_timeout():
    shell = _Shell()
    tool = TaskOutputTool(_Shells(shell))

    result = await tool.execute(task_id="bash-1", block=True, timeout=20)
    payload = json.loads(str(result))

    assert payload["status"] == "running"
    assert payload["retrieval_status"] == "timeout"


@pytest.mark.asyncio
async def test_output_rejects_an_unknown_task():
    tool = TaskOutputTool(_Shells(None))

    result = await tool.execute(task_id="missing")

    assert result.is_error is True
    assert "No task found" in result


@pytest.mark.asyncio
async def test_stop_accepts_task_id_and_the_deprecated_shell_id():
    shell = _Shell()
    shells = _Shells(shell)
    tool = TaskStopTool(shells)

    stopped = await tool.execute(task_id="bash-1")
    assert "Stopped task bash-1" in stopped
    assert shells.killed == ["bash-1"]

    shell.exit_code = None
    stopped = await tool.execute(shell_id="bash-1")
    assert "Stopped task bash-1" in stopped
    assert result_is_ok(stopped)


def result_is_ok(result) -> bool:
    return not getattr(result, "is_error", False)


@pytest.mark.asyncio
async def test_stop_rejects_an_unknown_or_missing_task():
    tool = TaskStopTool(_Shells(None))

    missing_id = await tool.execute()
    assert missing_id.is_error is True
    assert "required" in missing_id

    unknown = await tool.execute(task_id="missing")
    assert unknown.is_error is True
    assert "No task found" in unknown
