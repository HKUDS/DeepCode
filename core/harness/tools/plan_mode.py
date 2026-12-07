"""Enter/exit plan mode from the model's side.

Plan mode is a permission posture: exploration is read-only, and the model
hands back a plan before changing anything. The tools only flip the session
controller; the permission engine does the enforcement.
"""

from __future__ import annotations

from typing import Any

from core.agent_runtime.tools.base import Tool, tool_parameters
from core.harness.plan_mode import PlanModeController
from core.harness.permissions import PermissionMode


@tool_parameters({"type": "object", "properties": {}, "required": []})
class EnterPlanModeTool(Tool):
    """Ask the session to switch to plan mode."""

    def __init__(self, controller: PlanModeController) -> None:
        self._controller = controller

    @property
    def name(self) -> str:
        return "enter_plan_mode"

    @property
    def description(self) -> str:
        return (
            "Switch to plan mode before a non-trivial change. In plan mode "
            "only read-only exploration is allowed; produce a decision-complete "
            "plan, then call exit_plan_mode. Use it when the task needs design "
            "decisions rather than immediate edits."
        )

    @property
    def read_only(self) -> bool:
        # It only tightens permissions; it never touches the workspace.
        return True

    async def execute(self, **kwargs: Any) -> Any:
        if not self._controller.enter():
            return "Already in plan mode. Explore read-only and finish with a plan."
        return (
            "Entered plan mode. Mutating tools are denied until exit_plan_mode. "
            "Explore the workspace read-only, then return a decision-complete plan."
        )


@tool_parameters({"type": "object", "properties": {}, "required": []})
class ExitPlanModeTool(Tool):
    """Leave a plan mode the model entered, restoring the previous posture."""

    def __init__(self, controller: PlanModeController) -> None:
        self._controller = controller

    @property
    def name(self) -> str:
        return "exit_plan_mode"

    @property
    def description(self) -> str:
        return (
            "Leave plan mode and restore the permission mode the session had "
            "before enter_plan_mode. Use it after presenting the plan. If the "
            "user started the session in plan mode, this tool is refused."
        )

    @property
    def read_only(self) -> bool:
        # Restores a posture the session already had; it does not grant a new
        # privilege beyond that. A session-imposed plan mode is not left.
        return True

    async def execute(self, **kwargs: Any) -> Any:
        if self._controller.mode is not PermissionMode.PLAN:
            return "Not in plan mode."
        previous = self._controller.exit()
        if previous is None:
            return (
                "Error: plan mode was set by the session, not by enter_plan_mode; "
                "it stays in effect until the user changes it."
            )
        return f"Exited plan mode; restored `{previous.value}` permissions."


__all__ = ["EnterPlanModeTool", "ExitPlanModeTool"]
