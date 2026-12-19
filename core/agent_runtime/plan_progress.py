# -*- coding: utf-8 -*-
"""Advisory nudges when the agent's ``update_plan`` checklist goes stale.

``update_plan`` is the only place the model records progress, and the client
renders that checklist live. Models (DeepSeek included) tend to call it once
at the start and once at the end, so the user sees "Plan 0/5" until the turn
is already over. This tracker watches how many tool calls have run since the
last plan update and, when the plan still names an ``in_progress`` step,
injects one short reminder to advance it.

It is advisory only: it never edits the plan, never blocks a tool, and fires
at most twice per distinct plan revision so a model that ignores it does not
get a reminder on every batch.
"""

from __future__ import annotations

from typing import Any, Iterable

DEFAULT_STALE_TOOL_CALLS = 5
_MAX_NUDGES_PER_PLAN = 2
_PLAN_TOOLS = frozenset({"update_plan", "plan"})


def _plan_steps(plan: Iterable[dict[str, str]] | None) -> tuple[tuple[str, str], ...]:
    steps: list[tuple[str, str]] = []
    for step in plan or ():
        if not isinstance(step, dict):
            continue
        steps.append((str(step.get("step", "")), str(step.get("status", ""))))
    return tuple(steps)


def _tool_name(call: Any) -> str:
    return str(getattr(call, "name", "") or "").lower()


class PlanProgressNudge:
    """Remind the model to advance a checklist that has stopped moving."""

    def __init__(self, threshold: int = DEFAULT_STALE_TOOL_CALLS) -> None:
        self.threshold = max(1, int(threshold))
        self._calls_since_plan = 0
        self._nudged_plan: tuple[tuple[str, str], ...] | None = None
        self._nudges_for_plan = 0
        # A plan left in the tool from an earlier turn is not this run's work:
        # stay quiet until the model actually writes a plan in this run.
        self._armed = False

    def observe(
        self,
        tool_calls: Iterable[Any],
        plan: Iterable[dict[str, str]] | None,
    ) -> str | None:
        """Observe one executed batch; return a reminder or ``None``."""
        calls = list(tool_calls)
        steps = _plan_steps(plan)
        if not steps:
            return None

        # An explicit plan call is the model doing the right thing: restart
        # the clock and let the next revision earn its own nudges.
        if any(_tool_name(call) in _PLAN_TOOLS for call in calls):
            self._armed = True
            self._calls_since_plan = 0
            self._nudged_plan = None
            self._nudges_for_plan = 0
            return None

        if not self._armed:
            return None

        self._calls_since_plan += len(calls)
        if self._calls_since_plan < self.threshold:
            return None

        in_progress = [step for step, status in steps if status == "in_progress"]
        if not in_progress:
            return None
        if steps == self._nudged_plan and self._nudges_for_plan >= _MAX_NUDGES_PER_PLAN:
            return None

        self._calls_since_plan = 0
        self._nudged_plan = steps
        self._nudges_for_plan += 1
        step = in_progress[0] or "the current step"
        return (
            f"Plan checkpoint: the checklist still marks “{step}” as in_progress "
            f"after {self.threshold}+ tool calls. If that step is finished, call "
            "update_plan now — mark it completed, mark the next step in_progress, "
            "and leave the rest unchanged. Update incrementally; do not batch the "
            "remaining steps into one final call."
        )
