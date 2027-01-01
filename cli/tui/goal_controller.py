"""TUI commands for the shared Thread Goal extension."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.application.errors import ApplicationError
from core.config import ConfigError
from core.domain.message_provenance import ClientSurface
from core.domain.thread_goal import (
    GoalCheck,
    GoalOutcome,
    ThreadGoal,
    ThreadGoalStatus,
)

if TYPE_CHECKING:
    from cli.tui.app import TuiApp


# Actions that take no argument; with trailing text the line is an objective.
_BARE_ACTIONS = frozenset(
    {"show", "status", "wait", "pause", "resume", "continue", "clear"}
)
_WAIT_POLL_SECONDS = 0.25
# "/goal checks ..." manages the checklist only in these forms; any other
# text after "checks" is an objective that starts with that word.
_CHECKS_ACTIONS = frozenset({"", "show", "confirm", "dismiss", "clear"})


@dataclass(frozen=True, slots=True)
class GoalCommandResult:
    message: str
    refresh_session: bool = False


class TuiGoalController:
    """Translate explicit `/goal` commands without owning another runtime."""

    def __init__(self, owner: TuiApp) -> None:
        self.owner = owner
        # The proposal last shown to the user, per Goal: confirming approves
        # exactly that list, never one the agent replaced since.
        self._shown_proposals: dict[str, tuple[GoalCheck, ...]] = {}

    async def execute(self, raw: str) -> GoalCommandResult:
        action, _separator, remainder = raw.strip().partition(" ")
        normalized = action.casefold()
        if normalized in _BARE_ACTIONS and remainder.strip():
            # These actions take no argument, so "/goal clear out the dead
            # flags" is an objective that happens to start with a keyword.
            # Treating it as "clear" silently discarded the current Goal.
            normalized = "set"
            remainder = raw.strip()
        try:
            if normalized == "checks":
                checks_action, _sep, checks_rest = remainder.strip().partition(" ")
                checks_action = checks_action.casefold()
                if checks_action == "add" and checks_rest.strip():
                    return self._add_check(checks_rest.strip())
                if checks_action in _CHECKS_ACTIONS and not checks_rest.strip():
                    return self._checks(checks_action)
                normalized = "set"
                remainder = raw.strip()
            if not action or normalized in {"show", "status"}:
                return self._status()
            if normalized == "wait":
                return await self._wait()
            if normalized == "pause":
                return self._pause()
            if normalized == "resume":
                return self._resume()
            if normalized == "continue":
                return self._continue()
            if normalized == "clear":
                return self._clear()
            if normalized == "edit":
                return self._edit(remainder, resume=False)
            if normalized == "reopen":
                return self._edit(remainder, resume=True)
            objective = (
                remainder.strip() if normalized in {"set", "start"} else raw.strip()
            )
            if not objective:
                return GoalCommandResult(self._usage())
            return self._create(objective)
        except (ApplicationError, ConfigError, OSError, ValueError) as exc:
            return GoalCommandResult(f"Goal error: {exc}")

    def close(self) -> None:
        """The Goal extension is owned by the shared Application."""

    def _status(self) -> GoalCommandResult:
        application, thread_id = self._context()
        goal, outcome, reviews = application.goals.read_state(thread_id, limit=1)
        if self._was_taken_back(outcome):
            goal, outcome, reviews = (
                replace(goal, status=ThreadGoalStatus.PAUSED),
                None,
                (),
            )
        text = self._format(goal, outcome)
        if goal is not None:
            text += "\n" + self._show_checks(goal)
        if reviews:
            text += "\n" + self._format_review(reviews[-1])
        return GoalCommandResult(text)

    def _checks(self, action: str) -> GoalCommandResult:
        application, thread_id = self._context()
        current = self._required(application, thread_id)
        if action in {"", "show"}:
            return GoalCommandResult(self._show_checks(current))
        if action == "confirm":
            if not current.proposed_checks:
                return GoalCommandResult("no proposed checks to confirm")
            if self._shown_proposals.get(current.id) != current.proposed_checks:
                return GoalCommandResult(
                    self._show_checks(current)
                    + "\nThis is the current proposal. Check it, then enter "
                    "/goal checks confirm again to use it."
                )
            updated = application.goals.confirm_checks(
                thread_id,
                expected_goal_id=current.id,
                checks=current.proposed_checks,
            )
            return GoalCommandResult(
                self._format_checks(updated)
                + "\nDeepCode runs these commands whenever the Goal is claimed complete."
            )
        if action == "dismiss":
            updated = application.goals.dismiss_proposed_checks(
                thread_id, expected_goal_id=current.id
            )
            return GoalCommandResult(self._show_checks(updated))
        updated = application.goals.confirm_checks(
            thread_id, expected_goal_id=current.id, checks=()
        )
        return GoalCommandResult(self._format_checks(updated))

    def _add_check(self, command: str) -> GoalCommandResult:
        from cli.goal_runner import check_requirement, parse_check_command

        application, thread_id = self._context()
        current = self._required(application, thread_id)
        check = GoalCheck(
            requirement=check_requirement("The command exits 0", command),
            command=parse_check_command(command),
        )
        updated = application.goals.confirm_checks(
            thread_id,
            expected_goal_id=current.id,
            checks=(*current.checks, check),
        )
        return GoalCommandResult(self._format_checks(updated))

    def _show_checks(self, goal: ThreadGoal) -> str:
        """The checklist as shown to the user, remembering the proposal seen."""

        self._shown_proposals[goal.id] = goal.proposed_checks
        return self._format_checks(goal)

    @staticmethod
    def _format_checks(goal: ThreadGoal) -> str:
        def lines(checks: tuple[GoalCheck, ...]) -> list[str]:
            return [
                f"  - {check.requirement}"
                + (f" — `{' '.join(check.command)}`" if check.command else "")
                for check in checks
            ]

        parts = []
        if goal.checks:
            parts.append(
                "Checks (DeepCode runs the commands before accepting completion):"
            )
            parts.extend(lines(goal.checks))
        else:
            parts.append("Checks: none confirmed")
        if goal.proposed_checks:
            parts.append(
                "Proposed by the agent (/goal checks confirm to use them, "
                "/goal checks dismiss to drop them):"
            )
            parts.extend(lines(goal.proposed_checks))
        return "\n".join(parts)

    @staticmethod
    def _format_review(review: dict) -> str:
        result = str(review.get("result") or "")
        stage = {
            "rule": "rule check",
            "checks": "confirmed checks",
            "reviewer": "independent review",
        }.get(str(review.get("stage") or ""), str(review.get("stage") or ""))
        lines = [f"Latest completion check: {result} ({stage})"]
        summary = str(review.get("summary") or review.get("justification") or "")
        if summary:
            lines.append(f"  {summary.splitlines()[0]}")
        for entry in review.get("requirements") or ():
            lines.append(f"  [{entry.get('finding')}] {entry.get('requirement')}")
        for run in review.get("checks") or ():
            code = run.get("exitCode")
            status = "passed" if code == 0 else (run.get("problem") or f"exit {code}")
            lines.append(f"  [{status}] {' '.join(run.get('command') or ())}")
        return "\n".join(lines)

    def _pause(self) -> GoalCommandResult:
        application, thread_id = self._context()
        current = self._required(application, thread_id)
        paused = application.goals.pause(
            thread_id,
            expected_goal_id=current.id,
        )
        return GoalCommandResult(self._format(paused), refresh_session=True)

    def _resume(self) -> GoalCommandResult:
        application, thread_id = self._context()
        current = self._required(application, thread_id)
        if current.status is ThreadGoalStatus.ACTIVE:
            return GoalCommandResult("the Session Goal is already active")
        resumed = application.goals.resume(
            thread_id,
            expected_goal_id=current.id,
            client_surface=ClientSurface.CLI,
        )
        return GoalCommandResult(
            self._format(resumed)
            + "\nGoal resumed on the shared ordinary-Turn runtime."
        )

    def _continue(self) -> GoalCommandResult:
        application, thread_id = self._context()
        current = self._required(application, thread_id)
        result = application.goals.continue_goal(
            thread_id,
            expected_goal_id=current.id,
            client_surface=ClientSurface.CLI,
        )
        message = (
            "Goal continuation started on the shared ordinary-Turn runtime."
            if result.disposition.value == "started"
            else f"Goal is already running in Turn {result.turn_id}."
        )
        return GoalCommandResult(
            self._format(result.goal) + f"\n{message}",
            refresh_session=True,
        )

    def _clear(self) -> GoalCommandResult:
        application, thread_id = self._context()
        current = self._required(application, thread_id)
        application.goals.clear(
            thread_id,
            expected_goal_id=current.id,
        )
        return GoalCommandResult(
            "Session Goal cleared; conversation history was preserved.",
            refresh_session=True,
        )

    def _edit(self, objective: str, *, resume: bool) -> GoalCommandResult:
        application, thread_id = self._context()
        current = self._required(application, thread_id)
        clean = objective.strip() or current.objective
        updated = application.goals.edit(
            thread_id,
            expected_goal_id=current.id,
            objective=clean,
            token_budget=current.token_budget,
            skill_ids=current.skill_ids,
            continue_work=True,
            client_surface=ClientSurface.CLI,
        )
        if resume and updated.status is not ThreadGoalStatus.ACTIVE:
            updated = application.goals.resume(
                thread_id,
                expected_goal_id=updated.id,
                client_surface=ClientSurface.CLI,
            )
        return GoalCommandResult(
            self._format(updated)
            + "\nGoal saved with the same identity; active work sees the update."
        )

    def _create(self, objective: str) -> GoalCommandResult:
        application, thread_id = self._context()
        existing = application.goals.read(thread_id)
        if existing is not None:
            return GoalCommandResult(
                "this Session already has a Goal; use /goal edit, /goal "
                "resume, /goal reopen, or /goal clear"
            )
        self.owner.bridge.set_title_from(objective)
        selected_skills = tuple(self.owner.selected_skill_ids)
        created = application.goals.create(
            thread_id,
            objective=objective,
            skill_ids=selected_skills,
            start=True,
            client_surface=ClientSurface.CLI,
        )
        self.owner.selected_skill_ids.clear()
        return GoalCommandResult(
            self._format(created)
            + "\nGoal started on the shared ordinary-Turn runtime."
        )

    async def _wait(self) -> GoalCommandResult:
        application, thread_id = self._context()
        current = self._required(application, thread_id)
        stopped = False
        try:
            while current.status is ThreadGoalStatus.ACTIVE:
                await asyncio.sleep(_WAIT_POLL_SECONDS)
                # Off the event loop: a slow service must not freeze the UI.
                current = (
                    await asyncio.to_thread(application.goals.read, thread_id)
                    or current
                )
            # Goal completion can be persisted by a tool before its deciding
            # Turn has emitted and rendered the final tool/result events.
            await self.owner.thread_client.wait_until_idle()
        except asyncio.CancelledError:
            # Ctrl-C while waiting: the TUI cancels the running command (see
            # TuiApp._run_line). Stop waiting; the Goal itself keeps running.
            task = asyncio.current_task()
            if task is None or not task.cancelling():
                raise
            task.uncancel()
            stopped = True
        # Report the Goal as it is now, with its own outcome: the last poll
        # may be stale by the time the Turn has gone idle.
        latest, outcome = application.goals.read_with_outcome(thread_id)
        if latest is not None:
            current = latest
        if self._was_taken_back(outcome):
            current, outcome = replace(current, status=ThreadGoalStatus.PAUSED), None
        suffix = (
            "\nStopped waiting; the Goal remains active."
            if stopped and current.status is ThreadGoalStatus.ACTIVE
            else ""
        )
        return GoalCommandResult(
            self._format(current, outcome) + suffix,
            refresh_session=True,
        )

    def _was_taken_back(self, outcome: GoalOutcome | None) -> bool:
        """Whether /rewind put away the Turn that ended the Goal. It is not
        ended then, but waits to be resumed."""

        if outcome is None or outcome.decided_by_turn_id is None:
            return False
        turns = self.owner.thread_client.list_turns()
        return all(turn.id != outcome.decided_by_turn_id for turn in turns)

    def _context(self):
        return (
            self.owner.thread_client,
            self.owner.thread_client.session_id,
        )

    @staticmethod
    def _required(
        application,
        thread_id: str,
    ) -> ThreadGoal:
        goal = application.goals.read(thread_id)
        if goal is None:
            raise ValueError("no Goal is attached to this Session")
        return goal

    @staticmethod
    def _usage() -> str:
        return (
            "usage: /goal <text> | set <text> | show | edit <text> | pause | "
            "resume | continue | wait | reopen [text] | clear | "
            "checks [confirm | dismiss | clear | add <command>]"
        )

    @staticmethod
    def _format(
        goal: ThreadGoal | None,
        outcome: GoalOutcome | None = None,
    ) -> str:
        if goal is None:
            return "no Goal is attached to this Session"
        budget = f"/{goal.token_budget}" if goal.token_budget is not None else ""
        lines = [
            f"Goal {goal.status.value} · {goal.id} · "
            f"tokens {goal.tokens_used}{budget} · "
            f"time {goal.time_used_seconds}s",
            goal.objective,
        ]
        if outcome is not None:
            lines.append(f"Reason: {outcome.reason}")
            if outcome.decided_by_turn_id is not None:
                lines.append(f"Deciding Turn: {outcome.decided_by_turn_id}")
        return "\n".join(lines)


__all__ = ["GoalCommandResult", "TuiGoalController"]
