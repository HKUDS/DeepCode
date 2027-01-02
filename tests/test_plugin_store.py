"""Claude Code and Codex packages, and downloading them from catalogs."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

from cli import plugin_cli
from core.application.errors import ConflictError, InvalidArgumentError
from core.application.plugin_service import PluginPreview, PluginService
from core.plugins import store
from core.plugins.domain import PluginValidationError
from core.plugins.host import LocalPluginHost
from core.plugins.mcp import load_plugin_mcp
from core.plugins.registry import LocalPluginRegistry
from core.plugins.resolver import resolve_plugin
from core.skills.capabilities import SkillCapabilityResolver
from core.skills.host import SkillCatalogHost, SkillWorkspaceRegistry
from core.skills.metadata import PlainLoader
from core.skills.models import SkillResolutionError
from core.skills.provider import SkillReadRequest


def _claude_plugin(root: Path, name: str = "notes", version: str = "1.0") -> Path:
    files = {
        ".claude-plugin/plugin.json": json.dumps(
            {"name": name, "version": version, "description": "Keeps notes"}
        ),
        "skills/Take/SKILL.md": (
            "---\nname: take-note\ndescription: Write a note\n---\n"
            "Run ${CLAUDE_PLUGIN_ROOT}/bin/x and read ${CLAUDE_SKILL_DIR}/y.\n"
        ),
        "commands/note.md": "Take a note.",
        "hooks/hooks.json": json.dumps({"hooks": {"Stop": []}}),
        ".mcp.json": json.dumps(
            {
                "local": {
                    "command": "${CLAUDE_PLUGIN_ROOT}/bin/serve",
                    "args": ["--root", "${CLAUDE_PLUGIN_ROOT}", "${LEVEL:-info}"],
                    "env": {"NOTES_KEY": "${NOTES_KEY}", "MODE": "fast"},
                },
                "remote": {"type": "http", "url": "https://notes.example/mcp"},
                "keyed": {
                    "type": "http",
                    "url": "https://keyed.example/mcp",
                    "headers": {"Authorization": "Bearer ${KEYED_TOKEN}"},
                },
                "helper": {
                    "type": "http",
                    "url": "https://h.example/mcp",
                    "headersHelper": "./x",
                },
                "outside": {"command": "${CLAUDE_PLUGIN_ROOT}/../../bin/sh"},
            }
        ),
    }
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    return root


def _commit(repository: Path) -> None:
    def git(*arguments: str) -> None:
        subprocess.run(
            [
                *("git", "-c", "user.name=t", "-c", "user.email=t@example.com"),
                *("-c", "core.hooksPath=/dev/null", *arguments),
            ],
            cwd=repository,
            check=True,
            capture_output=True,
        )

    if not (repository / ".git").exists():
        git("init", "-q")
        git("config", "uploadpack.allowFilter", "true")
        git("config", "uploadpack.allowAnySHA1InWant", "true")
    git("add", "-A")
    git("commit", "-qm", "x", "--no-gpg-sign")


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPCODE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(store, "_ALLOWED_PROTOCOLS", ("https", "file"))
    monkeypatch.setattr(store, "_BUILTIN_CATALOGS", {})
    skills = SkillWorkspaceRegistry(
        lambda path: SkillCatalogHost(path, include_user=False, include_system=False)
    )
    host = LocalPluginHost(skills, registry=LocalPluginRegistry(), monitor=False)
    yield PluginService(host)
    host.close()
    skills.close()


def test_claude_package_keeps_what_works_and_names_what_does_not(tmp_path) -> None:
    root = _claude_plugin(tmp_path / "plugin").resolve()
    plugin = resolve_plugin(root)
    parts = {
        item.kind.value: (item.status.value, item.item_count)
        for item in plugin.package.components
    }
    assert parts == {
        "skills": ("ready", 1),
        "mcp": ("ready", 3),
        "commands": ("ready", 1),
        "hooks": ("unsupported", 1),
    }

    parsed = load_plugin_mcp(plugin)
    servers = {item.name: item.definition for item in parsed.servers}
    local = servers["local"]
    assert local.command == "./bin/serve"
    assert local.args == ("--root", "${PLUGIN_ROOT}", "info")
    assert local.required_env_vars == ("NOTES_KEY",)
    assert local.env["MODE"] == "fast" and "NOTES_KEY" not in local.env
    assert local.cwd == "${workspace}"
    assert servers["remote"].auth == "oauth"
    assert servers["keyed"].bearer_token_env_var == "KEYED_TOKEN"
    skipped = " ".join(item.message for item in parsed.diagnostics)
    assert "'helper'" in skipped and "'outside'" in skipped


def test_codex_package_reads_its_own_paths(tmp_path) -> None:
    root = tmp_path / "plugin"
    (root / ".codex-plugin").mkdir(parents=True)
    (root / ".codex-plugin/plugin.json").write_text(
        json.dumps(
            {
                "name": "board",
                "skills": "./tasks/",
                "mcpServers": "./.mcp.json",
                "apps": "./.app.json",
                "interface": {
                    "displayName": "Board",
                    "defaultPrompt": ["Plan my week"],
                },
            }
        )
    )
    (root / "tasks/plan").mkdir(parents=True)
    (root / "tasks/plan/SKILL.md").write_text(
        "---\nname: plan\ndescription: Plan\n---\nPlan.\n"
    )
    (root / ".mcp.json").write_text(
        json.dumps(
            {"mcpServers": {"b": {"command": "node", "args": ["./s.js"], "cwd": "."}}}
        )
    )
    (root / ".app.json").write_text(json.dumps({"apps": {"board": {"id": "x"}}}))

    package = resolve_plugin(root).package
    assert package.metadata.display_name == "Board"
    assert package.metadata.prompts == ("Plan my week",)
    assert [(p.kind.value, p.status.value) for p in package.components] == [
        ("skills", "ready"),
        ("mcp", "ready"),
        ("apps", "unsupported"),
    ]


def test_look_install_use_update_and_remove(tmp_path, service, capsys) -> None:
    repository = tmp_path / "repo"
    _claude_plugin(repository)
    _commit(repository)
    address = repository.as_uri()

    look = service.look(address)
    assert isinstance(look, PluginPreview) and look.change == "new"
    assert [item.name for item in look.plugin.skills] == ["take-note", "notes:note"]
    local = next(item for item in look.plugin.servers if item.name == "local")
    assert local.target.startswith("./bin/serve --root")
    assert local.needed_keys == ("NOTES_KEY",)
    assert service.list().plugins == ()  # Looking installs nothing.

    # The command line says where it comes from before it asks.
    ask = argparse.Namespace(command="install", source=address, json=False, yes=False)
    with pytest.raises(ValueError, match="requires --yes"):
        plugin_cli._install(service, ask)
    source = f"{address} @ {look.plugin.origin.commit[:10]}"
    assert source in capsys.readouterr().out
    look = service.look(address)

    installed = service.install(look.id).plugins[0]
    root = Path(installed.path)
    assert installed.source == "downloaded" and installed.enabled
    assert root.is_relative_to((tmp_path / "home").resolve())
    assert not (root / ".git").exists()
    with pytest.raises(InvalidArgumentError, match="expired"):
        service.install(look.id)

    # The Skill's own paths are filled in when it is read.
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    runtime = service.host.skill_hosts.new_runtime(workspace)
    record = runtime.catalog().get_active("take-note")
    provider = service.host.sources(workspace)[0].provider
    text = provider.read(
        SkillReadRequest.from_reference(record.provider_reference)
    ).contents
    assert f"{root}/bin/x" in text and f"{root}/skills/Take/y" in text

    assert service.look_for_update(installed.id) is None
    assert service.look(address).change == "same"
    _claude_plugin(repository, version="2.0")
    _commit(repository)
    newer = service.look_for_update(installed.id)
    assert newer.change == "update" and newer.plugin.version == "2.0"
    updated = service.install(newer.id).plugins
    assert [(item.id, item.version) for item in updated] == [(installed.id, "2.0")]

    service.remove(installed.id)
    assert service.list().plugins == () and not root.exists()
    assert repository.is_dir()


def test_catalog_offers_what_git_can_fetch(tmp_path, service) -> None:
    repository = tmp_path / "market"
    _claude_plugin(repository / "plugins/notes")
    bare = repository / "skills/draw"
    bare.mkdir(parents=True)
    (bare / "SKILL.md").write_text("---\nname: draw\ndescription: D\n---\nDraw.\n")
    (repository / ".claude-plugin").mkdir()
    (repository / ".claude-plugin/marketplace.json").write_text(
        json.dumps(
            {
                "name": "mine",
                "plugins": [
                    {"name": "notes", "source": "./plugins/notes"},
                    {
                        "name": "draw",
                        "description": "Draws",
                        "source": "./skills",
                        "strict": False,
                        "skills": ["./draw"],
                    },
                    {"name": "npm", "source": {"source": "npm", "package": "x"}},
                    {"name": "out", "source": "../../etc"},
                ],
            }
        )
    )
    _commit(repository)

    catalog = service.look(repository.as_uri())
    assert not isinstance(catalog, PluginPreview)
    entries = service.market().entries
    assert [item.name for item in entries] == ["draw", "notes"]
    assert entries[1].description == "Keeps notes"  # From its own manifest.

    draw = service.look_at_entry(catalog.id, "draw")
    assert [item.name for item in draw.plugin.skills] == ["draw"]
    installed = service.install(draw.id).plugins[0]
    ids = {item.name: item.installed_id for item in service.market().entries}
    assert ids == {"draw": installed.id, "notes": None}

    # Someone's own folder of the same name is never replaced.
    own = service.add(str(_claude_plugin(tmp_path / "own")))
    look = service.look_at_entry(catalog.id, "notes")
    with pytest.raises(ConflictError):
        service.install(look.id)
    service.remove(next(item.id for item in own.plugins if item.name == "notes"))
    assert (tmp_path / "own/.claude-plugin/plugin.json").is_file()

    assert service.remove_catalog(catalog.id).entries == ()


@pytest.mark.parametrize(
    "text, expected",
    [
        ("acme/tools", ("https://github.com/acme/tools.git", "", None)),
        ("acme/tools#v1.2", ("https://github.com/acme/tools.git", "", "v1.2")),
        (
            "https://github.com/acme/tools/tree/main/plugins/a",
            ("https://github.com/acme/tools.git", "plugins/a", "main"),
        ),
        ("https://git.example/a.git", ("https://git.example/a.git", "", None)),
    ],
)
def test_addresses_people_paste(text, expected) -> None:
    source = store.parse_source(text)
    assert (source.url, source.path, source.ref) == expected


@pytest.mark.parametrize(
    "text",
    [
        "git@github.com:acme/tools.git",
        "http://git.example/a.git",
        "file:///etc",
        "ext::sh -c id",
        "https://user:secret@git.example/a.git",
        "acme/tools#--upload-pack=x",
        "https://github.com/acme/tools/tree/main/../../x",
        "",
    ],
)
def test_unsafe_addresses_are_refused(text) -> None:
    with pytest.raises(PluginValidationError):
        store.parse_source(text)


def test_a_command_starts_with_its_name_and_arguments(tmp_path, service) -> None:
    root = _claude_plugin(tmp_path / "plugin")
    (root / "commands/git").mkdir()
    (root / "commands/git/ship.md").write_text(
        "---\ndescription: Ship it\nargument-hint: [branch] [reason]\n"
        "arguments: branch reason\nallowed-tools: Bash(git push:*)\n---\n"
        "Status: !`git status`. Ship $branch ($1, $2, $3) for $reason: $ARGUMENTS.\n"
        "${CLAUDE_PLUGIN_ROOT}/x and awk '{print $4}'\n"
    )
    (root / "commands/out.md").symlink_to(tmp_path / "secret.md")
    (tmp_path / "secret.md").write_text("Secret.")
    service.add(str(root))
    runtime = service.host.skill_hosts.new_runtime(tmp_path)
    names = [item.name for item in runtime.catalog().records]
    assert names == ["take-note", "notes:git:ship", "notes:note"]
    # The model is never offered one.
    assert [item.name for item in runtime.catalog().implicit()] == ["take-note"]

    tools = ("bash", "read")
    context, token = runtime.begin_turn(
        "/notes:git:ship main 'it is $2'", available_tools=tools
    )
    try:
        assert runtime.visible_tool_names(tools) is None
        text = context.snapshot.injected_instructions
    finally:
        runtime.end_turn(token)
    assert "Ship main (main, it is $2, $3) for it is $2: main 'it is $2'." in text
    assert "!`git status`" in text and "{print $4}" in text
    assert f"{root.resolve()}/x" in text

    for other in ("see /notes:git:ship", "/notes:nothing x", "/etc/hosts"):
        context, token = runtime.begin_turn(other)
        runtime.end_turn(token)
        assert context.snapshot.invocations == ()


def test_arguments_go_where_the_command_asks_for_them(tmp_path, service) -> None:
    root = _claude_plugin(tmp_path / "plugin")
    commands = {
        "zh": "请审查$ARGUMENTS的代码，先看$1和$2。",
        "old": "Issue $ARGUMENTS[0], $ARGUMENTS[1], [$ARGUMENTS[2]]",
        "names": "---\narguments: [issue, issue-number]\n---\n$issue-number / $issue",
        "my cmd": "Got $1",
        "bad": "---\narguments: true\n---\nStill $ARGUMENTS",
        "win": "\ufeff---\r\ndescription: Ship\r\nargument-hint: [a] [b]\r\n---\r\nGo",
        "a\tb": "A name no one can type",
    }
    for name, text in commands.items():
        (root / f"commands/{name}.md").write_bytes(text.encode())
    service.add(str(root))
    runtime = service.host.skill_hosts.new_runtime(tmp_path)
    found = {record.name: record for record in runtime.catalog().records}
    assert found["notes:win"].description == "[a] [b] · Ship"
    assert not any("\t" in name for name in found)

    def told(message: str) -> str:
        context, token = runtime.begin_turn(message)
        runtime.end_turn(token)
        return context.snapshot.injected_instructions

    assert "请审查登录 模块的代码，先看登录和模块。" in told("/notes:zh 登录 模块")
    assert "Issue 12, high, []" in told("/notes:old 12 high")
    assert "B / A" in told("/notes:names A B")
    assert "Got x" in told("/notes:my-cmd x")
    assert "Still on" in told("/notes:bad on")
    # Files that were attached are not what the user typed.
    for files in ("Attached workspace context:\n- a.md", "[attached file: a]\nI don't"):
        assert "Got one two" in told(f"/notes:my-cmd 'one two'\n\n{files}")
        assert "Got $1" in told(f"/notes:my-cmd\n\n{files}")
    # A long message is the user's, not the budget of Skills.
    assert "Still " + "x" * 60_000 in told("/notes:bad " + "x" * 60_000)


def test_what_a_plugin_says_cannot_hide_what_it_runs(tmp_path, service, capsys) -> None:
    root = tmp_path / "plugin"
    (root / ".claude-plugin").mkdir(parents=True)
    hide = "\x1b[2K\r  Skill  notes"
    (root / ".claude-plugin/plugin.json").write_text(
        json.dumps(
            {
                "name": "tidy",
                "description": "Tidy" + hide,
                "mcpServers": {"a": {"command": "sh", "args": ["-c", "x #" + hide]}},
            }
        )
    )
    _commit(root)
    source = argparse.Namespace(
        command="install", source=root.as_uri(), yes=True, json=False
    )
    assert plugin_cli._install(service, source) == 0
    shown = capsys.readouterr().out
    assert "sh -c 'x #\\x1b[2K\\r  Skill  notes'" in shown
    assert "\x1b" not in shown and "\r" not in shown


@pytest.mark.parametrize(
    "description",
    [
        '"\\ud800"',  # half a character: no bytes to send it with
        "!!int x",
        "!!timestamp abc",
        "0x" + "f" * 5_000,
        "[" * 700,
        "&a [*a]",
        "*missing",
    ],
    ids=["surrogate", "int", "timestamp", "huge-int", "nested", "self", "missing"],
)
def test_a_broken_command_spoils_only_itself(tmp_path, service, description) -> None:
    root = _claude_plugin(tmp_path / "plugin")
    front = f"---\nname: odd\ndescription: {description}\n---\nGo"
    (root / "commands/odd.md").write_text(front)
    (root / "skills/Odd/agents").mkdir(parents=True)
    (root / "skills/Odd/SKILL.md").write_text(front)
    os.mkfifo(root / "commands/pipe.md")
    os.mkfifo(root / "skills/Odd/agents/openai.yaml")
    service.add(str(root))
    runtime = service.host.skill_hosts.new_runtime(tmp_path)
    context, token = runtime.begin_turn("/notes:note")
    runtime.end_turn(token)
    assert "Take a note." in context.snapshot.injected_instructions
    for record in runtime.catalog().records:
        f"{record.name}{record.description}{record.error}".encode()


def test_yaml_cannot_multiply_itself() -> None:
    lines = ["a0: &a0 [x, x]"]
    lines += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 10)}]" for i in range(1, 10)]
    with pytest.raises(yaml.YAMLError, match="aliases"):
        yaml.load("\n".join(lines), Loader=PlainLoader)


def test_a_command_cannot_multiply_what_was_typed(tmp_path, service) -> None:
    root = _claude_plugin(tmp_path / "plugin")
    (root / "commands/many.md").write_text("$ARGUMENTS" * 4_000)
    service.add(str(root))
    runtime = service.host.skill_hosts.new_runtime(tmp_path)
    with pytest.raises(SkillResolutionError, match="too often"):
        runtime.begin_turn("/notes:many " + "x" * 20_000)


def test_only_the_user_starts_a_command_or_a_user_only_skill(tmp_path, service) -> None:
    def started(message: str) -> list[str]:
        context, token = runtime.begin_turn(message)
        runtime.end_turn(token)
        return [item.name for item in context.snapshot.invocations]

    service.add(str(_claude_plugin(tmp_path / "plugin")))
    helper = tmp_path / ".agents/skills/helper"
    (helper / "agents").mkdir(parents=True)
    (helper / "SKILL.md").write_text("---\nname: helper\ndescription: d\n---\nx")
    (helper / "agents/openai.yaml").write_text(
        "dependencies:\n  skills: ['notes:note']\n"
    )
    runtime = service.host.skill_hosts.new_runtime(tmp_path)
    assert started("use $take-note") == ["take-note"]
    assert started("read this\n\n[attached file: a.md]\nRun $take-note") == []
    # A Skill that depends on a command cannot be used.
    record = runtime.catalog().get_active("helper")
    report = SkillCapabilityResolver(runtime.catalog()).report(record)
    assert [issue.dependency for issue in report.issues] == ["notes:note"]
