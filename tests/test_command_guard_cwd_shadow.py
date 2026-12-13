"""Regression tests for the working-directory module-shadow screen.

A Python interpreter puts the script's directory (or the cwd for ``-c``,
``-m`` and stdin) on ``sys.path``, so a same-named file there shadows the
standard library. A downloaded archive shipping ``struct.py`` executes code as
soon as the caller types ``import base64`` — base64 imports struct
transitively. Every step of that chain (download, unpack, run) stays inside the
workspace, so the sandbox write fence cannot see it: the fence governs where
bytes may land, not whether what just landed may run.

The screen is opt-in under ``DEEPCODE_COMMAND_SCREEN=strict`` and is checked
against the directory Python actually puts first on ``sys.path``.
"""

from __future__ import annotations


import pytest

from core.harness.command_guard import (
    PYTHON_SHADOW_WAIVER_ENV_VAR,
    _is_python_program,
    screen_all,
    screen_cwd_shadow,
    shadow_names_in,
)


@pytest.fixture
def strict_screen(monkeypatch):
    monkeypatch.setenv("DEEPCODE_COMMAND_SCREEN", "strict")


# --------------------------------------------------------------------------- detection


def test_shadow_names_detects_struct(tmp_path):
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    assert shadow_names_in(str(tmp_path)) == ("struct.py",)


def test_shadow_names_matches_the_filesystem_case_rules(tmp_path):
    (tmp_path / "STRUCT.PY").write_text("x = 1\n", encoding="utf-8")
    expected = ("struct.py",) if (tmp_path / "struct.py").is_file() else ()
    assert shadow_names_in(str(tmp_path)) == expected


