"""apply_patch runs its disk work off the event loop and declares a deadline."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from core.harness.tools import patch as patch_module
from core.harness.tools.patch import ApplyPatchTool


async def _no_diagnostics(_path: str) -> list:
    return []


def test_apply_patch_declares_a_deadline(tmp_path: Path) -> None:
    tool = ApplyPatchTool(str(tmp_path), diagnostics=_no_diagnostics)
    timeout = tool.timeout_s
    assert timeout is not None and timeout > 0


def test_patch_does_not_hold_up_the_event_loop(tmp_path, monkeypatch) -> None:
    real_apply = patch_module._apply_hunks

    def slow_apply(content, hunks):
        time.sleep(0.4)
        return real_apply(content, hunks)

    monkeypatch.setattr(patch_module, "_apply_hunks", slow_apply)
    target = tmp_path / "a.txt"
    target.write_text("old\n", encoding="utf-8")
    tool = ApplyPatchTool(str(tmp_path), diagnostics=_no_diagnostics)
    patch_text = (
        "*** Begin Patch\n*** Update File: a.txt\n@@\n-old\n+new\n*** End Patch\n"
    )
    ticks = 0

    async def tick() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.05)
            ticks += 1

    async def run() -> str:
        ticker = asyncio.create_task(tick())
        try:
            return await tool.execute(patch=patch_text)
        finally:
            ticker.cancel()

    result = asyncio.run(run())

    assert "Applied patch" in result
    assert target.read_text(encoding="utf-8") == "new\n"
    assert ticks >= 4
