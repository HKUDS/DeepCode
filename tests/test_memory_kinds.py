"""Typed memory-kind tests for the memory tool."""

from __future__ import annotations

import asyncio
import os
import sys

import pytest

from core.harness.memory import (
    MEMORY_KINDS,
    MemoryTool,
    consolidate_memory_index,
)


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


# -- how a kind lives with the rest of memory ---------------------------------

_FACT = "<!-- memory-kind: fact -->\n"
_TASK = "<!-- memory-kind: task -->\n"
_BOM = chr(0xFEFF)  # what some editors save in front of a file


def _notes(tmp_path):
    directory = tmp_path / ".deepcode" / "memory"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def test_a_note_keeps_its_kind_until_a_write_names_another(tmp_path):
    tool = MemoryTool(str(tmp_path))
    _run(tool, action="write", name="n.md", content="one", kind="fact")

    out = _run(tool, action="write", name="n.md", content="two")
    assert out == f"Saved memory: n.md [fact] ({len(_FACT) + 3} chars)."
    assert _run(tool, action="read", name="n.md") == _FACT + "two"

    _run(tool, action="write", name="n.md", content="three", kind="task")
    out = _run(tool, action="append", name="n.md", content="four")
    assert out.startswith("Saved memory: n.md [task] (")
    assert _run(tool, action="read", name="n.md") == _TASK + "three\nfour"
    _run(tool, action="write", name="a.md", content="no kind")
    assert _run(tool, action="list") == "a.md\nn.md [task]"


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r"], ids=["lf", "crlf", "cr"])
def test_a_marker_at_the_top_of_the_content_is_the_kind(tmp_path, end):
    # What a note that was read back and is written again carries.
    tool = MemoryTool(str(tmp_path))
    marker = _FACT.strip() + end

    _run(tool, action="write", name="n.md", content=marker + "body")
    _run(tool, action="append", name="n.md", content=marker + "more")
    _run(tool, action="write", name="plain.md", content="body")
    _run(tool, action="append", name="plain.md", content=marker + "more")

    for name in ("n.md", "plain.md"):
        assert _run(tool, action="read", name=name) == _FACT + "body\nmore"
    out = _run(tool, action="write", name="n.md", content=marker + "x", kind="task")
    assert out.startswith("Error:") and "content is tagged 'fact'" in out
    for only_a_marker in (marker, _FACT.strip()):
        out = _run(tool, action="write", name="n.md", content=only_a_marker)
        assert out == "Error: content is required for write/append."


@pytest.mark.parametrize(
    "other",
    ["<!-- memory-kind: bogus -->", "<!-- Memory-Kind: Fact -->"],
    ids=["unknown", "case"],
)
def test_only_the_five_kinds_spelt_exactly_make_a_marker(tmp_path, other):
    tool = MemoryTool(str(tmp_path))
    _run(tool, action="write", name="n.md", content=other + "\nbody")
    assert _run(tool, action="list") == "n.md"

    _run(tool, action="append", name="n.md", content="more", kind="fact")

    assert _run(tool, action="read", name="n.md") == _FACT + other + "\nbody\nmore"
    assert tool.validate_params({"action": "list", "kind": "bogus"})
    assert not tool.validate_params({"action": "list", "kind": "fact"})


def test_the_widest_marker_is_one_for_list_and_for_a_write(tmp_path):
    gap = " " * 4 + "\t" * 4
    marker = f"{gap}<!--{gap}memory-kind:{gap}preference{gap}-->{gap}\n"
    (_notes(tmp_path) / "n.md").write_text(marker + "body", encoding="utf-8")
    tool = MemoryTool(str(tmp_path))

    assert _run(tool, action="list") == "n.md [preference]"
    out = _run(tool, action="append", name="n.md", content="more", kind="task")
    assert out.startswith("Error:") and "tagged 'preference'" in out


@pytest.mark.parametrize(
    "first_line",
    [
        _FACT.strip() + " " * 180 + "and more",
        "<!--" + " " * 9 + "memory-kind: fact -->",
    ],
    ids=["text-after", "nine-spaces"],
)
def test_a_longer_first_line_is_no_marker_for_list_or_for_a_write(tmp_path, first_line):
    (_notes(tmp_path) / "n.md").write_text(first_line + "\nbody", encoding="utf-8")
    tool = MemoryTool(str(tmp_path))

    assert _run(tool, action="list") == "n.md"
    _run(tool, action="append", name="n.md", content="more", kind="task")
    assert _run(tool, action="read", name="n.md") == (
        _TASK + first_line + "\nbody\nmore"
    )


