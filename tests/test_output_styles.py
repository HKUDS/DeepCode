"""Output styles: discovery, selection precedence and composition."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.harness.output_styles import (
    OutputStyle,
    OutputStyleError,
    compose_system_prompt,
    load_output_styles,
    resolve_output_style,
    selected_output_style_name,
)

_STYLE = """\
---
name: {name}
description: {description}
keep-coding-instructions: {keep}
---
{prompt}
"""


def _home(tmp_path: Path, monkeypatch, settings: dict | None = None) -> Path:
    home = tmp_path / "claude"
    home.mkdir()
    if settings is not None:
        (home / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    return home


def _write_style(root: Path, name: str, *, text: str, keep: bool = False) -> None:
    directory = root / "output-styles"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{name}.md").write_text(
        _STYLE.format(
            name=name,
            description=f"{name} description",
            keep="true" if keep else "false",
            prompt=text,
        ),
        encoding="utf-8",
    )


def test_builtin_styles_are_always_available(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch)

    styles = load_output_styles(None)

    assert {"default", "explanatory", "learning"} <= set(styles)
    assert styles["default"].prompt == ""
    assert "educational" in styles["explanatory"].description.lower()


def test_user_style_is_discovered(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    _write_style(home, "Concise", text="Answer in three sentences.", keep=True)

    style = resolve_output_style(None, name="Concise")

    assert style.prompt == "Answer in three sentences."
    assert style.keep_coding_instructions is True
    assert style.description == "Concise description"


def test_project_styles_load_only_when_trusted_and_win_collisions(
    tmp_path, monkeypatch
):
    home = _home(tmp_path, monkeypatch)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _write_style(home, "Concise", text="user text")
    _write_style(workspace / ".claude", "Concise", text="project text")
    _write_style(workspace / ".claude", "Extra", text="project only")

    untrusted = load_output_styles(str(workspace), project_trusted=False)
    assert "extra" not in untrusted
    assert untrusted["concise"].prompt == "user text"

    trusted = load_output_styles(str(workspace), project_trusted=True)
    assert trusted["concise"].prompt == "project text"
    assert trusted["extra"].prompt == "project only"


def test_native_deepcode_directory_is_also_scanned(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _write_style(workspace / ".deepcode", "Native", text="native text")

    trusted = load_output_styles(str(workspace), project_trusted=True)

    assert trusted["native"].prompt == "native text"


def test_unreadable_or_empty_styles_are_skipped(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    directory = home / "output-styles"
    directory.mkdir()
    (directory / "empty.md").write_text("---\nname: Empty\n---\n\n", encoding="utf-8")
    (directory / "broken.md").write_text(
        "---\nname: [unclosed\n---\nbody", encoding="utf-8"
    )

    styles = load_output_styles(None)

    assert "empty" not in styles
    assert "broken" not in styles


def test_selection_reads_user_then_trusted_project_settings(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, {"outputStyle": "Explanatory"})
    workspace = tmp_path / "ws"
    (workspace / ".claude").mkdir(parents=True)
    (workspace / ".claude" / "settings.json").write_text(
        json.dumps({"outputStyle": "Learning"}), encoding="utf-8"
    )

    assert (
        selected_output_style_name(str(workspace), project_trusted=False)
        == "Explanatory"
    )
    assert (
        selected_output_style_name(str(workspace), project_trusted=True) == "Learning"
    )


def test_unknown_selection_raises_with_the_available_names(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, {"outputStyle": "Nope"})

    with pytest.raises(OutputStyleError) as exc:
        resolve_output_style(None)

    assert "Nope" in str(exc.value)
    assert "default" in str(exc.value)


def test_compose_appends_when_coding_instructions_are_kept():
    style = OutputStyle("x", "", "STYLE", True, "test")

    assert compose_system_prompt("BASE", style) == "BASE\n\nSTYLE"


def test_compose_prepends_but_never_drops_the_base():
    style = OutputStyle("x", "", "STYLE", False, "test")

    assert compose_system_prompt("BASE", style) == "STYLE\n\nBASE"


def test_compose_with_no_style_or_no_base_is_identity():
    empty = OutputStyle("default", "", "", True, "test")
    style = OutputStyle("x", "", "STYLE", True, "test")

    assert compose_system_prompt("BASE", empty) == "BASE"
    assert compose_system_prompt("", style) == "STYLE"
