"""Tests for the P2 native read / write / edit tools."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.domain.execution_security import (
    ExecutionAccessPreset,
    ExecutionSecurityProfile,
)
from core.harness.tools import default_coding_tools
from core.harness.tools import files
from core.harness.tools.files import EditTool, ReadTool, WriteTool


@pytest.mark.asyncio
async def test_write_then_read_line_numbered(tmp_path):
    w = WriteTool(str(tmp_path))
    r = ReadTool(str(tmp_path))
    out = await w.execute(file_path="a.py", content="x = 1\ny = 2\n")
    assert "Wrote" in out
    read = await r.execute(file_path="a.py")
    assert "1: x = 1" in read
    assert "2: y = 2" in read


@pytest.mark.asyncio
async def test_read_offset_limit(tmp_path):
    (tmp_path / "big.txt").write_text("\n".join(f"line{i}" for i in range(1, 11)))
    r = ReadTool(str(tmp_path))
    out = await r.execute(file_path="big.txt", offset=3, limit=2)
    assert "3: line3" in out and "4: line4" in out
    assert "line1" not in out
    assert "more lines" in out


@pytest.mark.asyncio
async def test_read_reaches_past_the_first_256kb(tmp_path):
    # 4000 lines of ~100 bytes: line 3000 sits well past the first 256 KB.
    lines = [f"line{i:05d} " + "x" * 90 for i in range(1, 4001)]
    (tmp_path / "big.txt").write_text("\n".join(lines) + "\n")
    r = ReadTool(str(tmp_path))

    out = await r.execute(file_path="big.txt", offset=3000, limit=2)
    assert out.startswith("3000: line03000 ")
    assert "3001: line03001 " in out
    assert "use offset=3002 to continue" in out

    # The default window is 2000 lines; it must not stop short silently.
    first = await r.execute(file_path="big.txt")
    assert "2000: line02000 " in first
    assert "use offset=2001 to continue" in first


@pytest.mark.asyncio
async def test_read_output_is_capped_with_a_way_to_continue(tmp_path):
    line = "y" * 1500
    (tmp_path / "wide.txt").write_text("\n".join([line] * 400))
    r = ReadTool(str(tmp_path))

    out = await r.execute(file_path="wide.txt")
    shown = out.count(": " + line)
    assert 0 < shown < 400
    assert len(out.encode()) <= 256 * 1024 + 200
    assert f"use offset={shown + 1} to continue" in out

    # A line longer than the read budget is still one (truncated) line.
    (tmp_path / "minified.js").write_text("a" * 600_000 + "\nb\n")
    out = await r.execute(file_path="minified.js")
    assert out == "1: " + "a" * 2000 + "… [truncated]\n2: b"


@pytest.mark.asyncio
async def test_read_offset_past_the_end_is_not_an_empty_file(tmp_path):
    (tmp_path / "small.txt").write_text("a\nb\nc\n")
    r = ReadTool(str(tmp_path))

    out = await r.execute(file_path="small.txt", offset=10)
    assert out.startswith("Error:")
    assert "3 lines" in out
    assert await r.execute(file_path="small.txt") == "1: a\n2: b\n3: c"

    (tmp_path / "empty.txt").write_text("")
    assert await r.execute(file_path="empty.txt") == "(empty file)"


async def _ticks_during(work) -> int:
    ticks = 0

    async def tick() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.05)
            ticks += 1

    ticker = asyncio.create_task(tick())
    try:
        await work
    finally:
        ticker.cancel()
    return ticks


@pytest.mark.asyncio
async def test_read_does_not_hold_up_the_event_loop(tmp_path, monkeypatch):
    # Streaming to a far offset in a huge file takes a while; other
    # sessions on the service's loop must keep going meanwhile.
    real = files._read_window

    def slow(*args):
        time.sleep(1)
        return real(*args)

    monkeypatch.setattr(files, "_read_window", slow)
    (tmp_path / "a.txt").write_text("x\n")

    assert await _ticks_during(ReadTool(str(tmp_path)).execute(file_path="a.txt")) >= 5


@pytest.mark.asyncio
async def test_read_refuses_a_binary_file_but_not_text_in_another_encoding(tmp_path):
    (tmp_path / "shot.bmp").write_bytes(b"BM\x46\0\0\0\0\0\0\0\x36\0\0\0(\0\0\0")
    r = ReadTool(str(tmp_path))
    assert await r.execute(file_path="shot.bmp") == (
        "Error: shot.bmp is a picture or another binary file, not text, "
        "so its content cannot be shown to you."
    )
    for encoding in ("utf-16", "utf-16-le", "utf-16-be", "latin-1"):
        (tmp_path / "a.txt").write_bytes("Total: 3 \u00e9\n".encode(encoding))
        assert "3" in await r.execute(file_path="a.txt"), encoding


@pytest.mark.asyncio
async def test_read_says_when_a_picture_is_too_large_to_send(tmp_path):
    (tmp_path / "big.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(4_000_000))
    out = await ReadTool(str(tmp_path)).execute(file_path="big.png")
    assert out.startswith("Error: big.png is too large a picture")


@pytest.mark.asyncio
@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no pipes here")
async def test_a_pipe_or_a_device_is_not_opened(tmp_path):
    # Either would keep the thread, or the event loop, for good.
    os.mkfifo(tmp_path / "pipe.ipynb")
    (tmp_path / "zero.png").symlink_to("/dev/zero")
    tools = default_coding_tools(str(tmp_path))
    patch = "*** Begin Patch\n*** Update File: {}\n@@\n-a\n+b\n*** End Patch"
    for name in ("pipe.ipynb", "zero.png"):
        for tool, args in (
            ("read", {"file_path": name}),
            ("write", {"file_path": name, "content": "a"}),
            ("edit", {"file_path": name, "old_string": "a", "new_string": "b"}),
            ("apply_patch", {"patch": patch.format(name)}),
            ("notebook_edit", {"notebook_path": name, "new_source": "a"}),
        ):
            said = await asyncio.wait_for(tools.get(tool).execute(**args), 5)
            assert "pipe or a device" in said or "outside the workspace" in said
    search = asyncio.to_thread(tools.get("grep")._python_grep, "a", tmp_path, None)
    assert await asyncio.wait_for(search, 5) == ([], None)


@pytest.mark.asyncio
async def test_read_missing_file_is_error_data(tmp_path):
    r = ReadTool(str(tmp_path))
    out = await r.execute(file_path="nope.py")
    assert out.startswith("Error: file not found")


@pytest.mark.asyncio
async def test_read_directory_lists_entries(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "f.txt").write_text("x")
    r = ReadTool(str(tmp_path))
    out = await r.execute(file_path=".")
    assert "sub/" in out and "f.txt" in out


@pytest.mark.asyncio
async def test_edit_fuzzy_whitespace(tmp_path):
    (tmp_path / "a.py").write_text("x   =    1\n")
    e = EditTool(str(tmp_path))
    out = await e.execute(file_path="a.py", old_string="x = 1", new_string="x = 2")
    assert "Edited" in out
    assert (tmp_path / "a.py").read_text() == "x = 2\n"


@pytest.mark.asyncio
async def test_edit_ambiguous_is_error_data(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\nx = 1\n")
    e = EditTool(str(tmp_path))
    out = await e.execute(file_path="a.py", old_string="x = 1", new_string="x = 2")
    assert out.startswith("Error:") and "multiple" in out.lower()
    # file unchanged on failure
    assert (tmp_path / "a.py").read_text() == "x = 1\nx = 1\n"


async def _no_diagnostics(_path):
    return []


@pytest.mark.asyncio
async def test_edit_keeps_crlf_on_lines_it_does_not_touch(tmp_path):
    target = tmp_path / "a.py"
    target.write_bytes(b"def f():\r\n    return 1\r\n\r\ndef g():\r\n    return 2\r\n")
    e = EditTool(str(tmp_path), diagnostics=_no_diagnostics)
    out = await e.execute(
        file_path="a.py", old_string="return 2", new_string="return 3"
    )
    assert "Edited" in out
    assert target.read_bytes() == (
        b"def f():\r\n    return 1\r\n\r\ndef g():\r\n    return 3\r\n"
    )


@pytest.mark.asyncio
async def test_edit_matches_lf_old_string_in_crlf_file_and_writes_crlf(tmp_path):
    target = tmp_path / "a.py"
    target.write_bytes(b"a = 1\r\nb = 2\r\nc = 3\r\n")
    e = EditTool(str(tmp_path), diagnostics=_no_diagnostics)
    out = await e.execute(
        file_path="a.py",
        old_string="a = 1\nb = 2\n",
        new_string="a = 1\nb = 20\nb2 = 21\n",
    )
    assert "Edited" in out
    assert target.read_bytes() == b"a = 1\r\nb = 20\r\nb2 = 21\r\nc = 3\r\n"


@pytest.mark.asyncio
async def test_edit_leaves_mixed_line_endings_outside_the_edit(tmp_path):
    target = tmp_path / "a.txt"
    target.write_bytes(b"one\r\ntwo\nthree\r\n")
    e = EditTool(str(tmp_path), diagnostics=_no_diagnostics)
    out = await e.execute(file_path="a.txt", old_string="two", new_string="TWO")
    assert "Edited" in out
    assert target.read_bytes() == b"one\r\nTWO\nthree\r\n"


@pytest.mark.asyncio
async def test_edit_missing_file_is_error(tmp_path):
    e = EditTool(str(tmp_path))
    out = await e.execute(file_path="nope.py", old_string="a", new_string="b")
    assert out.startswith("Error: file not found")


@pytest.mark.asyncio
async def test_write_outside_workspace_refused(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    w = WriteTool(str(ws))
    out = await w.execute(file_path="../escape.txt", content="leak")
    assert out.startswith("Error: refusing to write outside")
    assert not (tmp_path / "escape.txt").exists()


@pytest.mark.asyncio
async def test_edit_outside_workspace_refused(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "outside.py").write_text("secret = 1\n")
    e = EditTool(str(ws))
    out = await e.execute(
        file_path="../outside.py", old_string="secret = 1", new_string="secret = 2"
    )
    assert out.startswith("Error: refusing to edit outside")
    assert (tmp_path / "outside.py").read_text() == "secret = 1\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", ("write", "edit"))
async def test_file_tools_reject_directory_link_swap_after_workspace_check(
    tmp_path, monkeypatch, tool_name
):
    workspace = tmp_path / "ws"
    inside = workspace / "rc"
    outside = tmp_path / "outside"
    inside.mkdir(parents=True)
    outside.mkdir()
    (inside / "victim.txt").write_text("before")
    (outside / "victim.txt").write_text("outside")
    probe = workspace / "probe"
    try:
        probe.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"cannot create symlink here: {exc}")
    probe.unlink()

    original_within = files._within
    swapped = False

    def swap_after_check(root, target):
        nonlocal swapped
        result = original_within(root, target)
        if result and not swapped:
            swapped = True
            inside.rename(workspace / "saved")
            inside.symlink_to(outside, target_is_directory=True)
        return result

    monkeypatch.setattr(files, "_within", swap_after_check)
    if tool_name == "write":
        result = await WriteTool(str(workspace)).execute(
            file_path="rc/new.txt", content="leak"
        )
        assert not (outside / "new.txt").exists()
    else:
        result = await EditTool(str(workspace)).execute(
            file_path="rc/victim.txt", old_string="before", new_string="after"
        )
        assert (outside / "victim.txt").read_text() == "outside"
    assert result.startswith("Error:"), result


def test_fenced_write_creates_root_and_reopens_concurrently_created_parent(
    tmp_path, monkeypatch
):
    if not (
        hasattr(os, "O_NOFOLLOW")
        and hasattr(os, "O_DIRECTORY")
        and os.open in os.supports_dir_fd
        and os.mkdir in os.supports_dir_fd
    ):
        pytest.skip("directory-relative opens are unavailable")

    workspace = tmp_path / "new_workspace"
    real_mkdir = os.mkdir
    raced = False

    def create_before_mkdir_returns(path, mode=0o777, *, dir_fd=None):
        nonlocal raced
        if path == "sub" and dir_fd is not None and not raced:
            raced = True
            real_mkdir(path, mode, dir_fd=dir_fd)
            raise FileExistsError(path)
        return real_mkdir(path, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "mkdir", create_before_mkdir_returns)
    with files._open_fenced(
        str(workspace), workspace / "sub" / "out.txt", "w", create_parents=True
    ) as output:
        output.write("safe")

    assert raced
    assert (workspace / "sub" / "out.txt").read_text() == "safe"


def test_fenced_write_rejects_link_created_during_parent_mkdir(tmp_path, monkeypatch):
    if not (
        hasattr(os, "O_NOFOLLOW")
        and hasattr(os, "O_DIRECTORY")
        and os.open in os.supports_dir_fd
        and os.mkdir in os.supports_dir_fd
        and os.symlink in os.supports_dir_fd
    ):
        pytest.skip("directory-relative symlinks are unavailable")

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    real_mkdir = os.mkdir

    def link_before_mkdir_returns(path, mode=0o777, *, dir_fd=None):
        if path == "sub" and dir_fd is not None:
            os.symlink(outside, path, dir_fd=dir_fd)
            raise FileExistsError(path)
        return real_mkdir(path, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "mkdir", link_before_mkdir_returns)
    with pytest.raises(OSError):
        files._open_fenced(
            str(workspace), workspace / "sub" / "out.txt", "w", create_parents=True
        )
    assert not (outside / "out.txt").exists()


@pytest.mark.asyncio
async def test_full_access_profile_allows_write_and_edit_outside_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    registry = default_coding_tools(
        workspace,
        execution_security_profile=ExecutionSecurityProfile.for_preset(
            ExecutionAccessPreset.FULL_ACCESS
        ),
    )

    wrote = await registry.execute(
        "write",
        {"file_path": str(outside), "content": "before\n"},
    )
    edited = await registry.execute(
        "edit",
        {
            "file_path": str(outside),
            "old_string": "before",
            "new_string": "after",
        },
    )

    assert "Wrote" in wrote
    assert "Edited" in edited
    assert outside.read_text() == "after\n"


def test_default_coding_tools_registry(tmp_path):
    reg = default_coding_tools(str(tmp_path))
    expected = {
        "read",
        "write",
        "edit",
        "apply_patch",
        "notebook_edit",
        "bash",
        "bash_output",
        "bash_kill",
        "grep",
        "glob",
        "memory",
        "skill",
        "update_plan",
        "web_fetch",
        "web_search",
    }
    assert set(reg.tool_names) == expected
    # schemas self-generate from the tool classes (single source of truth)
    defs = reg.get_definitions()
    names = {d["function"]["name"] for d in defs}
    assert names == expected
