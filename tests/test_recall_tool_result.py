"""The recall tool pages through spilled tool output and stays inside its root."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.agent_runtime.pruner import PRUNE_MARKER
from core.harness.tools import default_coding_tools
from core.harness.tools.recall import RecallToolResultTool


def _spill(tmp_path: Path, relative: str, text: str) -> Path:
    path = tmp_path / ".deepcode" / "tool-results" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_pruner_marker_points_at_the_recall_tool() -> None:
    assert "recall_tool_result" in PRUNE_MARKER


def test_recall_tool_is_registered_for_normal_and_read_only_sessions(
    tmp_path: Path,
) -> None:
    assert "recall_tool_result" in default_coding_tools(tmp_path).tool_names
    read_only = default_coding_tools(tmp_path, read_only_workspace=True)
    assert "recall_tool_result" in read_only.tool_names


@pytest.mark.asyncio
async def test_pages_by_line_and_reports_the_next_offset(tmp_path: Path) -> None:
    _spill(tmp_path, "sess/a.txt", "".join(f"line {i}\n" for i in range(1, 21)))
    tool = RecallToolResultTool(str(tmp_path))

    result = await tool.execute(
        path=".deepcode/tool-results/sess/a.txt", offset=3, limit=4
    )

    assert "Lines 3-6 of 20" in result
    assert "line 3" in result and "line 6" in result
    assert "line 7" not in result
    assert "offset=7" in result


@pytest.mark.asyncio
async def test_accepts_the_absolute_path_printed_in_the_reference(
    tmp_path: Path,
) -> None:
    path = _spill(tmp_path, "default/b.txt", "alpha\nbeta\n")
    tool = RecallToolResultTool(str(tmp_path))

    result = await tool.execute(path=str(path))

    assert "alpha" in result and "beta" in result
    assert "Lines 1-2 of 2" in result


@pytest.mark.asyncio
async def test_refuses_files_outside_the_spill_root(tmp_path: Path) -> None:
    secret = tmp_path / "notes.txt"
    secret.write_text("do not read me", encoding="utf-8")
    tool = RecallToolResultTool(str(tmp_path))

    for raw in ("notes.txt", str(secret), "../" * 4 + "notes.txt"):
        result = await tool.execute(path=raw)
        assert "only reads inside" in result

    # Traversal from inside the root is resolved, then rejected the same way.
    _spill(tmp_path, "sess/c.txt", "ok")
    result = await tool.execute(
        path=".deepcode/tool-results/sess/../../../../notes.txt"
    )
    assert "only reads inside" in result or "not found" in result


@pytest.mark.asyncio
async def test_missing_file_lists_recent_spills(tmp_path: Path) -> None:
    _spill(tmp_path, "sess/newer.txt", "new")
    _spill(tmp_path, "sess/older.txt", "old")
    tool = RecallToolResultTool(str(tmp_path))

    result = await tool.execute(path=".deepcode/tool-results/sess/gone.txt")

    assert "not found" in result
    assert "Recent spills:" in result
    assert "sess/newer.txt" in result


@pytest.mark.asyncio
async def test_char_cap_clips_and_keeps_paging_forward(tmp_path: Path) -> None:
    _spill(tmp_path, "sess/long.txt", "y" * 80 + "\nnext\n")
    tool = RecallToolResultTool(str(tmp_path))

    result = await tool.execute(
        path=".deepcode/tool-results/sess/long.txt", max_chars=20
    )

    assert "line clipped at max_chars" in result
    assert result.rstrip().endswith("next") or "offset=2" in result


def test_tool_is_read_only() -> None:
    tool = RecallToolResultTool(".")
    assert tool.read_only is True
    assert tool.name == "recall_tool_result"
