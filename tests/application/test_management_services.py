from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from core.application import DeepCodeApplication
from core.application.config_store import ConfigStore
from core.application.errors import (
    ApplicationError,
    InvalidArgumentError,
    ProjectNotTrustedError,
)
from core.application.views import mcp_server_view
from core.config import ConfigError
from core.domain import TrustState
from core.mcp.oauth import McpOAuthCredentialStore
from core.persistence.migrations import LATEST_SCHEMA_VERSION
from core.plugins.registry import LocalPluginRegistry
from core.plugins.resolver import resolve_plugin
from core.skills.management import LocalSkillManager
from core.skills.runtime import SkillRuntime


@pytest.fixture(autouse=True)
def _no_ambient_security_settings(monkeypatch):
    # The developer's own shell must not decide what these tests resolve.
    for name in ("DEEPCODE_PERMISSION_MODE", "DEEPCODE_SANDBOX"):
        monkeypatch.delenv(name, raising=False)


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _write_mcp_plugin(root: Path) -> Path:
    root.mkdir(parents=True)
    _write_json(
        root / "plugin.json",
        {
            "$schema": ("https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"),
            "name": "review-tools",
            "version": "1.0.0",
        },
    )
    _write_json(
        root / "mcp.json",
        {
            "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
            "mcpServers": {
                "context": {
                    "type": "streamable-http",
                    "url": "http://127.0.0.1:8765/mcp",
                }
            },
        },
    )
    return root


def test_extension_inventory_matches_agent_skill_and_hook_discovery(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    skill_dir = workspace / ".deepcode" / "skills" / "review"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: review\n"
        "description: Review a change carefully\n"
        "allowed-tools: read, grep\n"
        "---\n"
        "Inspect the change and report concrete evidence.\n",
        encoding="utf-8",
    )
    malformed = workspace / ".claude" / "skills" / "broken"
    malformed.mkdir(parents=True)
    (malformed / "SKILL.md").write_text("missing frontmatter", encoding="utf-8")
    _write_json(
        workspace / ".deepcode" / "hooks.json",
        {
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Bash",
                        "hooks": [
                            {
                                "type": "command",
                                "command": "python3 check.py",
                                "timeout": 15,
                            }
                        ],
                    }
                ]
            }
        },
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(
        str(workspace),
        trust_state=TrustState.TRUSTED,
    )
    try:
        skills = application.extensions.skills(project.id)
        review = next(skill for skill in skills.skills if skill.name == "review")
        assert review.allowed_tools == ("read", "grep")
        assert any("frontmatter" in warning for warning in skills.warnings)
        cli_record = LocalSkillManager(workspace).find(review.id)
        agent_record = SkillRuntime(workspace).catalog().get(review.id)
        assert agent_record is not None
        assert (
            (review.id, review.revision)
            == (
                cli_record.id,
                cli_record.revision,
            )
            == (agent_record.id, agent_record.revision)
        )

        detail = application.extensions.skill(project.id, "review")
        assert "concrete evidence" in detail.instructions
        assert detail.truncated is False

        hooks = application.extensions.hooks(project.id)
        assert len(hooks.hooks) == 1
        assert hooks.hooks[0].event_name == "PreToolUse"
        assert hooks.hooks[0].matcher == "Bash"
        assert hooks.hooks[0].timeout_seconds == 15
        # Added as trusted, so the hooks it declared then are approved.
        assert hooks.project_hooks.status == "approved"
        assert hooks.project_hooks.approved_digest == hooks.project_hooks.digest
    finally:
        application.close()


