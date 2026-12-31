"""Tests for Claude-Code-compatible custom prompt commands (``.claude/commands``)."""

from __future__ import annotations

from pathlib import Path

from cli.tui import custom_commands


def _write(root: Path, relative: str, text: str) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def test_project_commands_require_trust(tmp_path):
    project = tmp_path / "project"
    home = tmp_path / "home"
    _write(
        project,
        ".claude/commands/frontend/component.md",
        "---\ndescription: Build a component\nargument-hint: <name>\n---\nCreate $1 in the frontend.",
    )

    assert custom_commands.load_custom_commands(project, trusted=False, home=home) == {}

    trusted = custom_commands.load_custom_commands(project, trusted=True, home=home)
    command = trusted["frontend:component"]
    assert command.description == "Build a component"
    assert command.argument_hint == "<name>"
    assert "Create $1" in command.prompt
    assert command.source_path.name == "component.md"


def test_deepcode_commands_dir_also_loads_when_trusted(tmp_path):
    project = tmp_path / "project"
    home = tmp_path / "home"
    _write(project, ".deepcode/commands/deploy.md", "Ship it.")

    assert custom_commands.load_custom_commands(project, trusted=False, home=home) == {}
    trusted = custom_commands.load_custom_commands(project, trusted=True, home=home)
    assert trusted["deploy"].prompt == "Ship it."


def test_user_commands_always_load_and_win_collisions(tmp_path):
    project = tmp_path / "project"
    home = tmp_path / "home"
    _write(home, ".claude/commands/review.md", "User review body.")
    _write(project, ".claude/commands/review.md", "Project review body.")

    untrusted = custom_commands.load_custom_commands(project, trusted=False, home=home)
    assert untrusted["review"].prompt == "User review body."

    trusted = custom_commands.load_custom_commands(project, trusted=True, home=home)
    assert trusted["review"].prompt == "User review body."


def test_claude_config_dir_overrides_user_commands_root(tmp_path, monkeypatch):
    alt = tmp_path / "alt-config"
    home = tmp_path / "home"
    _write(alt, "commands/hello.md", "Hi from alternate config.")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(alt))

    commands = custom_commands.load_custom_commands(None, home=home)
    assert commands["hello"].prompt == "Hi from alternate config."


def test_empty_command_body_is_skipped(tmp_path):
    project = tmp_path / "project"
    home = tmp_path / "home"
    _write(project, ".claude/commands/empty.md", "---\ndescription: empty\n---\n\n")

    commands = custom_commands.load_custom_commands(project, trusted=True, home=home)
    assert "empty" not in commands


def test_expand_command_substitutes_arguments_and_positionals(tmp_path):
    project = tmp_path / "project"
    home = tmp_path / "home"
    _write(
        project,
        ".claude/commands/fix.md",
        "Fix $1 and $2. Context: $ARGUMENTS",
    )

    expanded = custom_commands.expand_command(
        '/fix alpha "beta gamma"', project, trusted=True, home=home
    )
    assert expanded == 'Fix alpha and beta gamma. Context: alpha "beta gamma"'


def test_expand_command_appends_arguments_when_no_placeholder(tmp_path):
    home = tmp_path / "home"
    _write(home, ".claude/commands/ask.md", "Answer this:")

    expanded = custom_commands.expand_command("/ask why?", None, home=home)
    assert expanded == "Answer this:\n\nwhy?"


def test_expand_command_returns_none_for_unknown_or_non_slash(tmp_path):
    home = tmp_path / "home"
    assert custom_commands.expand_command("not a command", None, home=home) is None
    assert custom_commands.expand_command("/missing", None, home=home) is None
    assert custom_commands.expand_command("/", None, home=home) is None


def test_expand_command_honours_trust_gate(tmp_path):
    project = tmp_path / "project"
    home = tmp_path / "home"
    _write(project, ".claude/commands/secret.md", "Reveal $1")

    assert (
        custom_commands.expand_command("/secret x", project, trusted=False, home=home)
        is None
    )
    assert (
        custom_commands.expand_command("/secret x", project, trusted=True, home=home)
        == "Reveal x"
    )


def test_expand_command_without_arguments_drops_placeholders(tmp_path):
    project = tmp_path / "project"
    home = tmp_path / "home"
    _write(project, ".claude/commands/fix.md", "Fix $1 and $ARGUMENTS")

    assert (
        custom_commands.expand_command("/fix", project, trusted=True, home=home)
        == "Fix  and "
    )
