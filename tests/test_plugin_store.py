"""Claude Code and Codex packages, and downloading them from catalogs."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import pytest

from cli import plugin_cli
from core.application.errors import ConflictError, InvalidArgumentError
from core.application.plugin_service import PluginPreview, PluginService
from core.plugins import store
from core.plugins.domain import PluginValidationError
from core.plugins.host import LocalPluginHost
from core.plugins.mcp import load_plugin_mcp
from core.plugins.registry import LocalPluginRegistry
from core.plugins.resolver import resolve_plugin
from core.skills.host import SkillCatalogHost, SkillWorkspaceRegistry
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
        "commands": ("unsupported", 1),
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
    assert [item.name for item in look.plugin.skills] == ["take-note"]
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