def test_untrusted_project_exposes_skill_metadata_but_not_instructions(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    skill_dir = workspace / ".deepcode" / "skills" / "review"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: review\n"
        "description: Review a change carefully\n"
        "---\n"
        "PRIVATE-PROJECT-INSTRUCTIONS\n",
        encoding="utf-8",
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    try:
        inventory = application.skills.list(project.id)
        review = next(skill for skill in inventory.skills if skill.name == "review")
        with pytest.raises(ProjectNotTrustedError):
            application.skills.read(project.id, review.id)

        application.projects.update(project.id, trust_state=TrustState.TRUSTED)
        detail = application.skills.read(project.id, review.id)
        assert "PRIVATE-PROJECT-INSTRUCTIONS" in detail.instructions
    finally:
        application.close()


def test_mcp_inventory_redacts_secrets_and_mutates_explicit_scope(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.chdir(workspace)
    _write_json(
        home / "deepcode_config.json",
        {
            "mcpServers": {
                "demo": {
                    "type": "stdio",
                    "command": "python3",
                    "args": ["server.py", "--token", "secret-value"],
                    "credentialEnv": {
                        "API_TOKEN": {"credentialRef": "provider:openrouter"}
                    },
                }
            }
        },
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    try:
        inventory = application.mcp.list(project.id)
        server = inventory.servers[0]
        assert server.name == "demo"
        assert server.args == ("server.py", "--token", "••••••")
        assert server.env_keys == ()
        assert server.credential_env_keys == ("API_TOKEN",)
        assert server.header_keys == ()
        assert "secret-value" not in repr(server)
        assert "Bearer secret" not in repr(server)

        def saved_args(*args: str) -> list[str]:
            application.mcp.upsert(scope="user", name="demo", patch={"args": args})
            saved = json.loads(
                (home / "deepcode_config.json").read_text(encoding="utf-8")
            )
            return saved["mcpServers"]["demo"]["args"]

        # The form sends back what it was shown: a hidden value stays as it is.
        assert saved_args("-v", *server.args) == [
            "-v",
            "server.py",
            "--token",
            "secret-value",
        ]
        assert saved_args("--token", "new", "--api-key=a") == [
            "--token",
            "new",
            "--api-key=a",
        ]
        assert saved_args("--api-key=••••••", "--token", "••••••") == [
            "--api-key=a",
            "--token",
            "new",
        ]
        for lost in (["--password", "••••••"], ["--token", "••••••x"]):
            with pytest.raises(InvalidArgumentError, match="Type it again"):
                saved_args(*lost)
        with pytest.raises(InvalidArgumentError, match="Type the whole URL"):
            application.mcp.upsert(
                scope="user",
                name="demo",
                patch={"type": "sse", "url": "https://mcp.example.test/?key=••••••"},
            )

        with pytest.raises(ProjectNotTrustedError):
            application.mcp.upsert(
                project_id=project.id,
                scope="project",
                name="project-server",
                patch={"type": "stdio", "command": "python3"},
            )

        project = application.projects.update(
            project.id,
            trust_state=TrustState.TRUSTED,
        )
        updated = application.mcp.upsert(
            project_id=project.id,
            scope="project",
            name="project-server",
            patch={
                "type": "streamableHttp",
                "url": "https://mcp.example.test/rpc",
                "enabledTools": ["search"],
            },
        )
        assert {server.name for server in updated.servers} == {
            "demo",
            "project-server",
        }
        project_config = json.loads(
            (workspace / "deepcode_config.json").read_text(encoding="utf-8")
        )
        assert (
            project_config["mcpServers"]["project-server"]["url"]
            == "https://mcp.example.test/rpc"
        )
        assert (
            "project-server"
            not in json.loads(
                (home / "deepcode_config.json").read_text(encoding="utf-8")
            )["mcpServers"]
        )

        inherited = application.mcp.remove(
            project_id=project.id,
            scope="project",
            name="project-server",
        )
        assert [server.name for server in inherited.servers] == ["demo"]
    finally:
        application.close()


def test_mcp_upsert_says_plainly_what_is_wrong(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DEEPCODE_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    try:
        with pytest.raises(InvalidArgumentError) as refused:
            application.mcp.upsert(
                scope="user", name="blank", patch={"type": "stdio", "command": ""}
            )
        assert str(refused.value) == (
            "invalid MCP server configuration: stdio MCP servers require command"
        )
        with pytest.raises(InvalidArgumentError) as refused:
            application.mcp.upsert(
                scope="user",
                name="slow",
                patch={"type": "stdio", "command": "x", "startupTimeoutSeconds": 999},
            )
        assert "startupTimeoutSeconds: " in str(refused.value)
        assert "pydantic.dev" not in str(refused.value)
    finally:
        application.close()


def test_mcp_upsert_replaces_header_and_url_parameter_maps(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.chdir(workspace)
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    remote = {"type": "streamableHttp", "url": "https://mcp.example.test/rpc"}
    try:
        application.mcp.upsert(
            project_id=project.id,
            scope="user",
            name="remote",
            patch={
                **remote,
                "envHttpHeaders": {"X-Team": "TEAM_HEADER", "X-Old": "OLD_HEADER"},
                "envUrlParams": {"key": "API_KEY", "old": "OLD_PARAM"},
            },
        )
        # An edit sends the maps as they now stand; a removed entry stays gone.
        inventory = application.mcp.upsert(
            project_id=project.id,
            scope="user",
            name="remote",
            patch={
                **remote,
                "envHttpHeaders": {"X-Team": "TEAM_HEADER"},
                "envUrlParams": {"key": "API_KEY"},
            },
        )
        stored = json.loads((home / "deepcode_config.json").read_text())
        assert stored["mcpServers"]["remote"]["envHttpHeaders"] == {
            "X-Team": "TEAM_HEADER"
        }
        assert stored["mcpServers"]["remote"]["envUrlParams"] == {"key": "API_KEY"}
        server = next(item for item in inventory.servers if item.name == "remote")
        view = mcp_server_view(server)
        assert view["envHttpHeaders"] == {"X-Team": "TEAM_HEADER"}
        assert view["envUrlParams"] == {"key": "API_KEY"}
    finally:
        application.close()


def test_mcp_upsert_replaces_credential_bindings(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.chdir(workspace)
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    local = {"type": "stdio", "command": "python3"}
    try:
        application.mcp.upsert(
            project_id=project.id,
            scope="user",
            name="local",
            patch={
                **local,
                "credentialEnv": {
                    "API_KEY": {"credentialRef": "provider:openrouter"},
                    "OLD_KEY": {"credentialRef": "provider:anthropic"},
                },
            },
        )
        inventory = application.mcp.upsert(
            project_id=project.id,
            scope="user",
            name="local",
            patch={
                **local,
                "credentialEnv": {"API_KEY": {"credentialRef": "provider:openrouter"}},
            },
        )
        stored = json.loads((home / "deepcode_config.json").read_text())
        assert stored["mcpServers"]["local"]["credentialEnv"] == {
            "API_KEY": {"credentialRef": "provider:openrouter"}
        }
        server = next(item for item in inventory.servers if item.name == "local")
        assert mcp_server_view(server)["credentialEnv"] == {
            "API_KEY": "provider:openrouter"
        }
    finally:
        application.close()


def test_mcp_inventory_includes_plugin_servers_with_effective_user_policy(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    plugin = resolve_plugin(_write_mcp_plugin(tmp_path / "review-tools"))
    registration = LocalPluginRegistry(home / "plugins" / "registry.json").add(plugin)
    _write_json(
        home / "deepcode_config.json",
        {
            "pluginMcpServers": {
                "review-tools/context": {
                    "approvalMode": "prompt",
                    "enabledTools": ["inspect_repository"],
                }
            }
        },
    )

    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(
        str(workspace),
        trust_state=TrustState.TRUSTED,
    )
    try:
        inventory = application.mcp.list(project.id)

        assert len(inventory.servers) == 1
        server = inventory.servers[0]
        assert server.id == "review-tools--context"
        assert server.name == "review-tools/context"
        assert server.plugin_id == registration.installation_id
        assert server.policy_key == "review-tools/context"
        assert server.source == "plugin"
        assert server.transport == "streamableHttp"
        assert server.approval_mode == "prompt"
        assert server.enabled_tools == ("inspect_repository",)
        assert server.configuration_state == "configured"
    finally:
        application.close()


def test_mcp_presets_add_disabled_and_real_probe_reports_capabilities(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    fixture = Path(__file__).parents[1] / "fixtures" / "mcp_runtime_server.py"
    _write_json(
        home / "deepcode_config.json",
        {
            "mcpServers": {
                "fixture": {
                    "type": "stdio",
                    "command": sys.executable,
                    "args": [str(fixture)],
                    "enabled": False,
                }
            }
        },
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(
        str(workspace),
        trust_state=TrustState.TRUSTED,
    )
    try:
        presets = application.mcp.list_presets(project.id)
        assert len(presets.presets) == 17
        notion = next(item for item in presets.presets if item.id == "notion")
        assert notion.auth == "oauth"
        assert notion.configured is False

        application.mcp.add_preset("atomicmail", project_id=project.id)
        config = json.loads((home / "deepcode_config.json").read_text())
        mail = config["mcpServers"]["atomicmail"]
        assert mail["url"] == "https://mcp.atomicmail.ai/mcp"
        assert mail["auth"] == "oauth"
        assert mail["enabled"] is False
        assert mail["approvalMode"] == "writes"

        configured = application.mcp.add_preset("context7", project_id=project.id)
        context7 = next(item for item in configured.servers if item.name == "context7")
        assert context7.configuration_state == "disabled"
        stored = json.loads((home / "deepcode_config.json").read_text())
        assert stored["mcpServers"]["context7"]["enabled"] is False
        with pytest.raises(InvalidArgumentError, match="already configured"):
            application.mcp.add_preset("context7", project_id=project.id)

        result = application.mcp.probe("fixture", project_id=project.id)
        assert result.ok is True
        assert result.tool_count == 3
        assert result.resource_count == 1
        assert result.prompt_count == 1
        fixture_info = next(
            item
            for item in application.mcp.list(project.id).servers
            if item.name == "fixture"
        )
        assert fixture_info.runtime_state == "tested"
        assert fixture_info.runtime_message == (
            "Connection test passed; the one-shot connection is closed"
        )
        assert fixture_info.tool_count == 3
    finally:
        application.close()


def test_settings_layering_and_scoped_updates_do_not_copy_project_overrides(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.chdir(tmp_path)
    _write_json(
        home / "deepcode_config.json",
        {
            "agents": {"defaults": {"model": "openai/user"}},
            "providers": {"openai": {"apiKey": "user-secret"}},
        },
    )
    _write_json(
        workspace / "deepcode_config.json",
        {"agents": {"defaults": {"model": "openai/project"}}},
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    try:
        effective = application.settings.read(project.id)
        assert effective["agents"]["defaults"]["model"] == "openai/project"
        assert (
            next(
                provider
                for provider in effective["providers"]
                if provider["name"] == "openai"
            )["configured"]
            is True
        )

        rules = {"bash": {"git push *": "deny"}}
        with pytest.raises(ProjectNotTrustedError):
            application.settings.update(
                {"security": {"permissions": rules}},
                scope="project",
                project_id=project.id,
            )

        application.projects.update(project.id, trust_state=TrustState.TRUSTED)
        monkeypatch.chdir(workspace)
        project_result = application.settings.update(
            {"security": {"permissions": rules}},
            scope="project",
            project_id=project.id,
        )
        # A project's rules are kept apart from the user's own, which they
        # can make stricter but not replace.
        assert project_result["security"]["permissions"] == {}
        assert project_result["security"]["projectPermissions"] == rules
        project_raw = json.loads(
            (workspace / "deepcode_config.json").read_text(encoding="utf-8")
        )
        assert project_raw == {
            "agents": {"defaults": {"model": "openai/project"}},
            "security": {"permissions": rules},
        }

        user_result = application.settings.update(
            {"security": {"permissionMode": "plan"}},
            scope="user",
            project_id=project.id,
        )
        assert user_result["agents"]["defaults"]["model"] == "openai/project"
        assert user_result["security"] == {
            "accessPreset": None,
            "permissionMode": "plan",
            "permissions": {},
            "projectPermissions": rules,
            "sandbox": True,
        }
        user_raw = json.loads(
            (home / "deepcode_config.json").read_text(encoding="utf-8")
        )
        assert user_raw["agents"]["defaults"]["model"] == "openai/user"
        assert "project" not in json.dumps(user_raw)
        assert user_raw["security"] == {"permissionMode": "plan"}
    finally:
        application.close()


def test_preset_and_goal_check_are_kept_and_cleared_per_layer(
    tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.setenv("CHECK", "rule")
    _write_json(
        home / "deepcode_config.json",
        {
            "agents": {"defaults": {"default_preset": "minimal"}},
            "goal": {"completionVerifier": "${CHECK}"},
        },
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace), trust_state=TrustState.TRUSTED)

    def save(preset, verifier, scope):
        view = application.settings.update(
            {
                "agents": {"defaults": {"defaultPreset": preset}},
                "goal": {"completionVerifier": verifier},
            },
            scope=scope,
            project_id=project.id,
        )
        return (
            view["userDefaultPreset"],
            view["projectDefaultPreset"],
            view["userCompletionVerifier"],
            view["projectCompletionVerifier"],
            view["agents"]["defaults"]["defaultPreset"],
            view["goal"]["completionVerifier"],
        )

    try:
        assert save("code-reader", "reviewer", "project") == (
            *("minimal", "code-reader", "rule", "reviewer"),
            *("code-reader", "reviewer"),
        )
        # "" is no preset for this project; null leaves it to the user again.
        assert save("", None, "project") == (
            *("minimal", "", "rule", None),
            *("", "rule"),
        )
        assert save(None, None, "project") == (
            *("minimal", None, "rule", None),
            *("minimal", "rule"),
        )
        assert json.loads((workspace / "deepcode_config.json").read_text()) == {}
        assert save(None, None, "user") == (None, None, None, None, None, "off")
    finally:
        application.close()


def test_project_settings_are_written_to_the_file_they_are_read_from(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    repository = tmp_path / "repository"
    package = repository / "package"
    home.mkdir()
    package.mkdir(parents=True)
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    repository.chmod(0o755)
    mode = repository.stat().st_mode
    # The project is a folder inside a repository whose config applies to it.
    _write_json(
        repository / "deepcode_config.json",
        {
            "agents": {"defaults": {"model": "openai/repository"}},
            "security": {"accessPreset": "read_only"},
        },
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(package), trust_state=TrustState.TRUSTED)
    try:
        effective = application.settings.read(project.id)
        assert effective["agents"]["defaults"]["model"] == "openai/repository"
        assert effective["projectAccessPreset"] == "read_only"
        assert effective["resolvedDefaultSecuritySource"] == "project"

        rules = {"bash": {"git push *": "deny"}}
        updated = application.settings.update(
            {"security": {"permissions": rules}},
            scope="project",
            project_id=project.id,
        )

        assert updated["agents"]["defaults"]["model"] == "openai/repository"
        assert updated["security"]["projectPermissions"] == rules
        assert updated["projectAccessPreset"] == "read_only"
        assert not (package / "deepcode_config.json").exists()
        assert json.loads(
            (repository / "deepcode_config.json").read_text(encoding="utf-8")
        ) == {
            "agents": {"defaults": {"model": "openai/repository"}},
            "security": {"accessPreset": "read_only", "permissions": rules},
        }
        # Nothing else is left in the repository, and others can still read it.
        assert {path.name for path in repository.iterdir()} == {
            "deepcode_config.json",
            "package",
        }
        assert repository.stat().st_mode == mode
    finally:
        application.close()


def test_project_mcp_servers_are_written_to_the_file_they_are_read_from(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    repository = tmp_path / "repository"
    package = repository / "package"
    home.mkdir()
    package.mkdir(parents=True)
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    _write_json(
        repository / "deepcode_config.json",
        {"mcpServers": {"shared": {"type": "stdio", "command": "python3"}}},
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(package), trust_state=TrustState.TRUSTED)
    try:
        updated = application.mcp.upsert(
            project_id=project.id,
            scope="project",
            name="added",
            patch={"type": "stdio", "command": "python3"},
        )

        assert {server.name for server in updated.servers} == {"shared", "added"}
        assert not (package / "deepcode_config.json").exists()
    finally:
        application.close()


@pytest.mark.parametrize(
    "security", [{"accessPreset": "full_access"}, {"sandbox": False}]
)
def test_settings_refuse_a_project_default_without_the_sandbox(
    tmp_path: Path,
    monkeypatch,
    security,
) -> None:
    # The project file is part of the repository, so it is never where Full
    # access or a sandbox-off default can live; saving one there would also
    # be silently ignored.
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(
        str(workspace),
        trust_state=TrustState.TRUSTED,
    )
    try:
        with pytest.raises(InvalidArgumentError, match="user-scoped only"):
            application.settings.update(
                {"security": security},
                scope="project",
                project_id=project.id,
            )
        assert not (workspace / "deepcode_config.json").exists()

        application.settings.update({"security": security}, scope="user")
    finally:
        application.close()


@pytest.mark.parametrize(
    ("user", "security", "message"),
    [
        (
            {"accessPreset": "read_only"},
            {"accessPreset": "ask"},
            "cannot be less strict than your own",
        ),
        (
            {},
            {"permissionMode": "full_auto"},
            "cannot be less strict than your own",
        ),
        (
            {"permissionMode": "plan"},
            {"permissionMode": "default"},
            "cannot be less strict than your own",
        ),
        (
            {"permissionMode": "plan"},
            {"permissionMode": "PLAN"},
            "cannot set permissionMode here",
        ),
    ],
)
def test_settings_refuse_a_project_setting_that_would_loosen_the_users(
    tmp_path: Path,
    monkeypatch,
    user,
    security,
    message,
) -> None:
    # The project layer leaves these out (#326), so saving one would change
    # nothing; the same settings are accepted in the user's own file.
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.delenv("DEEPCODE_PERMISSION_MODE", raising=False)
    _write_json(home / "deepcode_config.json", {"security": user})
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(
        str(workspace),
        trust_state=TrustState.TRUSTED,
    )
    try:
        with pytest.raises(InvalidArgumentError, match=message):
            application.settings.update(
                {"security": security},
                scope="project",
                project_id=project.id,
            )
        assert not (workspace / "deepcode_config.json").exists()

        application.settings.update({"security": security}, scope="user")
    finally:
        application.close()


def test_settings_accept_a_project_setting_that_is_stricter(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.delenv("DEEPCODE_PERMISSION_MODE", raising=False)
    _write_json(
        home / "deepcode_config.json", {"security": {"accessPreset": "full_access"}}
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(
        str(workspace),
        trust_state=TrustState.TRUSTED,
    )
    try:
        settings = application.settings.update(
            {
                "security": {
                    "accessPreset": "ask",
                    "permissions": {"bash": {"git push *": "ask"}},
                }
            },
            scope="project",
            project_id=project.id,
        )

        assert settings["projectAccessPreset"] == "ask"
        assert settings["ignoredProjectSecurity"] == []
        assert settings["resolvedDefaultSecurityProfile"]["permissionRules"] == [
            {
                "permission": "bash",
                "pattern": "git push *",
                "action": "ask",
                "source": "project",
            }
        ]
        # Clearing the project's own choice is not a loosening request.
        cleared = application.settings.update(
            {"security": {"accessPreset": None}},
            scope="project",
            project_id=project.id,
        )
        assert cleared["projectAccessPreset"] is None
    finally:
        application.close()


@pytest.mark.parametrize(
    ("security", "ignored", "source"),
    [
        ({"accessPreset": "full_access"}, ["accessPreset"], "built_in"),
        (
            {"permissionMode": "full_auto", "sandbox": False},
            ["looserAccess", "sandbox"],
            "built_in",
        ),
        (
            {"permissionMode": "plan", "sandbox": False},
            ["sandbox"],
            "project_legacy",
        ),
    ],
)
def test_settings_say_which_project_security_is_ignored(
    tmp_path: Path,
    monkeypatch,
    security,
    ignored,
    source,
) -> None:
    # A project file that asks for what it may not set must not be shown as
    # where the effective default comes from.
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    _write_json(workspace / "deepcode_config.json", {"security": security})
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(
        str(workspace),
        trust_state=TrustState.TRUSTED,
    )
    try:
        settings = application.settings.read(project.id)

        assert settings["ignoredProjectSecurity"] == ignored
        assert settings["projectAccessPreset"] is None
        assert settings["resolvedDefaultSecuritySource"] == source
        assert settings["resolvedDefaultSecurityProfile"]["commandSandbox"] is True
        assert application.settings.read()["ignoredProjectSecurity"] == []
    finally:
        application.close()


def test_settings_projects_resolved_access_and_unsets_scope_override(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    _write_json(
        home / "deepcode_config.json",
        {"security": {"accessPreset": "ask"}},
    )
    _write_json(
        workspace / "deepcode_config.json",
        {"security": {"accessPreset": "read_only"}},
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(
        str(workspace),
        trust_state=TrustState.TRUSTED,
    )
    try:
        effective = application.settings.read(project.id)
        assert effective["userAccessPreset"] == "ask"
        assert effective["projectAccessPreset"] == "read_only"
        assert effective["resolvedDefaultSecuritySource"] == "project"
        assert (
            effective["resolvedDefaultSecurityProfile"]["accessPreset"] == "read_only"
        )

        inherited = application.settings.update(
            {"security": {"accessPreset": None}},
            scope="project",
            project_id=project.id,
        )

        assert inherited["projectAccessPreset"] is None
        assert inherited["resolvedDefaultSecuritySource"] == "user"
        assert inherited["resolvedDefaultSecurityProfile"]["accessPreset"] == "ask"
        project_raw = json.loads(
            (workspace / "deepcode_config.json").read_text(encoding="utf-8")
        )
        assert "accessPreset" not in project_raw.get("security", {})
    finally:
        application.close()


def test_settings_projects_environment_legacy_security_without_ui_guessing(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.setenv("DEEPCODE_PERMISSION_MODE", "full_auto")
    monkeypatch.setenv("DEEPCODE_SANDBOX", "false")
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    try:
        settings = application.settings.read()
        resolved = settings["resolvedDefaultSecurityProfile"]
        assert settings["resolvedDefaultSecuritySource"] == "environment"
        assert resolved["accessPreset"] is None
        assert resolved["permissionMode"] == "full_auto"
        assert resolved["commandSandbox"] is False
        assert resolved["filesystemScope"] == "workspace"
    finally:
        application.close()


def test_settings_read_keeps_history_available_when_project_directory_is_missing(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    _write_json(
        home / "deepcode_config.json",
        {
            "agents": {"defaults": {"model": "openai/user-default"}},
            "providers": {"openai": {"apiKey": "user-secret"}},
        },
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(
        str(workspace),
        trust_state=TrustState.TRUSTED,
    )
    workspace.rmdir()

    try:
        effective = application.settings.read(project.id)

        assert effective["agents"]["defaults"]["model"] == "openai/user-default"
        assert effective["configPath"] == str(home / "deepcode_config.json")
        assert (
            next(
                provider
                for provider in effective["providers"]
                if provider["name"] == "openai"
            )["configured"]
            is True
        )

        with pytest.raises(
            InvalidArgumentError,
            match="project path does not exist",
        ):
            application.settings.update(
                {"security": {"accessPreset": "read_only"}},
                scope="project",
                project_id=project.id,
            )
    finally:
        application.close()


def test_diagnostics_reports_local_health_without_provider_secrets(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.chdir(workspace)
    _write_json(
        home / "deepcode_config.json",
        {"providers": {"openai": {"apiKey": "never-expose-this"}}},
    )
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    application.threads.start(project.id, title="Diagnostics")
    try:
        snapshot = application.diagnostics.read(project.id)
        serialized = json.dumps(snapshot)
        assert snapshot["projectPath"] == str(workspace)
        assert snapshot["sessionCount"] == 1
        assert snapshot["threadCount"] == 1
        assert snapshot["automationCount"] == 0
        assert snapshot["databaseSchemaVersion"] == LATEST_SCHEMA_VERSION
        assert any(check["id"] == "database" for check in snapshot["checks"])
        assert "never-expose-this" not in serialized
    finally:
        application.close()


def test_settings_update_refuses_a_stale_config_revision(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPCODE_HOME", str(tmp_path / "home"))
    from core.application.config_store import ConfigStore
    from core.application.errors import ConflictError
    from core.application.settings_service import SettingsService

    store = ConfigStore(tmp_path / "deepcode_config.json")
    service = SettingsService(store=store)

    first = service.read()
    revision = first["configRevision"]
    # A matching revision writes; the returned snapshot moves the revision.
    updated = service.update(
        {"agents": {"defaults": {"model": "gpt-5"}}},
        expected_revision=revision,
    )
    assert updated["configRevision"] != revision

    # Writing with the OLD revision now refuses instead of clobbering.
    import pytest

    with pytest.raises(ConflictError):
        service.update(
            {"agents": {"defaults": {"model": "gpt-5-mini"}}},
            expected_revision=revision,
        )

    # Omitting the revision keeps the historical last-write-wins behavior.
    service.update({"agents": {"defaults": {"model": "gpt-5-mini"}}})

    # A file that is broken now says so, not that it changed.
    store.path.write_text("{oops")
    with pytest.raises(ConfigError, match="Invalid JSON in .*deepcode_config.json"):
        service.update({"goal": {"maxRejections": 2}}, expected_revision=revision)


def test_settings_keep_the_users_agents_apart_from_the_projects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    try:
        project = application.projects.add(
            str(workspace), trust_state=TrustState.TRUSTED
        )
        settings = application.settings
        settings.update({"agents": {"defaults": {"model": "user-model"}}})
        view = settings.update(
            {"agents": {"defaults": {"model": "project-model"}}},
            scope="project",
            project_id=project.id,
        )
        assert view["agents"]["defaults"]["model"] == "project-model"
        assert view["userAgents"]["defaults"]["model"] == "user-model"
    finally:
        application.close()


def test_settings_update_sets_the_microcompact_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPCODE_HOME", str(tmp_path / "home"))
    from core.application.config_store import ConfigStore
    from core.application.settings_service import SettingsService

    service = SettingsService(store=ConfigStore(tmp_path / "deepcode_config.json"))
    assert service.read()["agents"]["defaults"]["microcompact"] is False
    updated = service.update({"agents": {"defaults": {"microcompact": True}}})
    assert updated["agents"]["defaults"]["microcompact"] is True


def _seed_oauth_mcp_server(home: Path) -> dict:
    entry = {
        "type": "streamableHttp",
        "url": "https://old.example.test/rpc",
        "auth": "oauth",
        "enabled": True,
    }
    _write_json(home / "deepcode_config.json", {"mcpServers": {"demo": dict(entry)}})
    return entry


def test_mcp_pair_writes_roll_back_settings_on_credential_cleanup_failure(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.chdir(workspace)
    original_entry = _seed_oauth_mcp_server(home)
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    try:

        def boom(*args: object, **kwargs: object) -> None:
            raise OSError("credential store unavailable")

        monkeypatch.setattr(McpOAuthCredentialStore, "delete_endpoint", boom)

        with pytest.raises(OSError, match="credential store unavailable"):
            application.mcp.upsert(
                name="demo",
                patch={"url": "https://new.example.test/rpc"},
                scope="user",
            )
        config = json.loads((home / "deepcode_config.json").read_text(encoding="utf-8"))
        assert config["mcpServers"]["demo"] == original_entry

        with pytest.raises(OSError, match="credential store unavailable"):
            application.mcp.remove(name="demo", scope="user")
        config = json.loads((home / "deepcode_config.json").read_text(encoding="utf-8"))
        assert config["mcpServers"]["demo"] == original_entry
    finally:
        application.close()


def test_mcp_pair_writes_land_together_and_clean_credential_on_success(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.chdir(workspace)
    _seed_oauth_mcp_server(home)
    deleted: list[tuple[str, str]] = []

    def record(name: str, url: str) -> bool:
        deleted.append((name, url))
        return True

    monkeypatch.setattr(McpOAuthCredentialStore, "delete_endpoint", record)
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    try:
        application.mcp.upsert(
            name="demo",
            patch={"url": "https://new.example.test/rpc"},
            scope="user",
        )
        config = json.loads((home / "deepcode_config.json").read_text(encoding="utf-8"))
        assert config["mcpServers"]["demo"]["url"] == "https://new.example.test/rpc"
        assert deleted == [("demo", "https://old.example.test/rpc")]

        application.mcp.remove(name="demo", scope="user")
        config = json.loads((home / "deepcode_config.json").read_text(encoding="utf-8"))
        assert "demo" not in config.get("mcpServers", {})
        assert deleted == [
            ("demo", "https://old.example.test/rpc"),
            ("demo", "https://new.example.test/rpc"),
        ]
    finally:
        application.close()


def test_mcp_pair_rollback_failure_raises_loud_unverified_error(
    tmp_path: Path,
    monkeypatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.chdir(workspace)
    _seed_oauth_mcp_server(home)
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    try:

        def boom(*args: object, **kwargs: object) -> None:
            raise OSError("credential store unavailable")

        monkeypatch.setattr(McpOAuthCredentialStore, "delete_endpoint", boom)

        real_mutate = ConfigStore.mutate
        calls = {"count": 0}

        def flaky(self, transform, *, expected_revision=None):
            calls["count"] += 1
            if calls["count"] > 1:
                raise OSError("settings rollback failed")
            return real_mutate(self, transform, expected_revision=expected_revision)

        monkeypatch.setattr(ConfigStore, "mutate", flaky)

        with pytest.raises(ApplicationError, match="half-applied") as excinfo:
            application.mcp.upsert(
                name="demo",
                patch={"url": "https://new.example.test/rpc"},
                scope="user",
            )
        message = str(excinfo.value)
        assert "credential store unavailable" in message
        assert "settings rollback failed" in message
        assert excinfo.value.details["server"] == "demo"
    finally:
        application.close()
