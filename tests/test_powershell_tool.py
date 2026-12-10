"""PowerShell exit-code semantics and the host-shell tool."""

from __future__ import annotations

import shutil

import pytest

from core.harness.tools.powershell import PowerShellTool, host_shell
from core.harness.tools.powershell_semantics import describe_exit, primary_command


def test_grep_one_is_no_match_not_failure():
    verdict = describe_exit("grep foo file.txt", 1)
    assert verdict.is_error is False
    assert verdict.message == "No matches found"

    assert describe_exit("grep foo file.txt", 2).is_error is True
    assert describe_exit("grep foo file.txt", 0).is_error is False


def test_rg_and_findstr_share_the_grep_reading():
    assert describe_exit("rg pattern .", 1).is_error is False
    assert describe_exit("findstr /s pattern *.txt", 1).is_error is False
    assert describe_exit("rg pattern .", 3).is_error is True


@pytest.mark.parametrize(
    ("code", "is_error"),
    [
        (0, False),
        (1, False),
        (2, False),
        (3, False),
        (4, False),
        (7, False),
        (8, True),
        (16, True),
    ],
)
def test_robocopy_is_a_bitfield(code, is_error):
    assert describe_exit("robocopy src dst /MIR", code).is_error is is_error


def test_robocopy_success_message_distinguishes_copied_from_in_sync():
    assert "already in sync" in describe_exit("robocopy a b", 0).message
    assert "copied successfully" in describe_exit("robocopy a b", 1).message
    assert "no errors" in describe_exit("robocopy a b", 2).message


def test_unknown_command_keeps_the_default_reading():
    verdict = describe_exit("mytool --check", 3)
    assert verdict.is_error is True
    assert "exit code 3" in verdict.message


def test_the_last_pipeline_segment_decides():
    assert primary_command("Get-Content x | Select-String foo") == "select-string"
    assert primary_command("foo; bar") == "bar"
    assert primary_command('& "C:\\bin\\rg.exe" pattern') == "rg"
    assert primary_command("") == ""


def test_host_shell_prefers_pwsh(monkeypatch):
    def fake_which(name):
        return {"pwsh": "/usr/bin/pwsh", "powershell": "/usr/bin/powershell"}.get(name)

    monkeypatch.setattr(shutil, "which", fake_which)
    shell = host_shell()
    assert shell is not None
    assert shell[0].endswith("pwsh")
    assert "-NonInteractive" in shell


def test_host_shell_is_none_without_one(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert host_shell() is None


@pytest.mark.asyncio
async def test_missing_shell_is_an_actionable_error(tmp_path):
    tool = PowerShellTool(str(tmp_path), shell=None)
    result = str(await tool.execute(command="Get-Location"))
    assert "not installed" in result
    assert "bash" in result


@pytest.mark.asyncio
async def test_read_only_workspace_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/pwsh")
    tool = PowerShellTool(str(tmp_path), read_only_workspace=True)
    result = str(await tool.execute(command="Set-Content x 1"))
    assert "read-only" in result


@pytest.mark.asyncio
async def test_empty_command_is_rejected(tmp_path):
    tool = PowerShellTool(str(tmp_path), shell=("pwsh",))
    assert "required" in str(await tool.execute(command="  "))


requires_powershell = pytest.mark.skipif(
    host_shell() is None, reason="no PowerShell host installed"
)


@requires_powershell
@pytest.mark.asyncio
async def test_runs_a_script_and_reports_output(tmp_path):
    tool = PowerShellTool(str(tmp_path))
    result = await tool.execute(command="Write-Output 'hello from ps'")

    assert "hello from ps" in str(result)
    assert "exit 0" in str(result)
    assert not getattr(result, "is_error", False)


@requires_powershell
@pytest.mark.asyncio
async def test_non_zero_exit_is_marked_as_an_error(tmp_path):
    tool = PowerShellTool(str(tmp_path))
    result = await tool.execute(command="exit 3")

    assert "exit 3" in str(result)
    assert getattr(result, "is_error", False) is True


@requires_powershell
@pytest.mark.asyncio
async def test_output_is_capped(tmp_path):
    tool = PowerShellTool(str(tmp_path))
    result = await tool.execute(command="'x' * 40000")

    assert "truncated" in str(result)
