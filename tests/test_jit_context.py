"""Subdirectory instructions load when a file is first touched."""

from __future__ import annotations

import asyncio
import os

import pytest

from core.harness.jit_context import JitContextProvider
from core.harness.tools.files import ReadTool


def _read(tool: ReadTool, path: str):
    return asyncio.run(tool.execute(file_path=path))


def test_nearest_subdirectory_context_loads_once(tmp_path):
    (tmp_path / "AGENTS.md").write_text("root rules", encoding="utf-8")
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "AGENTS.md").write_text("pkg rules", encoding="utf-8")
    (pkg / "a.py").write_text("print(1)\n", encoding="utf-8")
    other = tmp_path / "other"
    other.mkdir()
    (other / "b.py").write_text("print(2)\n", encoding="utf-8")

    jit = JitContextProvider(tmp_path)
    tool = ReadTool(str(tmp_path), jit_context=jit)

    first = _read(tool, "pkg/a.py")
    assert "Newly discovered project context" in first
    assert "pkg rules" in first

    second = _read(tool, "pkg/a.py")
    assert "pkg rules" not in second
    assert "Newly discovered" not in second

    untouched = _read(tool, "other/b.py")
    assert "pkg rules" not in untouched


def test_root_context_is_not_reloaded_for_each_directory(tmp_path):
    (tmp_path / "AGENTS.md").write_text("root rules", encoding="utf-8")
    for name in ("a", "b"):
        sub = tmp_path / name
        sub.mkdir()
        (sub / "x.py").write_text("x\n", encoding="utf-8")

    jit = JitContextProvider(tmp_path)
    tool = ReadTool(str(tmp_path), jit_context=jit)

    first = _read(tool, "a/x.py")
    second = _read(tool, "b/x.py")
    assert first.count("root rules") == 1
    assert "root rules" not in second


def test_symlink_outside_the_workspace_is_ignored(tmp_path):
    outside = tmp_path.parent / "outside-jit"
    outside.mkdir(exist_ok=True)
    (outside / "AGENTS.md").write_text("outside rules", encoding="utf-8")
    link = tmp_path / "linked"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this host")

    jit = JitContextProvider(tmp_path)
    assert jit.discover(link / "AGENTS.md") == ""
    assert "outside" not in "".join(jit.loaded_paths)
