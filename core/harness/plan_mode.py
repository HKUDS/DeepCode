"""Session-scoped plan-mode switching for the enter/exit tools.

The permission engine already understands ``PermissionMode.PLAN``: mutating
tools are denied there. What was missing was a way for the model to *ask* for
that posture and to leave it again. This controller owns that transition and
keeps a stack, so exiting restores exactly the mode the session had before.

A session that started in plan mode (the user chose it) has an empty stack;
``exit`` refuses to change it. Only a mode the model entered can be left.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from loguru import logger

from core.harness.permissions import PermissionMode


class PlanModeController:
    """Mutable plan-mode state layered over a permission engine."""

    def __init__(
        self,
        engine: Any,
        *,
        on_change: Callable[[PermissionMode, PermissionMode], None] | None = None,
    ) -> None:
        self._engine = engine
        self._stack: list[PermissionMode] = []
        self._on_change = on_change

    @property
    def mode(self) -> PermissionMode:
        return self._engine.mode

    @property
    def entered_by_tool(self) -> bool:
        return bool(self._stack)

    def enter(self) -> bool:
        """Switch to plan mode; returns False when already there."""
        if self._engine.mode is PermissionMode.PLAN:
            return False
        previous = self._engine.mode
        self._stack.append(previous)
        self._engine.mode = PermissionMode.PLAN
        self._changed(previous, PermissionMode.PLAN)
        return True

    def exit(self) -> PermissionMode | None:
        """Restore the previous mode, or None when the session imposed plan."""
        if self._engine.mode is not PermissionMode.PLAN:
            return None
        if not self._stack:
            return None
        previous = self._stack.pop()
        self._engine.mode = previous
        self._changed(PermissionMode.PLAN, previous)
        return previous

    def _changed(self, before: PermissionMode, after: PermissionMode) -> None:
        logger.info("permission mode changed: {} -> {}", before.value, after.value)
        if self._on_change is None:
            return
        try:
            self._on_change(before, after)
        except Exception:  # noqa: BLE001 - a UI observer must not block the mode change
            logger.exception("plan-mode change observer failed")


__all__ = ["PlanModeController"]
