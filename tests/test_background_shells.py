"""Background shells: start, read, and stop long-running commands.

`bash run_in_background` hands the wrapped command to a per-session
registry, so a dev server keeps running while the agent works. These tests use
real shells: one checks that output is captured and the exit status surfaces,
one checks the filter and the kill path, one pins the read-only refusal, and one
covers unknown shell ids.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.harness.sandbox import fences_writes
from core.harness.tools.background import (
    BashKillTool,
    BashOutputTool,
    BackgroundShells,
)
from core.harness.tools.shell import BashTool


async def _read_until_exit(shells, shell_id: str, timeout: float = 20) -> str:
    chunks: list[str] = []
    for _ in range(int(timeout * 10)):
        text, _ = await shells.read_output(shells.get(shell_id))
        if text:
            chunks.append(text)
        shell = shells.get(shell_id)
        if shell is not None and not shell.running:
            text, _ = await shells.read_output(shell)
            if text:
                chunks.append(text)
            return "".join(chunks)
        await asyncio.sleep(0.1)
    raise AssertionError("background shell did not exit in time")


@pytest.mark.asyncio
async def test_background_bash_reports_output_and_exit(tmp_path):
    shells = BackgroundShells()
    tool = BashTool(str(tmp_path), background_shells=shells)
    started = await tool.execute(
        command="printf 'alpha\\n'; sleep 0.3; printf 'omega\\n'",
        run_in_background=True,
    )
    shell_id = started.metadata["shell_id"]
    assert f"Started background shell {shell_id}" in started

    output_tool = BashOutputTool(shells)
    first = await output_tool.execute(shell_id=shell_id, wait_seconds=10)
    assert "alpha" in first
    assert shell_id in first

    text = await _read_until_exit(shells, shell_id)
    assert "omega" in text
    final = await output_tool.execute(shell_id=shell_id)
    assert "exited (code 0)" in final


@pytest.mark.asyncio
async def test_background_bash_filter_and_kill(tmp_path):
    shells = BackgroundShells()
    tool = BashTool(str(tmp_path), background_shells=shells)
    started = await tool.execute(
        command="printf 'keep\\nskip\\nkeep2\\n'", run_in_background=True
    )
    shell_id = started.metadata["shell_id"]
    out = await BashOutputTool(shells).execute(
        shell_id=shell_id, filter="keep", wait_seconds=10
    )
    assert "keep" in out and "skip" not in out

    sleeper = await tool.execute(command="sleep 30", run_in_background=True)
    sleeper_id = sleeper.metadata["shell_id"]
    await asyncio.sleep(0.3)
    killed = await BashKillTool(shells).execute(shell_id=sleeper_id)
    assert "stopped" in killed
    assert not shells.get(sleeper_id).running


@pytest.mark.asyncio
async def test_background_bash_refused_for_read_only_workspace(tmp_path):
    if not fences_writes():
        pytest.skip("the sandbox cannot fence writes on this host")
    tool = BashTool(str(tmp_path), read_only_workspace=True)
    out = await tool.execute(command="sleep 30", run_in_background=True)
    assert "read-only workspace" in out


@pytest.mark.asyncio
async def test_background_unknown_shell_id(tmp_path):
    shells = BackgroundShells()
    out = await BashOutputTool(shells).execute(shell_id="bash-999")
    assert "no background shell" in out
    out = await BashKillTool(shells).execute(shell_id="bash-999")
    assert "no background shell" in out


@pytest.mark.asyncio
async def test_two_live_sessions_own_their_background_processes(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from core import agent_setup
    from core.events import UserInput
    from core.providers.base import LLMResponse

    provider = SimpleNamespace(
        chat_with_retry=AsyncMock(
            return_value=LLMResponse(content="done", finish_reason="stop")
        )
    )
    monkeypatch.setattr(
        agent_setup,
        "get_workflow_provider",
        lambda **_: (provider, SimpleNamespace(model="test")),
    )

    def session():
        return agent_setup.build_agent_session(
            workspace=str(tmp_path), runtime=SimpleNamespace(config=object())
        )[0]

    first, second = session(), session()
    try:
        args = {"command": "echo ready; sleep 30", "run_in_background": True}
        first_id = (await first._tools.execute("bash", args)).metadata["shell_id"]
        second_id = (await second._tools.execute("bash", args)).metadata["shell_id"]
        for prompt in ("work on the first part", "continue in the next turn"):
            events = [
                event async for event in second.run_stream(UserInput(text=prompt))
            ]
            assert any(event.msg.type == "task_complete" for event in events)
        assert provider.chat_with_retry.await_count == 2
        assert first_id != second_id
        assert "no background shell" in await second._tools.execute(
            "bash_output", {"shell_id": first_id}
        )
        assert "no background shell" in await first._tools.execute(
            "bash_kill", {"shell_id": second_id}
        )
        first_shell = first._tools.get("bash")._background_shells.get(first_id)
        await first.aclose()
        assert first_shell.process.returncode is not None
        result = await second._tools.execute(
            "bash_output", {"shell_id": second_id, "wait_seconds": 5}
        )
        assert "ready" in result and result.metadata["exit_code"] is None
        second_shell = second._tools.get("bash")._background_shells.get(second_id)
    finally:
        await first.aclose()
        await second.aclose()
    assert second_shell.process.returncode is not None
