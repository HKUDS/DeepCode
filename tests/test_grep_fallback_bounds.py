"""Bounds and rg-fallback behavior for the native grep tool.

rg exits 2 when a path it skipped could not be opened even though the search
itself completed; that output must be used rather than falling back to the
unbounded pure-Python walk. The fallback itself is capped in files scanned
and wall time so one grep cannot pin the shared event loop for minutes.
"""

from __future__ import annotations

import pytest

from core.harness.tools import search as search_module
from core.harness.tools.search import GlobTool, GrepTool


@pytest.mark.asyncio
async def test_grep_uses_rg_output_when_only_unreadable_paths_failed(
    tmp_path, monkeypatch
):
    (tmp_path / "a.py").write_text("needle\n", encoding="utf-8")
    monkeypatch.setattr("core.harness.tools.search.shutil.which", lambda _name: "rg")

    async def fake_run(argv, timeout=30):
        stderr = (
            b"rg: " + str(tmp_path / "locked").encode() + b": Permission denied "
            b"(os error 5)\n"
        )
        return 2, (f"{tmp_path / 'a.py'}\0" + "1:needle\n").encode(), stderr

    monkeypatch.setattr(search_module, "run_captured", fake_run)

    def fail_fallback(*args, **kwargs):
        raise AssertionError("python fallback ran after rg only hit unreadable paths")

    monkeypatch.setattr(GrepTool, "_python_grep", fail_fallback)

    out = await GrepTool(str(tmp_path)).execute(pattern="needle")

    assert out == "a.py:1:needle"


@pytest.mark.asyncio
async def test_grep_falls_back_when_rg_fails_for_another_reason(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("needle\n", encoding="utf-8")
    monkeypatch.setattr("core.harness.tools.search.shutil.which", lambda _name: "rg")

    async def fake_run(argv, timeout=30):
        return 2, b"", b"rg: fatal: something unexpected\n"

    monkeypatch.setattr(search_module, "run_captured", fake_run)

    out = await GrepTool(str(tmp_path)).execute(pattern="needle")

    assert out == "a.py:1:needle"


@pytest.mark.parametrize(
    ("stderr", "expected"),
    [
        (b"rg: /tmp/locked: Permission denied (os error 5)\n", True),
        (
            b"rg: C:\\x: \xe6\x8b\x92\xe7\xbb\x9d\xe8\xae\xbf\xe9\x97\xae (os error 5)\n",
            True,
        ),
        (b"rg: C:\\x: Access is denied. (os error 5)\n", True),
        (b"rg: /tmp/locked: Permission denied (os error 5)\nrg: fatal: bad\n", False),
        (b"rg: fatal: bad\n", False),
        (b"", False),
    ],
)
def test_rg_unreadable_path_detection(stderr, expected):
    assert search_module._rg_failed_only_on_unreadable_paths(stderr) is expected


@pytest.mark.asyncio
async def test_python_grep_stops_at_the_file_budget(tmp_path, monkeypatch):
    for i in range(10):
        (tmp_path / f"f{i}.txt").write_text("needle\n", encoding="utf-8")
    monkeypatch.setattr("core.harness.tools.search.shutil.which", lambda _name: None)
    monkeypatch.setattr(search_module, "_MAX_PY_SCAN_FILES", 3)

    out = await GrepTool(str(tmp_path)).execute(pattern="needle")

    assert "scan stopped after 3 files; narrow the path or pattern" in out
    assert out.count(":1:needle") == 3


@pytest.mark.asyncio
async def test_python_grep_caps_matched_files_in_listing_modes(tmp_path, monkeypatch):
    for i in range(10):
        (tmp_path / f"f{i}.txt").write_text("needle\n", encoding="utf-8")
    monkeypatch.setattr("core.harness.tools.search.shutil.which", lambda _name: None)
    monkeypatch.setattr(search_module, "_MAX_MATCHED_FILES", 3)

    out = await GrepTool(str(tmp_path)).execute(
        pattern="needle", output_mode="files_with_matches"
    )

    lines = out.splitlines()
    assert len(lines) == 4  # three files, then the stop note
    assert "stopped after 3 matching files; narrow the pattern" in lines[-1]


@pytest.mark.asyncio
async def test_python_grep_stops_at_the_time_budget(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("needle\n", encoding="utf-8")
    monkeypatch.setattr("core.harness.tools.search.shutil.which", lambda _name: None)
    # deadline = 0.0 + 30.0; the first check already sees 1000.0
    ticks = iter([0.0])
    monkeypatch.setattr(search_module.time, "monotonic", lambda: next(ticks, 1_000.0))

    out = await GrepTool(str(tmp_path)).execute(pattern="needle")

    assert "scan stopped after 30s; narrow the path or pattern" in out


def test_grep_and_glob_declare_a_deadline(tmp_path):
    for tool in (GrepTool(str(tmp_path)), GlobTool(str(tmp_path))):
        timeout = tool.timeout_s
        assert timeout is not None and timeout > 0, tool.name
