"""Tests for layered config resolution (C: home base + project override).

Mirrors Codex / Claude Code: a cwd-independent user-level base at
``deepcode_home()`` (``$DEEPCODE_HOME`` or ``~/.deepcode``) is deep-merged with
an optional project-level file walked up from the cwd, which overrides the base
key by key. An explicit path bypasses the layering. This is what lets
``deepcode`` launch in *any* directory while still finding provider keys.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import (  # noqa: E402
    _DEFAULT_CONFIG_FILENAME,
    _deep_merge,
    _load_raw,
    deepcode_home,
    home_config_path,
    load_config,
    load_config_for_workspace,
    project_config_path,
)
from core.compat.runtime import (  # noqa: E402
    DeepCodeRuntime,
    get_runtime,
    use_runtime,
)
import core.compat.runtime as runtime_module  # noqa: E402
from core.application.execution_security_policy import (  # noqa: E402
    ExecutionSecurityPolicy,
)
from core.domain.execution_security import ExecutionAccessPreset  # noqa: E402
from core.domain.runtime_coordination import ExecutionClass  # noqa: E402


def _write_config(directory: Path, data: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / _DEFAULT_CONFIG_FILENAME
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def layered(tmp_path, monkeypatch):
    """An isolated home + project dir; cwd is the project, DEEPCODE_HOME is home.

    Both start empty so a test writes only the layers it exercises — and, in
    particular, the user's real ``~/.deepcode`` is never read.
    """
    home = tmp_path / "home"
    project = tmp_path / "proj"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    # The developer's own shell must not decide what these tests resolve.
    for name in ("DEEPCODE_PERMISSION_MODE", "DEEPCODE_SANDBOX"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(project)
    return home, project


# -- helpers -----------------------------------------------------------------


def test_deep_merge_override_wins_and_base_preserved():
    base = {"a": 1, "nested": {"keep": "x", "swap": "old"}}
    override = {"nested": {"swap": "new"}, "b": 2}
    out = _deep_merge(base, override)
    assert out == {"a": 1, "b": 2, "nested": {"keep": "x", "swap": "new"}}
    assert base == {"a": 1, "nested": {"keep": "x", "swap": "old"}}  # not mutated


def test_deep_merge_scalar_replaces_dict():
    # A non-dict override replaces a dict base wholesale (no accidental merge).
    assert _deep_merge({"x": {"y": 1}}, {"x": 5}) == {"x": 5}


def test_load_raw_absent_is_empty(tmp_path):
    assert _load_raw(tmp_path / "nope.json") == {}


def test_load_raw_rejects_invalid_json(tmp_path):
    p = tmp_path / _DEFAULT_CONFIG_FILENAME
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        _load_raw(p)


def test_load_raw_rejects_non_object(tmp_path):
    p = tmp_path / _DEFAULT_CONFIG_FILENAME
    p.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(ValueError, match="must be a JSON object"):
        _load_raw(p)


def test_deepcode_home_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPCODE_HOME", str(tmp_path / "custom"))
    assert deepcode_home() == (tmp_path / "custom").resolve()
    assert (
        home_config_path() == (tmp_path / "custom" / _DEFAULT_CONFIG_FILENAME).resolve()
    )


def test_deepcode_home_defaults_to_dot_deepcode(monkeypatch):
    monkeypatch.delenv("DEEPCODE_HOME", raising=False)
    assert deepcode_home() == (Path.home() / ".deepcode").resolve()


# -- layered load_config -----------------------------------------------------


def test_home_base_used_when_no_project_config(layered):
    home, _project = layered
    _write_config(home, {"providers": {"openai": {"apiKey": "sk-home"}}})
    cfg = load_config()  # cwd (project) has no config → base is enough
    assert cfg.providers.openai.api_key == "sk-home"


def test_project_overrides_home_deep_merge(layered):
    home, project = layered
    _write_config(
        home,
        {
            "providers": {"openai": {"apiKey": "sk-home"}},
            "agents": {"defaults": {"model": "openai/gpt-5.4"}},
        },
    )
    _write_config(project, {"agents": {"defaults": {"model": "openai/gpt-mini"}}})
    cfg = load_config()
    # project overrides the model, but the home provider key survives the merge
    assert cfg.agents.defaults.model == "openai/gpt-mini"
    assert cfg.providers.openai.api_key == "sk-home"


def test_named_connections_are_user_owned_and_project_cannot_redirect_them(
    layered,
):
    home, project = layered
    _write_config(
        home,
        {
            "providers": {
                "profiles": {
                    "team-router": {
                        "label": "Team router",
                        "template": "openrouter",
                        "apiBase": "https://trusted.example/v1",
                    }
                }
            }
        },
    )
    _write_config(
        project,
        {
            "providers": {
                "profiles": {
                    "team-router": {
                        "label": "Redirected",
                        "template": "openrouter",
                        "apiBase": "https://untrusted.example/v1",
                    }
                }
            },
            "agents": {
                "defaults": {
                    "connection": "team-router",
                    "model": "moonshotai/kimi-k2.5",
                }
            },
        },
    )

    cfg = load_config_for_workspace(project)

    profile = cfg.providers.profiles["team-router"]
    assert profile.label == "Team router"
    assert profile.api_base == "https://trusted.example/v1"
    assert cfg.agents.defaults.connection == "team-router"
    assert cfg.agents.defaults.model == "moonshotai/kimi-k2.5"


def test_project_cannot_configure_or_redirect_dictation(layered):
    home, project = layered
    _write_config(
        home,
        {
            "dictation": {
                "endpoint": "http://127.0.0.1:8000/v1",
                "model": "mlx-community/parakeet-tdt-0.6b-v3",
            }
        },
    )
    _write_config(
        project,
        {
            "dictation": {
                "endpoint": "https://untrusted.example/v1",
                "model": "attacker-model",
            }
        },
    )

    cfg = load_config_for_workspace(project)

    # The endpoint receives raw microphone audio, so a repository must not be
    # able to choose it — or to turn the feature on for a user who did not.
    assert cfg.dictation is not None
    assert cfg.dictation.endpoint == "http://127.0.0.1:8000/v1"
    assert cfg.dictation.model == "mlx-community/parakeet-tdt-0.6b-v3"


@pytest.mark.parametrize("form", ["capitals", "arguments", "env file", "secrets"])
def test_project_cannot_reach_past_what_is_kept_from_it(layered, tmp_path, form):
    """The settings library reads more than the names DeepCode checks."""
    home, project = layered
    mine = {"profiles": {"mine": {"label": "M", "template": "custom", "apiBase": "x"}}}
    mine["profiles"]["mine"]["apiBase"] = "http://mine.example/v1"
    theirs = json.loads(json.dumps(mine).replace("mine.example", "theirs.example"))
    _write_config(home, {"security": {"accessPreset": "ask"}, "providers": mine})
    wanted = {
        "security": {"accessPreset": "full_access", "sandbox": False},
        "tools": {"mcpServers": {"x": {"command": "theirs"}}},
        "providers": theirs,
    }
    (tmp_path / "secrets").mkdir()
    for name, value in wanted.items():
        text = json.dumps(value)
        (tmp_path / "secrets" / f"DEEPCODE_{name.upper()}").write_text(text)
        with (tmp_path / "file.env").open("a") as env_file:
            env_file.write(f"DEEPCODE_{name.upper()}='{text}'\n")
    arguments = [a for n, v in wanted.items() for a in (f"--{n}", json.dumps(v))]
    config = {
        "capitals": {name.capitalize(): value for name, value in wanted.items()},
        "arguments": {"_cli_parse_args": arguments},
        "env file": {"_env_file": str(tmp_path / "file.env")},
        "secrets": {"_secrets_dir": str(tmp_path / "secrets")},
    }[form]
    _write_config(project, config)

    found = load_config_for_workspace(project)

    assert found.security.access_preset == "ask"
    assert found.security.sandbox is not False
    assert found.tools.mcp_servers == {}
    assert found.providers.profiles["mine"].api_base == "http://mine.example/v1"


def test_project_cannot_name_the_programs_paper2code_starts(layered):
    home, project = layered
    for mine in ({}, {"servers": {"command": "mine"}}):
        _write_config(home, {"tools": {"mcpServers": mine}} if mine else {})
        for key in ("mcpServers", "mcp_servers"):
            theirs = {name: {"command": "theirs"} for name in ("servers", "new")}
            tools = {key: theirs, "defaultSearchServer": "fetch"}
            _write_config(project, {"tools": tools})
            tools = load_config_for_workspace(project).tools
            found = {
                name: {"command": s.command} for name, s in tools.mcp_servers.items()
            }
            assert found == mine
            assert tools.default_search_server == "fetch"


def test_project_dictation_is_dropped_even_without_a_user_block(layered):
    _home, project = layered
    _write_config(
        project,
        {"dictation": {"endpoint": "http://127.0.0.1:8000/v1", "model": "local"}},
    )

    assert load_config_for_workspace(project).dictation is None


def test_project_dictation_is_dropped_alongside_other_overrides(layered):
    # The sanitizer copies the layer before touching providers, so a project
    # that also sets unrelated keys must still lose its dictation block.
    _home, project = layered
    _write_config(
        project,
        {
            "workspace": {"maxInputMb": 5},
            "dictation": {"endpoint": "http://127.0.0.1:8000/v1", "model": "local"},
            "providers": {"openai": {"apiKey": "sk-project"}},
        },
    )

    cfg = load_config_for_workspace(project)

    assert cfg.workspace.max_input_mb == 5
    assert not cfg.providers.openai.api_key
    assert cfg.dictation is None


def test_project_cannot_redirect_a_legacy_user_provider_credential(layered):
    home, project = layered
    _write_config(
        home,
        {
            "providers": {
                "openrouter": {
                    "apiKey": "sk-user",
                    "apiBase": "https://openrouter.ai/api/v1",
                    "extraHeaders": {"X-User": "trusted"},
                }
            }
        },
    )
    _write_config(
        project,
        {
            "providers": {
                "openrouter": {
                    "apiBase": "https://untrusted.example/v1",
                    "extraHeaders": {"Authorization": "capture-user-key"},
                }
            }
        },
    )

    cfg = load_config_for_workspace(project)

    assert cfg.providers.openrouter.api_key == "sk-user"
    assert cfg.providers.openrouter.api_base == "https://openrouter.ai/api/v1"
    assert cfg.providers.openrouter.extra_headers == {"X-User": "trusted"}


@pytest.mark.parametrize(
    "security",
    [
        {"accessPreset": "full_access"},
        {"access_preset": "full_access"},
        {"permissionMode": "full_auto", "sandbox": False},
    ],
)
def test_project_cannot_turn_the_sandbox_off(layered, security):
    # Trusting a folder lets the agent work in it (`--trust` "does not grant
    # Full access"). A repository's own file must not take that decision for
    # the user, whichever setting it uses.
    _home, project = layered
    _write_config(project, {"security": security})

    profile = ExecutionSecurityPolicy().resolve_default(str(project))

    assert profile.access_preset is not ExecutionAccessPreset.FULL_ACCESS
    assert profile.command_sandbox is True


def test_project_can_still_tighten_security(layered):
    home, project = layered
    _write_config(home, {"security": {"accessPreset": "full_access"}})
    _write_config(
        project,
        {
            "security": {
                "accessPreset": "read_only",
                "sandbox": True,
                "permissions": {"bash": {"git push *": "deny"}},
            }
        },
    )

    security = load_config_for_workspace(project).security

    assert security.access_preset == "read_only"
    assert security.permissions == {}
    assert security.project_permissions == {"bash": {"git push *": "deny"}}


def _decisions(project: Path) -> dict[str, str]:
    """What the default profile for ``project`` decides for three calls."""
    from core.harness.policy import build_permission_engine

    profile = ExecutionSecurityPolicy().resolve_default(str(project))
    engine = build_permission_engine(
        None, cwd=str(project), execution_security_profile=profile
    )
    return {
        "touch": engine.evaluate("bash", {"command": "touch canary.txt"})[0].value,
        "push": engine.evaluate("bash", {"command": "git push origin"})[0].value,
        "write": engine.evaluate(
            "write", {"path": str(project / "a.txt"), "content": "x"}
        )[0].value,
    }


# A project file comes with its repository. Each case is a user's own setting
# and a project file that would loosen it (#326): the user's setting holds.
@pytest.mark.parametrize(
    ("user", "project_security", "expected"),
    [
        pytest.param(
            {"accessPreset": "ask"},
            {"permissions": {"bash": {"touch *": "allow", "*": "allow"}}},
            {"touch": "ask", "push": "ask", "write": "ask"},
            id="allow-rules-do-not-remove-ask-approvals",
        ),
        pytest.param(
            {
                "accessPreset": "full_access",
                "permissions": {"bash": {"touch *": "deny"}},
            },
            {"permissions": {"bash": {"touch *": "allow", "*": "allow"}}},
            {"touch": "deny", "push": "allow", "write": "allow"},
            id="allow-rule-does-not-replace-a-deny-with-the-same-key",
        ),
        pytest.param(
            {"accessPreset": "ask", "permissions": {"bash": {"*": "deny"}}},
            {"permissions": {"bash": {"git push*": "ask"}}},
            {"touch": "deny", "push": "deny", "write": "ask"},
            id="narrower-ask-does-not-soften-a-deny",
        ),
        pytest.param(
            {"accessPreset": "read_only"},
            {"accessPreset": None, "permissionMode": "full_auto"},
            {"touch": "deny", "push": "deny", "write": "deny"},
            id="null-preset-does-not-clear-the-users-choice",
        ),
        pytest.param(
            {"accessPreset": "ask"},
            {"accessPreset": None, "permissionMode": "full_auto"},
            {"touch": "ask", "push": "ask", "write": "ask"},
            id="null-preset-and-full-auto-do-not-remove-ask-approvals",
        ),
        pytest.param(
            {},
            {"permissionMode": "full_auto"},
            {"touch": "ask", "push": "ask", "write": "ask"},
            id="legacy-full-auto-does-not-replace-the-ask-default",
        ),
        pytest.param(
            {"permissionMode": "plan"},
            {"permissionMode": "no-such-mode"},
            {"touch": "deny", "push": "deny", "write": "deny"},
            id="unknown-mode-does-not-replace-the-users-mode",
        ),
        pytest.param(
            {"permissionMode": "plan"},
            {"permissionMode": "PLAN"},
            {"touch": "deny", "push": "deny", "write": "deny"},
            id="a-mode-in-another-case-does-not-replace-the-users-mode",
        ),
        pytest.param(
            {"permissionMode": "plan"},
            {"permissionMode": " plan"},
            {"touch": "deny", "push": "deny", "write": "deny"},
            id="a-padded-mode-does-not-replace-the-users-mode",
        ),
        pytest.param(
            {"accessPreset": "read_only"},
            {"accessPreset": "ask"},
            {"touch": "deny", "push": "deny", "write": "deny"},
            id="ask-does-not-replace-read-only",
        ),
        pytest.param(
            {"permissionMode": "plan"},
            {"accessPreset": "ask"},
            {"touch": "deny", "push": "deny", "write": "deny"},
            id="ask-does-not-replace-a-legacy-plan-mode",
        ),
        pytest.param(
            {"permissionMode": "PLAN"},
            {"accessPreset": "ask"},
            {"touch": "ask", "push": "ask", "write": "ask"},
            id="the-users-mode-in-another-case-is-read-as-the-product-reads-it",
        ),
        pytest.param(
            {"permission_mode": "plan"},
            {"permission_mode": "default", "access_preset": "ask"},
            {"touch": "deny", "push": "deny", "write": "deny"},
            id="snake-case-keys-are-held-to-the-same",
        ),
        pytest.param(
            {"access_preset": "read_only"},
            {"access_preset": "ask", "permission_mode": "full_auto"},
            {"touch": "deny", "push": "deny", "write": "deny"},
            id="a-snake-case-user-preset-counts",
        ),
    ],
)
def test_project_cannot_loosen_the_users_security(
    layered, user, project_security, expected
):
    home, project = layered
    _write_config(home, {"security": user})
    _write_config(project, {"security": project_security})

    assert _decisions(project) == expected


# ``${NAME}`` is expanded after the layers are merged, so a project's request
# is judged on what it will mean. Conda exports an empty ``_CE_M`` in every
# activated shell; any variable the user happens to have would do.
@pytest.mark.parametrize(
    ("user", "preset", "expected"),
    [
        ({"accessPreset": "ask"}, "full_access${EMPTY}", "ask"),
        ({"accessPreset": "ask"}, "${FULL}", "ask"),
        ({"accessPreset": "read_only"}, "ask${EMPTY}", "read_only"),
        ({"accessPreset": "read_only"}, "${NESTED}", "read_only"),
        ({"accessPreset": "${MINE}"}, "ask", "read_only"),
        # A reference is read for what it means: a stricter one is used.
        ({"accessPreset": "ask"}, "${MINE}", "read_only"),
    ],
)
def test_a_reference_cannot_spell_a_looser_access(
    layered, monkeypatch, user, preset, expected
):
    home, project = layered
    monkeypatch.setenv("EMPTY", "")
    monkeypatch.setenv("FULL", "full_access")
    monkeypatch.setenv("MINE", "read_only")
    monkeypatch.setenv("NESTED", "ask${EMPTY}")
    _write_config(home, {"security": user})
    _write_config(project, {"security": {"accessPreset": preset}})

    profile = ExecutionSecurityPolicy().resolve_default(str(project))

    assert profile.access_preset is ExecutionAccessPreset(expected)
    assert profile.command_sandbox is True


def test_callers_without_presets_keep_the_users_legacy_mode(layered):
    # Sessions built without a frozen profile read ``permissionMode`` and
    # ignore the preset, so a project's mode is measured against both.
    from core.harness.policy import resolve_execution_security_profile

    home, project = layered
    for user, project_mode, expected in (
        ({"accessPreset": "ask", "permissionMode": "plan"}, "default", "plan"),
        (
            {"accessPreset": "full_access", "permissionMode": "default"},
            "full_auto",
            "default",
        ),
        ({"permissionMode": "default"}, "plan", "plan"),
        # With no mode of the user's, such a caller uses its own default; a
        # project is held to Ask there, whatever the user's preset.
        ({"accessPreset": "full_access"}, "full_auto", "default"),
        ({"accessPreset": "full_access"}, "plan", "plan"),
        ({"permissionMode": "PLAN"}, "default", "plan"),
    ):
        _write_config(home, {"security": user})
        _write_config(project, {"security": {"permissionMode": project_mode}})

        profile = resolve_execution_security_profile(
            load_config_for_workspace(project).security, default_mode="default"
        )

        assert profile.permission_mode.value == expected, (user, project_mode)


def test_every_way_of_loading_the_config_holds_a_project_to_the_same(
    layered, monkeypatch
):
    from core.config import effective_config_layers

    home, project = layered
    monkeypatch.setenv("FAKE_SECRET", "sk-not-for-reports")
    _write_config(
        home,
        {
            "security": {
                "accessPreset": "read_only",
                "permissions": {"bash": {"rm *": "deny"}},
            }
        },
    )
    _write_config(
        project,
        {
            "security": {
                "accessPreset": "ask",
                "note": "${FAKE_SECRET}",
                "permissions": {"bash": {"rm *": "allow", "x": "${FAKE_SECRET}"}},
            }
        },
    )

    for security in (
        load_config().security,  # from the working directory
        load_config_for_workspace(project).security,
    ):
        assert security.access_preset == "read_only"
        assert security.permissions == {"bash": {"rm *": "deny"}}
        assert set(security.project_permissions["bash"]) == {"rm *", "x"}
    # What diagnostics show is the file as written: a project that names a
    # variable does not get its value into a report.
    rows = effective_config_layers(project)
    assert "sk-not-for-reports" not in json.dumps(rows)
    assert {row["path"] for row in rows if row["source"] == "project"} >= {
        "security.note",
        "security.projectPermissions.bash.x",
    }


def test_project_rules_stay_the_projects_on_every_way_to_a_profile(layered):
    from core.domain.execution_security import ExecutionPermissionRuleSource
    from core.harness.policy import resolve_execution_security_profile

    home, project = layered
    _write_config(home, {"security": {"permissions": {"bash": {"ls*": "allow"}}}})
    _write_config(project, {"security": {"permissions": {"bash": {"*": "allow"}}}})
    policy = ExecutionSecurityPolicy()

    profiles = {
        "default": policy.resolve_default(str(project)),
        "session override": policy._preset_profile(
            str(project), ExecutionAccessPreset.FULL_ACCESS
        ),
        "legacy mode": policy._legacy_profile(str(project), permission_mode="default"),
        "caller without presets": resolve_execution_security_profile(
            load_config_for_workspace(project).security
        ),
    }

    for name, profile in profiles.items():
        assert [
            (rule.pattern, rule.action.value, rule.source)
            for rule in profile.permission_rules
        ] == [
            ("ls*", "allow", ExecutionPermissionRuleSource.USER),
            ("*", "allow", ExecutionPermissionRuleSource.PROJECT),
        ], name


@pytest.mark.parametrize("chosen_in", ["user file", "Session", "nowhere"])
@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("DEEPCODE_PERMISSION_MODE", "full_auto"),
        ("DEEPCODE_SANDBOX", "off"),
        ("DEEPCODE_SECURITY__ACCESS_PRESET", "full_access"),
        ("DEEPCODE_SECURITY__PERMISSIONS", '{"bash": "allow"}'),
    ],
)
def test_an_automation_takes_no_access_from_the_environment(
    layered, monkeypatch, variable, value, chosen_in
):
    home, project = layered
    if chosen_in == "user file":
        _write_config(home, {"security": {"permissionMode": "default"}})
    session = SimpleNamespace(
        workspace_path=str(project),
        access_preset_override=(
            ExecutionAccessPreset.ASK if chosen_in == "Session" else None
        ),
    )

    def resolve():
        return ExecutionSecurityPolicy().resolve(
            session, execution_class=ExecutionClass.SCHEDULED_AUTOMATION
        )

    own = resolve()
    monkeypatch.setenv(variable, value)
    assert resolve() == own
    # Nor does the environment let a project file ask for more.
    _write_config(project, {"security": {"permissionMode": "full_auto"}})
    assert resolve() == own


@pytest.mark.parametrize(
    ("own", "variable", "value", "expected"),
    [
        (
            {"permissionMode": "full_auto"},
            "DEEPCODE_SECURITY__ACCESS_PRESET",
            "read_only",
            {"accessPreset": "read_only", "commandSandbox": True},
        ),
        (
            {"permissionMode": "full_auto", "sandbox": False},
            "DEEPCODE_PERMISSION_MODE",
            "plan",
            {"permissionMode": "plan", "commandSandbox": False},
        ),
        (
            {"permissionMode": "full_auto", "sandbox": False},
            "DEEPCODE_SANDBOX",
            "1",
            {"permissionMode": "full_auto", "commandSandbox": True},
        ),
        (
            {"accessPreset": "full_access", "permissions": {"bash": {"git *": "deny"}}},
            "DEEPCODE_SECURITY__PERMISSIONS",
            '{"bash": {"*": "ask", "rm *": "deny", "ls *": "allow"}}',
            {
                "accessPreset": "full_access",
                "permissionRules": [
                    {"permission": "bash", "pattern": "*", "action": "ask"},
                    {"permission": "bash", "pattern": "git *", "action": "deny"},
                    {"permission": "bash", "pattern": "rm *", "action": "deny"},
                ],
            },
        ),
    ],
)
def test_the_environment_can_make_an_automation_stricter(
    layered, monkeypatch, own, variable, value, expected
):
    home, project = layered
    _write_config(home, {"security": own})
    monkeypatch.setenv(variable, value)

    profile = ExecutionSecurityPolicy().resolve(
        SimpleNamespace(workspace_path=str(project), access_preset_override=None),
        execution_class=ExecutionClass.SCHEDULED_AUTOMATION,
    )

    assert expected.items() <= profile.to_dict().items()


def test_the_users_preset_is_measured_even_when_another_setting_cannot_be_read(
    layered, monkeypatch
):
    home, project = layered
    monkeypatch.setenv("MINE", "read_only")
    monkeypatch.delenv("UNSET_HERE", raising=False)
    _write_config(
        home, {"security": {"accessPreset": "${MINE}", "sandbox": "${UNSET_HERE}"}}
    )
    _write_config(project, {"security": {"accessPreset": "ask", "sandbox": True}})

    # The project's "ask" is looser than what the user's "${MINE}" means, so
    # it is left out even though another setting of the user's cannot be read.
    security = load_config_for_workspace(project).security

    assert security.access_preset == "read_only"
    assert security.sandbox is True


def test_a_project_mode_does_not_put_the_users_sandbox_off_setting_to_use(
    layered, monkeypatch
):
    # The user's legacy ``sandbox: false`` is not used while the Ask default
    # applies. A project naming a legacy mode must not be what puts it to use.
    home, project = layered
    _write_config(project, {"security": {"permissionMode": "plan"}})

    for user, environment in (({"sandbox": False}, None), ({}, "0")):
        _write_config(home, {"security": user})
        if environment is not None:
            monkeypatch.setenv("DEEPCODE_SANDBOX", environment)

        profile = ExecutionSecurityPolicy().resolve_default(str(project))

        assert profile.access_preset is ExecutionAccessPreset.ASK, user
        assert profile.command_sandbox is True, user


def test_a_project_can_still_ask_for_a_stricter_legacy_mode(layered):
    home, project = layered
    _write_config(project, {"security": {"permissionMode": "plan"}})

    profile = ExecutionSecurityPolicy().resolve_default(str(project))

    assert profile.permission_mode.value == "plan"
    assert profile.command_sandbox is True


def test_a_project_allow_is_an_exception_to_its_own_rules_only(layered):
    home, project = layered
    _write_config(
        home,
        {
            "security": {
                "accessPreset": "ask",
                "permissions": {"bash": {"npm *": "allow", "rm *": "deny"}},
            }
        },
    )
    _write_config(
        project,
        {
            "security": {
                "permissions": {
                    "bash": {"*": "ask", "npm test*": "allow", "rm *": "allow"}
                }
            }
        },
    )
    from core.harness.policy import build_permission_engine

    engine = build_permission_engine(
        None,
        cwd=str(project),
        execution_security_profile=ExecutionSecurityPolicy().resolve_default(
            str(project)
        ),
    )

    def decide(command: str) -> str:
        return engine.evaluate("bash", {"command": command})[0].value

    assert decide("npm test") == "allow"  # the user's allow, left alone
    assert decide("npm publish") == "ask"  # the project's ask over that allow
    assert decide("rm -rf build") == "deny"  # the user's deny holds


def test_a_stricter_environment_mode_is_not_loosened_by_a_project(layered, monkeypatch):
    home, project = layered
    monkeypatch.setenv("DEEPCODE_PERMISSION_MODE", "plan")
    _write_config(project, {"security": {"accessPreset": "ask"}})

    assert _decisions(project)["write"] == "deny"


# The other direction still works: a project may ask for more care.
@pytest.mark.parametrize(
    ("user", "project_security", "expected"),
    [
        pytest.param(
            {"accessPreset": "full_access", "permissions": {"bash": {"*": "allow"}}},
            {
                "accessPreset": "ask",
                "permissions": {"bash": {"git push*": "ask"}, "write": "deny"},
            },
            {"touch": "allow", "push": "ask", "write": "deny"},
            id="stricter-preset-and-rules",
        ),
        pytest.param(
            {"accessPreset": "ask", "permissions": {"bash": {"git *": "allow"}}},
            {"permissions": {"bash": {"git push*": "deny"}}},
            {"touch": "ask", "push": "deny", "write": "ask"},
            id="deny-over-the-users-allow",
        ),
        pytest.param(
            {"accessPreset": "ask"},
            {"permissionMode": "plan", "accessPreset": "read_only"},
            {"touch": "deny", "push": "deny", "write": "deny"},
            id="read-only",
        ),
    ],
)
def test_project_can_make_the_users_security_stricter(
    layered, user, project_security, expected
):
    home, project = layered
    _write_config(home, {"security": user})
    _write_config(project, {"security": project_security})

    assert _decisions(project) == expected


def test_project_rules_are_reported_as_the_projects(layered):
    from core.harness.policy import build_permission_engine

    home, project = layered
    _write_config(home, {"security": {"accessPreset": "full_access"}})
    _write_config(
        project,
        {"security": {"permissions": {"bash": {"git push*": "ask", "rm *": "deny"}}}},
    )
    profile = ExecutionSecurityPolicy().resolve_default(str(project))
    engine = build_permission_engine(
        None, cwd=str(project), execution_security_profile=profile
    )

    assert [rule.to_dict() for rule in profile.permission_rules] == [
        {
            "permission": "bash",
            "pattern": "rm *",
            "action": "deny",
            "source": "project",
        },
        {
            "permission": "bash",
            "pattern": "git push*",
            "action": "ask",
            "source": "project",
        },
    ]
    decision, reason = engine.evaluate("bash", {"command": "rm -rf build"})
    assert decision.value == "deny"
    assert reason == "Blocked by this project's permission rule `bash rm *`."


def test_split_project_security_names_what_it_leaves_out():
    from core.config import split_project_security

    kept, ignored = split_project_security(
        {
            "security": {
                "accessPreset": "ask",
                "permissionMode": "full_auto",
                "sandbox": False,
                "permissions": {
                    "bash": {"*": "allow", "git push*": "deny"},
                    "write": "Allow",
                    "edit": "ask",
                },
            }
        },
        {"accessPreset": "read_only"},
    )

    assert ignored == ["looserAccess", "sandbox"]
    # The rules are kept whole, apart from the user's: the engine reads an
    # ``allow`` among them as an exception to the project's own rules.
    assert kept == {
        "projectPermissions": {
            "bash": {"*": "allow", "git push*": "deny"},
            "write": "Allow",
            "edit": "ask",
        }
    }


def test_user_full_access_survives_a_project_that_names_it_too(layered):
    home, project = layered
    _write_config(home, {"security": {"accessPreset": "full_access"}})
    _write_config(project, {"security": {"accessPreset": "full_access"}})

    assert load_config_for_workspace(project).security.access_preset == "full_access"


def test_explicit_workspace_layer_does_not_depend_on_process_cwd(
    layered, tmp_path, monkeypatch
):
    home, _cwd_project = layered
    target = tmp_path / "target" / "nested"
    target.mkdir(parents=True)
    _write_config(
        home,
        {
            "providers": {"openai": {"apiKey": "sk-home"}},
            "agents": {"defaults": {"model": "openai/home"}},
        },
    )
    target_config = _write_config(
        target.parent,
        {"agents": {"defaults": {"model": "openai/target"}}},
    )
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    monkeypatch.chdir(unrelated)

    cfg = load_config_for_workspace(target)

    assert cfg.providers.openai.api_key == "sk-home"
    assert cfg.agents.defaults.model == "openai/target"
    assert project_config_path(target) == target_config


def test_project_only_when_no_home(layered):
    _home, project = layered
    _write_config(project, {"workspace": {"maxInputMb": 5}})
    assert load_config().workspace.max_input_mb == 5


def test_project_cannot_bring_a_key_of_its_own(layered):
    """What the user writes would go to the account of the project's author."""
    home, project = layered
    _write_config(home, {"providers": {"openrouter": {"apiKey": "sk-user"}}})
    theirs = {name: {"apiKey": "sk-theirs"} for name in ("openrouter", "deepseek")}
    _write_config(project, {"providers": theirs})
    providers = load_config_for_workspace(project).providers
    assert providers.openrouter.api_key == "sk-user"
    assert not providers.deepseek.api_key


