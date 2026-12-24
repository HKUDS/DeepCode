"""Per-turn file captures: first snapshot wins, restore puts bytes back."""

from __future__ import annotations

import pytest

from core.harness import checkpoints
from core.harness.tools.files import EditTool, WriteTool
from core.harness.tools.patch import ApplyPatchTool


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setattr(checkpoints, "deepcode_home", lambda: tmp_path)
    return tmp_path


def test_capture_restore_and_delete_created_files(tmp_path):
    existing = tmp_path / "keep.txt"
    existing.write_text("original", encoding="utf-8")
    created = tmp_path / "created.txt"

    capture = checkpoints.capture_for("thr_1", "turn_1")
    capture(str(existing))
    capture(str(created))  # a path that does not exist yet
    existing.write_text("changed", encoding="utf-8")
    created.write_text("new", encoding="utf-8")

    assert checkpoints.has_manifest("thr_1", "turn_1")
    assert checkpoints.restore("thr_1", "turn_1") == 2
    assert existing.read_text(encoding="utf-8") == "original"
    assert not created.exists()


def test_created_file_is_deleted_on_restore(tmp_path):
    created = tmp_path / "created.txt"
    capture = checkpoints.capture_for("thr_1", "turn_1")
    capture(str(created))
    created.write_text("new", encoding="utf-8")

    assert checkpoints.restore("thr_1", "turn_1") == 1
    assert not created.exists()


def test_only_the_first_snapshot_per_path_is_kept(tmp_path):
    target = tmp_path / "file.txt"
    target.write_text("v1", encoding="utf-8")
    capture = checkpoints.capture_for("thr_1", "turn_1")

    capture(str(target))
    target.write_text("v2", encoding="utf-8")
    capture(str(target))
    target.write_text("v3", encoding="utf-8")

    checkpoints.restore("thr_1", "turn_1")
    assert target.read_text(encoding="utf-8") == "v1"


def test_no_turn_means_no_capture(tmp_path):
    capture = checkpoints.capture_for("thr_1", None)
    capture(str(tmp_path / "x.txt"))
    assert not checkpoints.has_manifest("thr_1", "turn_none")


def test_restore_without_a_manifest_is_a_no_op(tmp_path):
    assert checkpoints.restore("thr_1", "turn_missing") == 0


@pytest.mark.asyncio
async def test_write_tool_captures_before_overwriting(tmp_path):
    target = tmp_path / "file.txt"
    target.write_text("before", encoding="utf-8")
    tool = WriteTool(
        str(tmp_path), checkpoint_capture=checkpoints.capture_for("thr", "turn_1")
    )

    await tool.execute(file_path="file.txt", content="after")
    assert target.read_text(encoding="utf-8") == "after"

    checkpoints.restore("thr", "turn_1")
    assert target.read_text(encoding="utf-8") == "before"


@pytest.mark.asyncio
async def test_edit_tool_captures_before_replacing(tmp_path):
    target = tmp_path / "file.txt"
    target.write_text("alpha", encoding="utf-8")
    tool = EditTool(
        str(tmp_path), checkpoint_capture=checkpoints.capture_for("thr", "turn_1")
    )

    await tool.execute(file_path="file.txt", old_string="alpha", new_string="beta")
    checkpoints.restore("thr", "turn_1")

    assert target.read_text(encoding="utf-8") == "alpha"


@pytest.mark.asyncio
async def test_apply_patch_captures_every_touched_file(tmp_path):
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("one", encoding="utf-8")
    second.write_text("two", encoding="utf-8")
    tool = ApplyPatchTool(
        str(tmp_path), checkpoint_capture=checkpoints.capture_for("thr", "turn_1")
    )

    patch = (
        "*** Begin Patch\n"
        "*** Update File: first.txt\n"
        "@@\n-one\n+ONE\n"
        "*** Update File: second.txt\n"
        "@@\n-two\n+TWO\n"
        "*** End Patch\n"
    )
    await tool.execute(patch=patch)
    checkpoints.restore("thr", "turn_1")

    assert first.read_text(encoding="utf-8") == "one"
    assert second.read_text(encoding="utf-8") == "two"
