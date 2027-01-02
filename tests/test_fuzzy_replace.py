"""Tests for the P2 nine-strategy fuzzy-replace engine.

Each replacer strategy gets a case that ONLY it (or an earlier one) can
satisfy, plus the dispatcher's guards (uniqueness, disproportionate match,
empty/identical). This is the contract behind "edit success rate >= 95%".
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.harness.tools.replace import (  # noqa: E402
    DisproportionateMatchError,
    MultipleMatchesError,
    NotFoundError,
    _levenshtein,
    block_anchor_replacer,
    context_aware_replacer,
    replace,
)


# --- exact (SimpleReplacer) -------------------------------------------------


def test_exact_match():
    assert replace("a = 1\nb = 2\n", "b = 2", "b = 3") == "a = 1\nb = 3\n"


def test_identical_raises():
    with pytest.raises(ValueError, match="identical"):
        replace("x", "a", "a")


def test_empty_old_string_raises():
    with pytest.raises(ValueError, match="empty"):
        replace("x", "", "a")


def test_not_found_raises():
    with pytest.raises(NotFoundError):
        replace("a = 1\n", "z = 9", "z = 0")


# --- LineTrimmedReplacer (trailing/leading whitespace on lines) -------------


def test_line_trimmed_match():
    # old_string has different trailing whitespace than the file.
    content = "def f():\n    return 1  \n"
    out = replace(content, "def f():\n    return 1", "def f():\n    return 2")
    assert "return 2" in out


# --- WhitespaceNormalizedReplacer (collapsed spaces) ------------------------


def test_whitespace_normalized_match():
    content = "x   =    1\n"
    out = replace(content, "x = 1", "x = 2")
    assert out == "x = 2\n"


# --- IndentationFlexibleReplacer (whole block indented differently) ---------


def test_indentation_flexible_match():
    content = "class C:\n        def m(self):\n            return 1\n"
    # model provides the block at a different (zero) indentation
    out = replace(
        content,
        "def m(self):\n    return 1",
        "def m(self):\n    return 2",
    )
    assert "return 2" in out


# --- BlockAnchorReplacer (first/last line anchor, middle drifted) -----------


def test_block_anchor_match_with_drifted_middle():
    content = "def start():\n    a = compute_thing()\n    return done()\n"
    # middle line differs slightly from the file; anchors match
    old = "def start():\n    a = compute_thingy()\n    return done()"
    new = "def start():\n    a = X\n    return done()"
    out = replace(content, old, new)
    assert "a = X" in out


def test_block_anchor_rejects_two_line_search_with_trailing_newline():
    content = "if ok:\n    do_important_thing()\nreturn True\n"
    old = "if ok:\nreturn True\n"
    assert list(block_anchor_replacer(content, old)) == []
    assert list(context_aware_replacer(content, old)) == []
    with pytest.raises(NotFoundError):
        replace(content, old, "if ok:\nreturn False\n")


# --- EscapeNormalizedReplacer (literal \n in old_string) --------------------


def test_escape_normalized_match():
    content = "line1\nline2\n"
    out = replace(content, "line1\\nline2", "L1\nL2")
    assert out == "L1\nL2\n"


# --- TrimmedBoundaryReplacer (surrounding blank lines in old_string) --------


def test_trimmed_boundary_match():
    content = "keep\ntarget line\nkeep2\n"
    out = replace(content, "\ntarget line\n", "TARGET")
    assert "TARGET" in out


# --- guards -----------------------------------------------------------------


def test_uniqueness_required_without_replace_all():
    content = "x = 1\nx = 1\n"
    with pytest.raises(MultipleMatchesError):
        replace(content, "x = 1", "x = 2")


def test_replace_all_replaces_every_occurrence():
    content = "x = 1\nx = 1\n"
    out = replace(content, "x = 1", "x = 2", replace_all=True)
    assert out == "x = 2\nx = 2\n"


def test_disproportionate_match_refused():
    # whitespace-normalized matching would map a short 2-line old_string onto a
    # line padded with 600 spaces — a span far larger than old_string, which
    # the guard must refuse rather than silently blow away.
    content = "a" + " " * 600 + "b\nc\n"
    with pytest.raises(DisproportionateMatchError):
        replace(content, "a b\nc", "X")


def test_strategies_tried_in_priority_order():
    # Exact match must win even if a looser strategy could also match.
    content = "a = 1\na=1\n"
    # "a = 1" exact-matches line 1 uniquely.
    out = replace(content, "a = 1", "a = 2")
    assert out == "a = 2\na=1\n"


def test_exact_match_at_two_indentations_is_ambiguous():
    # "return None" occurs twice, at different indentation. The trimmed-line
    # strategy used to see the deeper line as unique and replace it whole,
    # editing an arbitrary occurrence and dropping its indentation.
    content = (
        "def load(path):\n"
        "    if not path:\n"
        "        return None\n"
        "    data = read(path)\n"
        "    return None\n"
    )
    with pytest.raises(MultipleMatchesError):
        replace(content, "return None", "return {}")


def test_exact_duplicate_is_not_resolved_by_a_looser_match():
    # Two exact copies plus one that only matches after whitespace collapse:
    # the loose copy must not be edited in place of the exact ones.
    content = "x = 1\nx = 1\nx  =  1\n"
    with pytest.raises(MultipleMatchesError):
        replace(content, "x = 1", "x = 2")


def test_an_edit_that_leaves_out_a_line_is_refused_and_lands_nowhere_else():
    def block(name, before="", after=""):
        return (
            f"def {name}():\n    try:\n{before}        push_{name}(b)\n"
            f"        mark(b)\n{after}        except ApiError:\n"
        )

    users = block("users", after="        commit()\n")
    old = "    try:\n        push_users(b)\n        mark(b)\n        except ApiError:"
    for content, given in (
        (users + block("groups"), old),
        (block("users", before="        lock()\n") + block("groups"), old),
        (block("groups") + block("users", after="        a()\n        c()\n"), old),
        (users, old.replace("mark(b)\n", "mark(b)\n\n")),  # a blank in its place
    ):
        with pytest.raises(NotFoundError, match="leaves out a line"):
            replace(content, given, given.replace("(b)", "(b, 2)"))


def test_the_edit_distance():
    for a, b, distance in (
        ("", "abc", 3),
        ("kitten", "sitting", 3),
        ("flaw", "lawn", 2),
        ("中文字", "中字", 1),
        ("a" * 300, "b" + "a" * 299, 1),
        ("abc" * 100, "cab" * 100, 2),
    ):
        assert _levenshtein(a, b) == _levenshtein(b, a) == distance