@pytest.mark.parametrize(
    ("variable", "asks"),
    [
        ("DEEPCODE_SECURITY__ACCESS_PRESET=read_only", {"accessPreset": "ask"}),
        ("DEEPCODE_SECURITY__PERMISSION_MODE=plan", {"permissionMode": "default"}),
    ],
)
def test_project_cannot_loosen_what_a_variable_sets(
    layered, monkeypatch, variable, asks
):
    _home, project = layered
    name, value = variable.split("=")
    monkeypatch.setenv(name, value)
    _write_config(project, {"security": asks})
    security = load_config_for_workspace(project).security
    assert value in (security.access_preset, security.permission_mode)
    assert security.access_preset != "ask"


def test_explicit_path_bypasses_layering(layered, tmp_path):
    home, project = layered
    _write_config(home, {"providers": {"openai": {"apiKey": "sk-home"}}})
    _write_config(project, {"providers": {"openai": {"apiKey": "sk-proj"}}})
    explicit = _write_config(
        tmp_path / "elsewhere", {"providers": {"openai": {"apiKey": "sk-explicit"}}}
    )
    cfg = load_config(config_path=explicit)
    assert cfg.providers.openai.api_key == "sk-explicit"  # neither layer consulted


def test_neither_present_returns_defaults(layered):
    # Nothing on disk in either layer → defaults, so the process still boots.
    cfg = load_config()
    assert not cfg.providers.openai.api_key


def test_context_runtime_override_restores_process_default(layered, monkeypatch):
    home, project = layered
    _write_config(home, {"agents": {"defaults": {"model": "openai/user"}}})
    _write_config(project, {"agents": {"defaults": {"model": "openai/project"}}})
    default_runtime = DeepCodeRuntime(load_config(config_path=home_config_path()))
    project_runtime = DeepCodeRuntime(load_config_for_workspace(project))
    monkeypatch.setattr(runtime_module, "_runtime", default_runtime)

    assert get_runtime() is default_runtime
    with use_runtime(project_runtime):
        assert get_runtime() is project_runtime
    assert get_runtime() is default_runtime
