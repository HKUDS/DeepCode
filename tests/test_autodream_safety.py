"""Autodream safety: backup, preview, lock, restore."""

from __future__ import annotations

import asyncio

from core.harness.memory import memory_dir
from core.loop.autodream import consolidate_memory
from core.loop.autodream_safety import LOCK_NAME, diff, snapshot


def _seed(tmp_path):
    root = memory_dir(tmp_path)
    root.mkdir(parents=True, exist_ok=True)
    (root / "note.md").write_text("original fact", encoding="utf-8")
    return root


def test_preview_restores_every_byte_and_reports_changes(tmp_path):
    root = _seed(tmp_path)

    async def runner(prompt):
        assert "PREVIEW ONLY" in prompt
        (root / "note.md").write_text("rewritten", encoding="utf-8")
        (root / "new.md").write_text("new fact", encoding="utf-8")
        return "stop", "plan"

    before = snapshot(root, keep=False)
    result = asyncio.run(
        consolidate_memory(str(tmp_path), prompt_runner=runner, preview=True)
    )

    assert result.preview is True
    assert (root / "note.md").read_text(encoding="utf-8") == "original fact"
    assert not (root / "new.md").exists()
    assert result.changes == {
        "added": ["new.md"],
        "changed": ["note.md"],
        "removed": [],
    }
    assert not (root / LOCK_NAME).exists()
    assert diff(before, root) == {"added": [], "changed": [], "removed": []}


def test_failure_restores_and_releases_the_lock(tmp_path):
    root = _seed(tmp_path)

    async def runner(prompt):
        (root / "note.md").write_text("half-written", encoding="utf-8")
        raise RuntimeError("model died")

    try:
        asyncio.run(consolidate_memory(str(tmp_path), prompt_runner=runner))
    except RuntimeError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected RuntimeError")

    assert (root / "note.md").read_text(encoding="utf-8") == "original fact"
    assert not (root / LOCK_NAME).exists()


def test_second_run_is_refused_while_the_lock_is_held(tmp_path):
    root = _seed(tmp_path)
    (root / LOCK_NAME).write_text("held", encoding="utf-8")

    result = asyncio.run(
        consolidate_memory(str(tmp_path), prompt_runner=lambda prompt: _ok())
    )

    assert result.ran is False
    assert "already running" in result.summary


async def _ok():
    return "stop", "no changes"


def test_success_keeps_a_backup_and_reports_diff(tmp_path):
    root = _seed(tmp_path)

    async def runner(prompt):
        (root / "note.md").write_text("tidied", encoding="utf-8")
        return "stop", "merged"

    result = asyncio.run(consolidate_memory(str(tmp_path), prompt_runner=runner))

    assert result.ran is True
    assert result.backup is not None
    assert (root / "note.md").read_text(encoding="utf-8") == "tidied"
    assert result.changes["changed"] == ["note.md"]
