"""Regression tests for the native-tool hardening pass.

* Heavy native tools declare ``timeout_s`` so the runner's per-call deadline
  is armed (``tests/test_tool_call_timeout.py`` covers enforcement itself).
* ``read`` on a directory caps its listing instead of dumping every entry.
* ``write``, ``edit`` and ``notebook_edit`` run their disk work in a worker
  thread, not on the event loop the service shares with every session.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from core.harness.tools import files
from core.harness.tools import notebook as notebook_module
from core.harness.tools.files import EditTool, ReadTool, WriteTool
from core.harness.tools.notebook import NotebookEditTool
from core.harness.tools.web import WebFetchTool
from core.harness.tools.web_search import WebSearchTool


def test_heavy_native_tools_declare_a_deadline(tmp_path: Path) -> None:
    tools = [
        ReadTool(str(tmp_path)),
        WriteTool(str(tmp_path)),
        EditTool(str(tmp_path)),
        NotebookEditTool(str(tmp_path)),
        WebFetchTool(),
        WebSearchTool(),
    ]
    for tool in tools:
        timeout = tool.timeout_s
        assert timeout is not None and timeout > 0, tool.name


@pytest.mark.asyncio
async def test_read_directory_listing_is_capped(tmp_path: Path) -> None:
    total = files._MAX_DIR_ENTRIES + 25
    for i in range(total):
        (tmp_path / f"f{i:04d}.txt").write_text("x", encoding="utf-8")
    out = await ReadTool(str(tmp_path)).execute(file_path=".")
    assert "f0000.txt" in out
    assert "25 more entries not shown" in out
    assert f"f{total - 1:04d}.txt" not in out


@pytest.mark.asyncio
async def test_read_small_directory_listing_has_no_truncation_note(
    tmp_path: Path,
) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    out = await ReadTool(str(tmp_path)).execute(file_path=".")
    assert out == "Directory .:\na.txt\nsub/"


@pytest.mark.asyncio
async def test_write_and_edit_do_not_hold_up_the_event_loop(tmp_path, monkeypatch):
    real_open = files._open_fenced

    def slow_open(*args, **kwargs):
        time.sleep(0.4)
        return real_open(*args, **kwargs)

    monkeypatch.setattr(files, "_open_fenced", slow_open)
    (tmp_path / "a.txt").write_text("old\n", encoding="utf-8")
    ticks = 0

    async def tick() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.05)
            ticks += 1

    ticker = asyncio.create_task(tick())
    try:
        await WriteTool(str(tmp_path)).execute(file_path="b.txt", content="old\n")
        await EditTool(str(tmp_path)).execute(
            file_path="a.txt", old_string="old", new_string="new"
        )
    finally:
        ticker.cancel()

    assert ticks >= 6
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "new\n"
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "old\n"


@pytest.mark.asyncio
async def test_notebook_edit_does_not_hold_up_the_event_loop(tmp_path, monkeypatch):
    real_write = notebook_module._write_notebook

    def slow_write(*args, **kwargs):
        time.sleep(0.4)
        return real_write(*args, **kwargs)

    monkeypatch.setattr(notebook_module, "_write_notebook", slow_write)
    book = tmp_path / "book.ipynb"
    book.write_text('{"cells": [], "nbformat": 4, "nbformat_minor": 5}', "utf-8")
    ticks = 0

    async def tick() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.05)
            ticks += 1

    ticker = asyncio.create_task(tick())
    try:
        out = await NotebookEditTool(str(tmp_path)).execute(
            notebook_path="book.ipynb", edit_mode="insert", new_source="x = 1"
        )
    finally:
        ticker.cancel()

    assert ticks >= 4
    assert "Inserted code cell" in out
