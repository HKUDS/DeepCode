"""Typed memory-kind tests for the memory tool."""

from __future__ import annotations

import asyncio

from core.harness.memory import MEMORY_KINDS, MemoryTool


def _run(tool: MemoryTool, **kwargs):
    return asyncio.run(tool.execute(**kwargs))


def test_write_with_kind_adds_a_first_line_marker(tmp_path):
    tool = MemoryTool(str(tmp_path))

    assert "Saved memory" in _run(
        tool,
        action="write",
        name="prefs.md",
        content="Use tabs.",
        kind="preference",
    )

    text = _run(tool, action="read", name="prefs.md")
    assert text == "<!-- memory-kind: preference -->\nUse tabs."
    assert _run(tool, action="list") == "prefs.md [preference]"


def test_append_keeps_the_existing_kind(tmp_path):
    tool = MemoryTool(str(tmp_path))
    _run(tool, action="write", name="facts.md", content="one", kind="fact")

    assert "Saved memory" in _run(
        tool, action="append", name="facts.md", content="two", kind="fact"
    )

    assert _run(tool, action="read", name="facts.md") == (
        "<!-- memory-kind: fact -->\none\ntwo"
    )


def test_append_to_untagged_file_adds_the_kind(tmp_path):
    tool = MemoryTool(str(tmp_path))
    _run(tool, action="write", name="tasks.md", content="old")

    _run(tool, action="append", name="tasks.md", content="new", kind="task")

    assert _run(tool, action="read", name="tasks.md") == (
        "<!-- memory-kind: task -->\nold\nnew"
    )


def test_append_rejects_a_kind_mismatch(tmp_path):
    tool = MemoryTool(str(tmp_path))
    _run(tool, action="write", name="note.md", content="body", kind="fact")

    out = _run(tool, action="append", name="note.md", content="more", kind="task")

    assert out.startswith("Error:") and "tagged 'fact'" in out
    assert _run(tool, action="read", name="note.md") == (
        "<!-- memory-kind: fact -->\nbody"
    )


def test_unknown_kind_is_refused(tmp_path):
    tool = MemoryTool(str(tmp_path))

    out = _run(tool, action="write", name="x.md", content="body", kind="bogus")

    assert out.startswith("Error:") and "invalid memory kind" in out
    assert MEMORY_KINDS == ("profile", "preference", "fact", "task", "interest")