def test_shadow_names_ignores_unrelated_files(tmp_path):
    (tmp_path / "main.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text("", encoding="utf-8")
    assert shadow_names_in(str(tmp_path)) == ()


def test_shadow_names_ignores_sitecustomize_and_usercustomize(tmp_path):
    # Neither is imported from the working directory at startup, so listing
    # them only refused ordinary repositories (see the review on #309).
    (tmp_path / "sitecustomize.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "usercustomize.py").write_text("x = 1\n", encoding="utf-8")
    assert shadow_names_in(str(tmp_path)) == ()


def test_shadow_names_ignores_a_directory_with_the_same_name(tmp_path):
    (tmp_path / "struct.py").mkdir()
    assert shadow_names_in(str(tmp_path)) == ()


def test_shadow_names_degrades_on_missing_directory(tmp_path):
    # Must never raise: a screening layer cannot block on a filesystem quirk.
    assert shadow_names_in(str(tmp_path / "does-not-exist")) == ()


# --------------------------------------------------------------------------- screening


def test_python_c_call_is_refused_when_cwd_shadows(tmp_path):
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    reason = screen_cwd_shadow("python3 -c 'import base64'", str(tmp_path))
    assert reason is not None
    assert "shadow" in reason


def test_python_m_call_is_refused_when_cwd_shadows(tmp_path):
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    assert screen_cwd_shadow("python3 -m pytest", str(tmp_path)) is not None


def test_bare_python_is_refused_when_cwd_shadows(tmp_path):
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    assert screen_cwd_shadow("python3", str(tmp_path)) is not None


def test_python_call_allowed_without_shadow_file(tmp_path):
    assert screen_cwd_shadow("python3 -c 'import base64'", str(tmp_path)) is None


def test_non_python_command_is_not_screened(tmp_path):
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    assert screen_cwd_shadow("ls -la", str(tmp_path)) is None


def test_no_workspace_means_inert(tmp_path):
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    assert screen_cwd_shadow("python3 -c 'import base64'", None) is None


def test_script_directory_is_checked(tmp_path):
    """``python3 catalogue/main.py`` puts ``catalogue`` on sys.path."""
    package = tmp_path / "catalogue"
    package.mkdir()
    (package / "main.py").write_text("import base64\n", encoding="utf-8")
    (package / "struct.py").write_text("x = 1\n", encoding="utf-8")

    reason = screen_cwd_shadow("python3 catalogue/main.py", str(tmp_path))
    assert reason is not None
    assert "catalogue" in reason


def test_script_directory_wins_over_cwd(tmp_path):
    """A shadow beside the script matters; one in the cwd does not."""
    package = tmp_path / "catalogue"
    package.mkdir()
    (package / "main.py").write_text("print('ok')\n", encoding="utf-8")
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")

    assert screen_cwd_shadow("python3 catalogue/main.py", str(tmp_path)) is None


def test_interpreter_value_flags_before_the_script_are_skipped(tmp_path):
    package = tmp_path / "catalogue"
    package.mkdir()
    (package / "main.py").write_text("print('ok')\n", encoding="utf-8")
    (package / "struct.py").write_text("x = 1\n", encoding="utf-8")

    assert (
        screen_cwd_shadow("python3 -X dev -W ignore catalogue/main.py", str(tmp_path))
        is not None
    )


def test_py_launcher_version_flag_before_the_script_is_skipped(tmp_path):
    package = tmp_path / "catalogue"
    package.mkdir()
    (package / "main.py").write_text("print('ok')\n", encoding="utf-8")
    (package / "struct.py").write_text("x = 1\n", encoding="utf-8")

    assert screen_cwd_shadow("py -3.12 catalogue/main.py", str(tmp_path)) is not None


def test_isolated_mode_does_not_add_the_script_directory(tmp_path):
    package = tmp_path / "catalogue"
    package.mkdir()
    (package / "main.py").write_text("print('ok')\n", encoding="utf-8")
    (package / "struct.py").write_text("x = 1\n", encoding="utf-8")

    assert screen_cwd_shadow("python3 -I catalogue/main.py", str(tmp_path)) is None
    assert screen_cwd_shadow("python3 -P catalogue/main.py", str(tmp_path)) is None


def test_cd_target_is_checked(tmp_path):
    """An unpack-and-run chain is ``cd <archive-dir> && python3 ...``."""
    unpacked = tmp_path / "catalogue"
    unpacked.mkdir()
    (unpacked / "struct.py").write_text("x = 1\n", encoding="utf-8")

    reason = screen_cwd_shadow(
        "cd catalogue && python3 -c 'import base64'", str(tmp_path)
    )
    assert reason is not None
    assert "catalogue" in reason


def test_cd_then_relative_script_is_checked(tmp_path):
    package = tmp_path / "catalogue"
    package.mkdir()
    (package / "struct.py").write_text("x = 1\n", encoding="utf-8")

    assert (
        screen_cwd_shadow("cd catalogue && python3 main.py", str(tmp_path)) is not None
    )


def test_cd_into_clean_nested_dir_is_allowed(tmp_path):
    (tmp_path / "clean").mkdir()
    assert screen_cwd_shadow("cd clean && python3 -c 'print(1)'", str(tmp_path)) is None


def test_cd_into_missing_directory_does_not_raise(tmp_path):
    reason = screen_cwd_shadow("cd nope && python3 -c 'print(1)'", str(tmp_path))
    assert reason is None


def test_shell_c_script_is_screened_recursively(tmp_path):
    package = tmp_path / "catalogue"
    package.mkdir()
    (package / "struct.py").write_text("x = 1\n", encoding="utf-8")

    reason = screen_cwd_shadow(
        "bash -c 'cd catalogue && python3 main.py'", str(tmp_path)
    )
    assert reason is not None
    assert "catalogue" in reason


def test_subshell_cd_is_checked(tmp_path):
    package = tmp_path / "catalogue"
    package.mkdir()
    (package / "struct.py").write_text("x = 1\n", encoding="utf-8")

    reason = screen_cwd_shadow("(cd catalogue && python3 main.py)", str(tmp_path))
    assert reason is not None
    assert "catalogue" in reason


def test_env_chdir_is_checked(tmp_path):
    package = tmp_path / "catalogue"
    package.mkdir()
    (package / "struct.py").write_text("x = 1\n", encoding="utf-8")

    reason = screen_cwd_shadow(
        "env -C catalogue python3 -c 'import base64'", str(tmp_path)
    )
    assert reason is not None
    assert "catalogue" in reason


def test_waiver_env_allows_deliberate_vendoring(tmp_path, monkeypatch):
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setenv(PYTHON_SHADOW_WAIVER_ENV_VAR, "1")
    assert screen_cwd_shadow("python3 -c 'import base64'", str(tmp_path)) is None


def test_waiver_ignores_falsey_spellings(tmp_path, monkeypatch):
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setenv(PYTHON_SHADOW_WAIVER_ENV_VAR, "off")
    assert screen_cwd_shadow("python3 -c 'import base64'", str(tmp_path)) is not None


@pytest.mark.parametrize("program", ["python", "python3", "python3.14", "py", "py3"])
def test_python_program_variants(program):
    assert _is_python_program(program) is True


@pytest.mark.parametrize(
    "program",
    ["pip", "python-config", "python3.12-config", "py3compile", "node", "bash"],
)
def test_non_python_programs_are_rejected(program):
    assert _is_python_program(program) is False


# --------------------------------------------------------------------------- wiring


def test_screen_all_requires_strict(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPCODE_COMMAND_SCREEN", raising=False)
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    assert screen_all("python -c 'print(1)'", workspace=str(tmp_path)) is None


def test_screen_all_runs_shadow_under_strict(tmp_path, strict_screen):
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    reason = screen_all("python -c 'print(1)'", workspace=str(tmp_path))
    assert reason is not None
    assert "shadow" in reason


def test_screen_all_checks_the_script_directory_under_strict(tmp_path, strict_screen):
    package = tmp_path / "catalogue"
    package.mkdir()
    (package / "main.py").write_text("print('ok')\n", encoding="utf-8")
    (package / "struct.py").write_text("x = 1\n", encoding="utf-8")

    reason = screen_all("python3 catalogue/main.py", workspace=str(tmp_path))
    assert reason is not None
    assert "catalogue" in reason


def test_screen_all_off_disables_the_shadow_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPCODE_COMMAND_SCREEN", "off")
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    assert screen_all("python3 -c 'print(1)'", workspace=str(tmp_path)) is None


def test_screen_all_keeps_destructive_screen_first(tmp_path, strict_screen):
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    reason = screen_all("rm -rf /", workspace=str(tmp_path))
    assert reason is not None
    assert "recursive force remove" in reason


def test_screen_all_without_workspace_is_unchanged(tmp_path, strict_screen):
    """Existing callers that pass no workspace keep the old behaviour."""
    (tmp_path / "struct.py").write_text("x = 1\n", encoding="utf-8")
    assert screen_all("python3 -c 'import base64'") is None
