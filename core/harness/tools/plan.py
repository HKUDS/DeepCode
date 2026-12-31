"""update_plan — the agent's self-maintained TODO / checklist (C1).

A general agent should decide *how* to work, not follow a code-prescribed
pipeline. This tool lets the model lay out and track its own steps for a
multi-step task: it supplies the full list of steps, each ``pending`` /
``in_progress`` / ``completed``, and calls the tool again to advance progress.
At most one step may be ``in_progress`` at a time.

Pure session state: it records the plan and echoes a rendered checklist back to
the model (and the UI, via the tool card). It never touches the workspace or the
security posture, so it is side-effect-free and auto-allowed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from core.agent_runtime.tools.base import Tool, tool_parameters
from core.events.protocol import PlanStepStatus, parse_plan_update

_STATUSES = tuple(status.value for status in PlanStepStatus)
_GLYPH = {
    PlanStepStatus.PENDING.value: "☐",
    PlanStepStatus.IN_PROGRESS.value: "▶",
    PlanStepStatus.COMPLETED.value: "☑",
}


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "explanation": {
                "type": "string",
                "description": "Optional one-line note about this plan update.",
            },
            "plan": {
                "type": "array",
                "description": "The full list of steps (replaces the previous plan).",
                "items": {
                    "type": "object",
                    "properties": {
                        "step": {"type": "string", "description": "Task step text."},
                        "status": {
                            "type": "string",
                            "enum": list(_STATUSES),
                            "description": "Step status.",
                        },
                    },
                    "required": ["step", "status"],
                },
            },
        },
        "required": ["plan"],
    }
)
class UpdatePlanTool(Tool):
    """The agent's own TODO plan. At most one step may be in_progress."""

    def __init__(
        self, *, visible_tools: Callable[[], Iterable[str]] | None = None
    ) -> None:
        self._plan: list[dict[str, str]] = []
        # Live view of the names the model can see (registry.tool_names), used
        # by the advisory membership screen; None disables the screen.
        self._visible_tools = visible_tools

    @property
    def name(self) -> str:
        return "update_plan"

    @property
    def description(self) -> str:
        return (
            "Maintain a short TODO plan for a multi-step task. Provide the full "
            "list of steps (each with status pending | in_progress | completed) "
            "and an optional one-line explanation; call again to update "
            "progress. At most one step may be in_progress at a time. Use it to "
            "plan and track your own work on non-trivial tasks."
        )

    @property
    def read_only(self) -> bool:
        # No workspace / security side effects — benign, must not be gated.
        return True

    @property
    def plan(self) -> list[dict[str, str]]:
        """The current plan (for a UI to render)."""
        return list(self._plan)

    async def execute(self, **kwargs: Any) -> Any:
        try:
            update = parse_plan_update(kwargs)
        except ValueError as exc:
            return f"Error: {exc}"

        self._plan = [
            {"step": item.step, "status": item.status.value} for item in update.plan
        ]
        return self._render(update.explanation or "") + self._screen()

    def _screen(self) -> str:
        """Advisory line when a step names a tool this session does not expose.

        The plan-membership proxy (see plan_screen): a signal only — the plan
        is kept as written and the call is never refused. Never raises: a
        screen must not break the plan tool.
        """
        if self._visible_tools is None or not self._plan:
            return ""
        try:
            from core.harness.plan_screen import screen_plan

            findings = screen_plan(
                (step["step"] for step in self._plan),
                self._visible_tools() or (),
            )
        except Exception:  # noqa: BLE001 — screening must never break the plan tool
            return ""
        if not findings:
            return ""
        lines = [
            "",
            "Advisory — plan names tool(s) outside this session's tool set:",
        ]
        lines.extend(f"- {finding['reason']}" for finding in findings)
        return "\n".join(lines)

    def _render(self, explanation: str) -> str:
        done = sum(1 for s in self._plan if s["status"] == "completed")
        head = f"Plan updated ({done}/{len(self._plan)} done)"
        if explanation:
            head += f" — {explanation}"
        body = "\n".join(f"{_GLYPH[s['status']]} {s['step']}" for s in self._plan)
        return f"{head}\n{body}"
