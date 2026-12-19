from __future__ import annotations

import pytest

from core.domain.execution_permission import ExecutionPermissionMode
from core.domain.execution_security import (
    ApprovalPolicy,
    ExecutionAccessPreset,
    ExecutionPermissionRuleAction,
    ExecutionPermissionRuleSnapshot,
    ExecutionPermissionRuleSource,
    ExecutionSecurityProfile,
    FilesystemScope,
    normalize_permission_rules,
    parse_access_preset_override,
    project_permission_rules,
)


@pytest.mark.parametrize(
    ("preset", "permission_mode", "command_sandbox", "scope", "approvals"),
    [
        (
            ExecutionAccessPreset.ASK,
            ExecutionPermissionMode.DEFAULT,
            True,
            FilesystemScope.WORKSPACE,
            ApprovalPolicy.ON_REQUEST,
        ),
        (
            ExecutionAccessPreset.READ_ONLY,
            ExecutionPermissionMode.PLAN,
            True,
            FilesystemScope.WORKSPACE,
            ApprovalPolicy.NEVER,
        ),
        (
            ExecutionAccessPreset.FULL_ACCESS,
            ExecutionPermissionMode.FULL_AUTO,
            False,
            FilesystemScope.UNRESTRICTED,
            ApprovalPolicy.NEVER,
        ),
    ],
)
def test_access_presets_resolve_to_canonical_security_facts(
    preset: ExecutionAccessPreset,
    permission_mode: ExecutionPermissionMode,
    command_sandbox: bool,
    scope: FilesystemScope,
    approvals: ApprovalPolicy,
) -> None:
    profile = ExecutionSecurityProfile.for_preset(preset)

    assert profile.access_preset is preset
    assert profile.permission_mode is permission_mode
    assert profile.command_sandbox is command_sandbox
    assert profile.filesystem_scope is scope
    assert profile.approval_policy is approvals
    assert ExecutionSecurityProfile.from_dict(profile.to_dict()) == profile


def test_legacy_profile_preserves_facts_without_claiming_full_access() -> None:
    profile = ExecutionSecurityProfile.from_legacy(
        ExecutionPermissionMode.FULL_AUTO,
        command_sandbox=True,
    )

    assert profile.access_preset is None
    assert profile.permission_mode is ExecutionPermissionMode.FULL_AUTO
    assert profile.command_sandbox is True
    assert ExecutionSecurityProfile.from_dict(profile.to_dict()) == profile


def test_session_access_override_parser_is_canonical_and_fail_closed() -> None:
    assert (
        parse_access_preset_override(
            {
                "access_preset_override": None,
                "accessPresetOverride": "full_access",
            }
        )
        is None
    )
    assert (
        parse_access_preset_override({"accessPresetOverride": "read_only"})
        is ExecutionAccessPreset.READ_ONLY
    )
    with pytest.raises(ValueError, match="invalid Session access"):
        parse_access_preset_override({"access_preset_override": "corrupt"})


def test_permission_rules_are_normalized_ordered_and_frozen_in_profile() -> None:
    rules = normalize_permission_rules(
        {
            "bash": {"git push *": "ask", "*": "allow"},
            "write": "deny",
        }
    )
    assert rules == (
        ExecutionPermissionRuleSnapshot(
            permission="bash",
            pattern="*",
            action=ExecutionPermissionRuleAction.ALLOW,
        ),
        ExecutionPermissionRuleSnapshot(
            permission="bash",
            pattern="git push *",
            action=ExecutionPermissionRuleAction.ASK,
        ),
        ExecutionPermissionRuleSnapshot(
            permission="write",
            pattern="*",
            action=ExecutionPermissionRuleAction.DENY,
        ),
    )
    profile = ExecutionSecurityProfile.for_preset(
        ExecutionAccessPreset.ASK,
        permission_rules=rules,
    )
    assert ExecutionSecurityProfile.from_dict(profile.to_dict()) == profile


def test_project_rules_are_marked_as_the_projects() -> None:
    rules = project_permission_rules({"bash": {"git push *": "ask", "*": "allow"}})

    assert rules == (
        ExecutionPermissionRuleSnapshot(
            permission="bash",
            pattern="*",
            action=ExecutionPermissionRuleAction.ALLOW,
            source=ExecutionPermissionRuleSource.PROJECT,
        ),
        ExecutionPermissionRuleSnapshot(
            permission="bash",
            pattern="git push *",
            action=ExecutionPermissionRuleAction.ASK,
            source=ExecutionPermissionRuleSource.PROJECT,
        ),
    )
    assert [rule.to_dict().get("source") for rule in rules] == ["project", "project"]
    profile = ExecutionSecurityProfile.for_preset(
        ExecutionAccessPreset.ASK,
        permission_rules=normalize_permission_rules({"bash": "ask"}) + rules,
    )
    assert ExecutionSecurityProfile.from_dict(profile.to_dict()) == profile


def test_a_user_rule_is_serialized_as_before_and_read_without_a_source() -> None:
    rule = normalize_permission_rules({"bash": "ask"})[0]

    assert rule.to_dict() == {"permission": "bash", "pattern": "*", "action": "ask"}
    assert ExecutionPermissionRuleSnapshot.from_dict(rule.to_dict()) == rule
    assert rule.source is ExecutionPermissionRuleSource.USER
    assert (
        ExecutionPermissionRuleSnapshot.from_dict({**rule.to_dict(), "source": "repo"})
        is None
    )


def test_old_serialized_profile_without_rules_remains_compatible() -> None:
    profile = ExecutionSecurityProfile.from_dict(
        {
            "accessPreset": "ask",
            "permissionMode": "default",
            "commandSandbox": True,
            "filesystemScope": "workspace",
            "approvalPolicy": "on_request",
        }
    )

    assert profile is not None
    assert profile.permission_rules == ()


def test_preset_profile_rejects_noncanonical_security_facts() -> None:
    with pytest.raises(ValueError, match="do not match"):
        ExecutionSecurityProfile(
            access_preset=ExecutionAccessPreset.FULL_ACCESS,
            permission_mode=ExecutionPermissionMode.FULL_AUTO,
            command_sandbox=True,
            filesystem_scope=FilesystemScope.UNRESTRICTED,
            approval_policy=ApprovalPolicy.NEVER,
        )


@pytest.mark.parametrize(
    "value",
    [
        None,
        {},
        {"accessPreset": "unknown"},
        {
            "accessPreset": "ask",
            "permissionMode": "default",
            "commandSandbox": "yes",
            "filesystemScope": "workspace",
            "approvalPolicy": "on_request",
        },
        {
            "accessPreset": "full_access",
            "permissionMode": "full_auto",
            "commandSandbox": True,
            "filesystemScope": "unrestricted",
            "approvalPolicy": "never",
        },
    ],
)
def test_invalid_serialized_security_profile_fails_closed(value: object) -> None:
    assert ExecutionSecurityProfile.from_dict(value) is None
