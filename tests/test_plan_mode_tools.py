"""Plan-mode enter/exit tools and their permission posture."""

from __future__ import annotations

import pytest

from core.harness.permissions import (
    PermissionDecision,
    PermissionEngine,
    PermissionMode,
)
from core.harness.plan_mode import PlanModeController
from core.harness.tools import default_coding_tools
from core.harness.tools.plan_mode import EnterPlanModeTool, ExitPlanModeTool


def _controller(mode: PermissionMode = PermissionMode.DEFAULT):
    engine = PermissionEngine(mode=mode)
    changes: list[tuple[PermissionMode, PermissionMode]] = []
    controller = PlanModeController(
        engine,
        on_change=lambda before, after: changes.append((before, after)),
    )
    return engine, controller, changes


def test_enter_and_exit_restore_the_previous_mode():
    engine, controller, changes = _controller(PermissionMode.DEFAULT)

    assert controller.enter() is True
    assert engine.mode is PermissionMode.PLAN
    assert controller.entered_by_tool is True

    assert controller.exit() is PermissionMode.DEFAULT
    assert engine.mode is PermissionMode.DEFAULT
    assert controller.entered_by_tool is False
    assert changes == [
        (PermissionMode.DEFAULT, PermissionMode.PLAN),
        (PermissionMode.PLAN, PermissionMode.DEFAULT),
    ]


def test_entering_twice_is_idempotent():
    engine, controller, _ = _controller(PermissionMode.DEFAULT)

    assert controller.enter() is True
    assert controller.enter() is False
    assert engine.mode is PermissionMode.PLAN


def test_exit_refuses_a_session_imposed_plan_mode():
    engine, controller, _ = _controller(PermissionMode.PLAN)

    assert controller.exit() is None
    assert engine.mode is PermissionMode.PLAN


def test_plan_mode_denies_writes_but_allows_the_control_tools():
    engine, _, _ = _controller(PermissionMode.PLAN)

    denied, reason = engine.evaluate_tool("write", {"file_path": "x"}, read_only=False)
    assert denied is PermissionDecision.DENY
    assert "plan mode" in reason

    allowed, _ = engine.evaluate_tool("enter_plan_mode", {}, read_only=True)
    assert allowed is PermissionDecision.ALLOW
    allowed, _ = engine.evaluate_tool("exit_plan_mode", {}, read_only=True)
    assert allowed is PermissionDecision.ALLOW


def test_tools_are_registered_only_when_a_controller_is_given(tmp_path):
    _, controller, _ = _controller()

    without = default_coding_tools(str(tmp_path))
    assert "enter_plan_mode" not in without.tool_names
    assert "exit_plan_mode" not in without.tool_names

    with_controller = default_coding_tools(
        str(tmp_path), plan_mode_controller=controller
    )
    assert "enter_plan_mode" in with_controller.tool_names
    assert "exit_plan_mode" in with_controller.tool_names


@pytest.mark.asyncio
async def test_tool_messages_are_actionable():
    _, controller, _ = _controller()

    enter = EnterPlanModeTool(controller)
    exit_tool = ExitPlanModeTool(controller)

    first = await enter.execute()
    assert "Entered plan mode" in first
    second = await exit_tool.execute()
    assert "restored `default`" in second

    again = await exit_tool.execute()
    assert again == "Not in plan mode."


@pytest.mark.asyncio
async def test_a_session_imposed_plan_mode_is_not_exited_by_the_tool():
    _, controller, _ = _controller(PermissionMode.PLAN)

    result = await ExitPlanModeTool(controller).execute()

    assert result.startswith("Error: plan mode was set by the session")
    assert controller.mode is PermissionMode.PLAN
