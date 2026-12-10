"""Session handoff summaries: durable topic plus MEMORY.md pointer."""

from __future__ import annotations

import pytest

from core.harness.memory import memory_dir, parse_memory_index
from core.harness.session_summary import write_session_summary
from core.harness.tools.session_summary import SessionSummaryTool


def test_summary_writes_a_topic_and_a_pointer(tmp_path):
    path = write_session_summary(
        tmp_path,
        title="Ship the parser",
        summary="Parser landed.\nOpen: fuzz the tokenizer.",
        tags=["parser", "tests"],
        session_key="session-1",
    )

    assert path.is_file()
    body = path.read_text(encoding="utf-8")
    assert "# Ship the parser" in body
    assert "Open: fuzz the tokenizer." in body
    assert "Tags: parser, tests" in body
    assert "Session: session-1" in body

    index = (memory_dir(tmp_path) / "MEMORY.md").read_text(encoding="utf-8")
    pointers = parse_memory_index(index)
    assert [pointer.target for pointer in pointers] == [path.name]
    assert pointers[0].title == "Ship the parser"
    assert "Parser landed." in pointers[0].hook


def test_existing_pointer_index_is_preserved_and_appended(tmp_path):
    memory = memory_dir(tmp_path)
    memory.mkdir(parents=True)
    (memory / "MEMORY.md").write_text(
        "# Memory\n\n- [Old](old.md) — old note\n", encoding="utf-8"
    )

    write_session_summary(tmp_path, title="New", summary="New note")

    pointers = parse_memory_index((memory / "MEMORY.md").read_text(encoding="utf-8"))
    assert [pointer.target for pointer in pointers[:1]] == ["old.md"]
    assert len(pointers) == 2


def test_a_non_pointer_index_is_not_rewritten(tmp_path):
    memory = memory_dir(tmp_path)
    memory.mkdir(parents=True)
    original = "# Memory\n\n| key | value |\n|---|---|\n| a | b |\n"
    (memory / "MEMORY.md").write_text(original, encoding="utf-8")

    write_session_summary(tmp_path, title="Table", summary="Still a table")

    index = (memory / "MEMORY.md").read_text(encoding="utf-8")
    assert "| a | b |" in index
    assert "session-" in index


def test_title_cannot_escape_the_memory_directory(tmp_path):
    path = write_session_summary(
        tmp_path,
        title="../../etc/passwd",
        summary="safe",
    )

    assert path.parent == memory_dir(tmp_path)
    assert ".." not in path.name
    assert path.name.startswith("session-")


def test_duplicate_titles_get_distinct_files(tmp_path):
    first = write_session_summary(tmp_path, title="Same", summary="one")
    second = write_session_summary(tmp_path, title="Same", summary="two")

    assert first != second
    assert first.is_file() and second.is_file()


def test_missing_text_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        write_session_summary(tmp_path, title="", summary="body")
    with pytest.raises(ValueError):
        write_session_summary(tmp_path, title="title", summary="")


@pytest.mark.asyncio
async def test_tool_writes_and_reports_the_path(tmp_path):
    tool = SessionSummaryTool(tmp_path)

    assert tool.name == "session_summary"
    result = await tool.execute(
        title="Handoff", summary="Did the thing.", tags=["handoff"]
    )
    assert str(result).startswith("Saved session summary:")
    assert (tmp_path / ".deepcode" / "memory").is_dir()


@pytest.mark.asyncio
async def test_tool_rejects_missing_fields(tmp_path):
    tool = SessionSummaryTool(tmp_path)

    assert await tool.execute(title="", summary="body") == "Error: title is required."
    assert (
        await tool.execute(title="title", summary="") == "Error: summary is required."
    )
