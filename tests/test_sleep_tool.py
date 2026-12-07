"""The sleep tool waits in-process instead of holding a shell."""

from __future__ import annotations

import asyncio

import pytest

from core.harness.tools.sleep import SleepTool


def test_sleep_is_a_read_only_named_tool() -> None:
    tool = SleepTool()

    assert tool.name == "sleep"
    assert tool.read_only is True
    assert tool.description
    assert set(tool.parameters["properties"]) == {"duration_s", "reason"}
    assert tool.parameters["required"] == []


@pytest.mark.asyncio
async def test_sleep_defaults_to_five_seconds(monkeypatch) -> None:
    recorded: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    assert await SleepTool().execute() == "Slept 5s."
    assert recorded == [5.0]


@pytest.mark.asyncio
async def test_sleep_clamps_and_appends_reason(monkeypatch) -> None:
    recorded: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    slept = await SleepTool().execute(duration_s=9999, reason="waiting")
    assert slept == "Slept 300s (waiting)."
    assert recorded == [300.0]

    assert await SleepTool().execute(duration_s=-2) == "Slept 0s."
    assert recorded == [300.0]


@pytest.mark.asyncio
async def test_sleep_falls_back_on_invalid_duration(monkeypatch) -> None:
    recorded: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    assert await SleepTool().execute(duration_s="not a number") == "Slept 5s."
    assert recorded == [5.0]


@pytest.mark.asyncio
async def test_sleep_can_be_cancelled() -> None:
    task = asyncio.create_task(SleepTool().execute(duration_s=10))
    await asyncio.sleep(0.01)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