@pytest.mark.parametrize(
    ("action", "name", "marked"),
    [
        ("write", "MEMORY.md", False),
        ("append", "MEMORY.md", False),
        ("write", "memory.md", False),
        ("write", "MEMORY.md", True),
    ],
    ids=["write", "append", "lower-case", "marker"],
)
def test_the_index_is_not_given_a_kind(tmp_path, action, name, marked):
    # One more line in MEMORY.md and it is no longer read as pointers.
    tool = MemoryTool(str(tmp_path))
    pointer = "- [A](a.md) — one"
    call = (
        {"content": _FACT + pointer} if marked else {"content": pointer, "kind": "fact"}
    )

    out = _run(tool, action=action, name=name, **call)

    assert out.startswith("Error:") and "it has no kind" in out
    assert _run(tool, action="list") == "(no memory yet)"


@pytest.mark.parametrize("action", ["write", "append"])
def test_a_marker_someone_put_in_the_index_does_not_stay(tmp_path, action):
    index = _notes(tmp_path) / "MEMORY.md"
    index.write_text(_FACT + "- [A](a.md) — one\n", encoding="utf-8")
    tool = MemoryTool(str(tmp_path))
    assert _run(tool, action="list") == "MEMORY.md"

    _run(tool, action=action, name="MEMORY.md", content="- [B](b.md) — two")

    kept = "- [A](a.md) — one\n" if action == "append" else ""
    assert index.read_text(encoding="utf-8") == kept + "- [B](b.md) — two"


@pytest.mark.parametrize(
    ("body", "hook"),
    [
        (_FACT + "Use tabs.", "Use tabs."),
        (_BOM + _FACT + "Use tabs.", "Use tabs."),
        (_FACT + _FACT + "Use tabs.", "Use tabs."),
        ("<!-- Memory-Kind: Fact -->\nUse tabs.", "Use tabs."),
        (_FACT.strip() + " <!-- lint: off -->\nUse tabs.", "Use tabs."),
        ("<!-- why --> Use tabs.", "<!-- why --> Use tabs."),
    ],
    ids=["marker", "bom", "twice", "misspelt", "two-comments", "comment-and-text"],
)
def test_the_tidy_up_pass_does_not_take_a_comment_for_the_note(tmp_path, body, hook):
    (_notes(tmp_path) / "prefs.md").write_text(body, encoding="utf-8")

    assert consolidate_memory_index(str(tmp_path)).lines == (
        f"- [prefs](prefs.md) — {hook}",
    )


def test_a_note_saved_with_a_byte_order_mark_is_read_without_it(tmp_path):
    notes = _notes(tmp_path)
    (notes / "edited.md").write_text(_BOM + _FACT + "x", encoding="utf-8")
    (notes / "plain.md").write_text(_BOM + "x", encoding="utf-8")
    tool = MemoryTool(str(tmp_path))

    assert _run(tool, action="list") == "edited.md [fact]\nplain.md"
    for name, text in (("edited.md", _FACT + "x"), ("plain.md", "x")):
        assert _run(tool, action="read", name=name) == text
        _run(tool, action="append", name=name, content="y")
        assert (notes / name).read_text(encoding="utf-8") == text + "\ny"
    # The same when the mark comes in with the content.
    _run(tool, action="write", name="new.md", content=_BOM + _FACT + "x")
    assert (notes / "new.md").read_text(encoding="utf-8") == _FACT + "x"


def test_appending_to_a_note_that_is_only_its_marker(tmp_path):
    note = _notes(tmp_path) / "n.md"
    note.write_text(_FACT, encoding="utf-8")

    _run(MemoryTool(str(tmp_path)), action="append", name="n.md", content="x")

    assert note.read_text(encoding="utf-8") == _FACT + "x"


def test_list_does_not_open_a_note_that_links_out_of_the_project(tmp_path):
    project, outside = tmp_path / "project", tmp_path / "outside.md"
    outside.write_text(_FACT + "not a note of this project", encoding="utf-8")
    try:
        os.symlink(outside, _notes(project) / "linked.md")
    except (OSError, NotImplementedError) as exc:  # Windows without privilege
        pytest.skip(f"cannot create symlink here: {exc}")

    assert _run(MemoryTool(str(project)), action="list") == "linked.md"


@pytest.mark.skipif(
    sys.platform == "win32" or not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs a file its owner cannot read",
)
def test_a_note_that_cannot_be_read_is_listed_and_is_not_lost(tmp_path):
    note = _notes(tmp_path) / "n.md"
    note.write_text(_FACT + "old", encoding="utf-8")
    note.chmod(0o200)
    tool = MemoryTool(str(tmp_path))

    assert _run(tool, action="list") == "n.md"
    # Appending needs what is there: nothing is written over what it cannot read.
    assert _run(tool, action="append", name="n.md", content="more").startswith("Error")
    note.chmod(0o600)
    assert note.read_text(encoding="utf-8") == _FACT + "old"
    note.chmod(0o200)
    assert _run(tool, action="write", name="n.md", content="new").startswith("Saved")
    note.chmod(0o600)
    assert note.read_text(encoding="utf-8") == "new"
