"""Resolve one immutable execution-security snapshot at Turn admission.

The product surfaces choose a small access preset.  Workers never reinterpret
that choice: the complete security profile is persisted on the Turn before it
can be scheduled.  Legacy permission-mode and sandbox settings remain a
fallback for existing installations.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import replace

from core.config import load_automation_security, load_config_for_workspace
from core.domain.execution_permission import ExecutionPermissionMode
from core.domain.execution_security import (
    ExecutionAccessPreset,
    ExecutionPermissionRuleAction,
    ExecutionSecurityProfile,
    security_permission_rules,
)
from core.domain.runtime_coordination import ExecutionClass
from core.domain.thread import Thread
from core.domain.turn import Turn

_AUTOMATION_CLASSES = frozenset(
    {
        ExecutionClass.MANUAL_AUTOMATION,
        ExecutionClass.EVENT_AUTOMATION,
        ExecutionClass.SCHEDULED_AUTOMATION,
        ExecutionClass.BACKFILL,
    }
)
_LOOSEST_FIRST = (
    ExecutionPermissionMode.FULL_AUTO,
    ExecutionPermissionMode.DEFAULT,
    ExecutionPermissionMode.PLAN,
)


class ExecutionSecurityPolicy:
    """Single admission-time policy shared by CLI, Desktop, and workers."""

    def resolve(
        self,
        thread: Thread,
        *,
        explicit_profile: ExecutionSecurityProfile | None = None,
        execution_class: ExecutionClass = ExecutionClass.INTERACTIVE,
        goal_turns: Sequence[Turn] = (),
    ) -> ExecutionSecurityProfile:
        if explicit_profile is not None:
            return explicit_profile

        starts_automation = execution_class in _AUTOMATION_CLASSES
        automation_owner = next(
            (
                turn
                for turn in goal_turns
                if turn.execution_class in _AUTOMATION_CLASSES
            ),
            None,
        )
        current = self._session_profile(thread)
        if starts_automation or automation_owner is not None:
            # An Automation run follows its Session like any other Turn, but
            # the environment is that of whichever process happens to start
            # it: like a project's file, it can only make the run stricter.
            current = _restricted_by(
                self._session_profile(
                    thread, load_automation_security(thread.workspace_path)
                ),
                current,
            )
        if starts_automation or automation_owner is None:
            return current
        # Later Goal continuations inherit the run's frozen snapshot instead of
        # being widened by a Session UI change; a stricter choice counts at once.
        return max(
            self._owner_profile(automation_owner),
            current,
            key=lambda profile: _LOOSEST_FIRST.index(profile.permission_mode),
        )

    def _session_profile(
        self, thread: Thread, files_only: object | None = None
    ) -> ExecutionSecurityProfile:
        """The access of an ordinary Turn, or what the settings files alone give."""

        if thread.access_preset_override is not None:
            return self._preset_profile(
                thread.workspace_path,
                thread.access_preset_override,
                security_config=files_only,
            )
        return self.resolve_default(
            thread.workspace_path,
            security_config=files_only,
            read_environment=files_only is None,
        )

    @staticmethod
    def _owner_profile(automation_owner: Turn) -> ExecutionSecurityProfile:
        if automation_owner.execution_security_profile is not None:
            return automation_owner.execution_security_profile
        if automation_owner.execution_permission_mode is not None:
            # A legacy mode does not contain the old sandbox or custom
            # permission rules. Treating missing rules as empty could
            # silently widen an Automation after upgrade, so continuation
            # uses a least-privilege profile until the user starts a new
            # run with an explicit complete snapshot.
            return ExecutionSecurityProfile.for_preset(ExecutionAccessPreset.READ_ONLY)
        # Old Automation owner Turns may predate both durable fields. Their
        # exact grant cannot be reconstructed, so continuation fails safe
        # to Ask instead of consulting a possibly wider current Session.
        return ExecutionSecurityProfile.for_preset(ExecutionAccessPreset.ASK)

    def resolve_default(
        self,
        workspace: str,
        *,
        security_config: object | None = None,
        read_environment: bool = True,
    ) -> ExecutionSecurityProfile:
        """Resolve the effective default for product surfaces and admission.

        AppServer settings projections use this same method so clients never
        reconstruct environment/legacy security policy from partial fields.
        """

        config = security_config or load_config_for_workspace(workspace).security
        preset = getattr(config, "access_preset", None)
        if preset is not None:
            return ExecutionSecurityProfile.for_preset(
                ExecutionAccessPreset(preset),
                permission_rules=security_permission_rules(config),
            )

        raw_environment_mode = (
            os.environ.get("DEEPCODE_PERMISSION_MODE", "").strip().lower()
        )
        if raw_environment_mode and read_environment:
            try:
                mode = ExecutionPermissionMode(raw_environment_mode)
            except ValueError:
                mode = ExecutionPermissionMode.DEFAULT
            return self._legacy_profile(
                workspace,
                permission_mode=mode,
                security_config=config,
                read_environment=read_environment,
            )

        if _field_was_set(config, "permission_mode"):
            try:
                mode = ExecutionPermissionMode(str(config.permission_mode))
            except ValueError:
                mode = ExecutionPermissionMode.DEFAULT
            return self._legacy_profile(
                workspace,
                permission_mode=mode,
                security_config=config,
                read_environment=read_environment,
            )

        # New product Sessions use the same safe default on every surface.
        # Direct legacy harness callers keep their established client defaults.
        return ExecutionSecurityProfile.for_preset(
            ExecutionAccessPreset.ASK,
            permission_rules=security_permission_rules(config),
        )

    @staticmethod
    def _preset_profile(
        workspace: str,
        preset: ExecutionAccessPreset,
        *,
        security_config: object | None = None,
    ) -> ExecutionSecurityProfile:
        config = security_config or load_config_for_workspace(workspace).security
        return ExecutionSecurityProfile.for_preset(
            preset,
            permission_rules=security_permission_rules(config),
        )

    @staticmethod
    def _legacy_profile(
        workspace: str,
        *,
        permission_mode: ExecutionPermissionMode,
        security_config: object | None = None,
        read_environment: bool = True,
    ) -> ExecutionSecurityProfile:
        config = security_config or load_config_for_workspace(workspace).security
        sandbox = bool(getattr(config, "sandbox", True))
        raw_sandbox = os.environ.get("DEEPCODE_SANDBOX", "").strip().lower()
        if raw_sandbox and read_environment:
            sandbox = raw_sandbox not in {"0", "false", "no", "off"}
        return ExecutionSecurityProfile.from_legacy(
            permission_mode,
            command_sandbox=sandbox,
            permission_rules=security_permission_rules(config),
        )


def _restricted_by(
    own: ExecutionSecurityProfile, other: ExecutionSecurityProfile
) -> ExecutionSecurityProfile:
    """``own``, made stricter where ``other`` is, and never looser."""

    stricter = max(
        own,
        other,
        key=lambda profile: (
            _LOOSEST_FIRST.index(profile.permission_mode),
            profile.access_preset is ExecutionAccessPreset.READ_ONLY,
            profile.command_sandbox,
        ),
    )

    def added(action: ExecutionPermissionRuleAction):
        return tuple(
            rule
            for rule in other.permission_rules
            if rule.action is action and rule not in own.permission_rules
        )

    # The last rule that matches decides: a ``deny`` always holds, and an
    # ``ask`` gives way to the rules of ``own``. ``plan`` refuses anyway, so
    # there an ``ask`` would be looser.
    asks = (
        ()
        if stricter.permission_mode is ExecutionPermissionMode.PLAN
        else added(ExecutionPermissionRuleAction.ASK)
    )
    return replace(
        stricter,
        command_sandbox=own.command_sandbox or other.command_sandbox,
        permission_rules=(
            asks + own.permission_rules + added(ExecutionPermissionRuleAction.DENY)
        ),
    )


def _field_was_set(config: object, field: str) -> bool:
    fields_set = getattr(config, "model_fields_set", None)
    if fields_set is None:
        fields_set = getattr(config, "__fields_set__", ())
    return field in fields_set


__all__ = ["ExecutionSecurityPolicy"]
