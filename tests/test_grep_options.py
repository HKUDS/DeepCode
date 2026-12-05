"""grep's output modes and context options, on both search backends.

``GrepTool`` used to render one shape only: ``path:line: text`` for every
match, capped at 200. The options here follow the grep contract a coding agent
already knows (``output_mode``, ``-C`` context, ``-i``, ``head_limit``), so a
caller can ask for the file list or the counts instead of parsing 200 lines.

Each shape is asserted against the real backend when ripgrep is installed and
against the Python fallback when it is not: the two must agree, because the
fallback is the only path on a machine without ``rg``.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.harness.tools.search import GrepTool


@pytest.fixture()
def workspace(tmp_path):
    (tmp_path / "a.py").write_text(
        "def alpha():\n    return 1\n\nbeta = 2\n", encoding="utf-8"
    )
    (tmp_path / "b.py").write_text("ALPHA = True\n", encoding="utf-8")
    return tmp_path


@pytest.mark.asyncio
async def test_content_adds_the_requested_context_lines(workspace):
    out = await GrepTool(str(workspace)).execute(pattern="def alpha", context=1)
    assert "a.py:1:def alpha():" in out
    assert "a.py-2-    return 1" in out


@pytest.mark.asyncio
@pytest.mark.parametrize("ripgrep", [True, False])
async def test_files_with_matches_lists_each_file_once(workspace, monkeypatch, ripgrep):
    if not ripgrep:
        monkeypatch.setattr("core.harness.tools.search.shutil.which", lambda _: None)
    elif shutil.which("rg") is None:
        pytest.skip("needs ripgrep")

    out = await GrepTool(str(workspace)).execute(
        pattern="alpha", output_mode="files_with_matches", case_insensitive=True
    )
    assert set(out.splitlines()) == {"a.py", "b.py"}


@pytest.mark.asyncio
@pytest.mark.parametrize("ripgrep", [True, False])
async def test_count_reports_per_file_counts_and_a_total(
    workspace, monkeypatch, ripgrep
):
    if not ripgrep:
        monkeypatch.setattr("core.harness.tools.search.shutil.which", lambda _: None)
    elif shutil.which("rg") is None:
        pytest.skip("needs ripgrep")

    out = await GrepTool(str(workspace)).execute(
        pattern="alpha", output_mode="count", case_insensitive=True
    )
    assert "a.py:1" in out and "b.py:1" in out
    assert "total 2 matches in 2 files" in out


@pytest.mark.asyncio
async def test_case_insensitive_and_head_limit(workspace):
    tool = GrepTool(str(workspace))
    sensitive = await tool.execute(pattern="alpha")
    assert "b.py" not in sensitive
    limited = await tool.execute(pattern="alpha", case_insensitive=True, head_limit=1)
    assert "more matches" in limited


@pytest.mark.asyncio
async def test_invalid_mode_and_regex_are_reported(workspace):
    tool = GrepTool(str(workspace))
    assert "output_mode must be" in await tool.execute(pattern="x", output_mode="bogus")
    invalid = await tool.execute(pattern="(")
    assert "invalid regular expression" in invalid.lower()


@pytest.mark.asyncio
async def test_fallback_count_covers_files_beyond_the_display_limit(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("core.harness.tools.search.shutil.which", lambda _: None)
    monkeypatch.setattr("core.harness.tools.search._MAX_MATCHES", 1)
    for index in range(8):
        (tmp_path / f"{index}.txt").write_text("sample\n", encoding="utf-8")
    tool = GrepTool(str(tmp_path))
    out = await tool.execute(pattern="sample", output_mode="count", head_limit=1)
    assert "total 8 matches in 8 files" in out
    assert "7 more files" in out
