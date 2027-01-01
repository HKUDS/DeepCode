"""Thin Thread Goal extension over the ordinary Turn lifecycle."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import StrEnum
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

from core.agent_runtime.goal_runtime import (
    GOAL_TOOL_NAMES,
    GoalRuntimeContext,
    GoalRuntimeHandler,
)
from core.application.errors import (
    ConflictError,
    GoalNotFoundError,
    InvalidArgumentError,
    TurnAlreadyRunningError,
    TurnNotFoundError,
)
from core.application.goal_turn_port import GoalTurnAssociation, GoalTurnPort
from core.application.views import thread_goal_view
from core.domain.item import Item, ItemKind, ItemStatus
from core.domain.message_provenance import (
    ClientSurface,
    GoalPrompt,
    TurnInputSource,
    goal_prompt,
)
from core.domain.thread_goal import (
    GOAL_OBJECTIVE_INPUT_MAX_CHARS,
    GOAL_OUTCOME_EVIDENCE_MAX_ITEMS,
    GOAL_OUTCOME_EVIDENCE_SUMMARY_MAX_CHARS,
    GOAL_OUTCOME_REASON_MAX_CHARS,
    KEEP_TIME_BUDGET,
    GoalCheck,
    GoalEvidenceRef,
    GoalOutcome,
    ThreadGoal,
    ThreadGoalStatus,
    validate_goal_checks,
)
from core.domain.turn import Turn, TurnStatus
from core.sessions.thread_goal_store import (
    ThreadGoalConflictError,
    ThreadGoalIdentityRetiredError,
    ThreadGoalRecord,
    ThreadGoalStore,
)
from core.skills.models import MAX_SELECTED_SKILLS, SkillSelection

if TYPE_CHECKING:
    from core.agent_runtime.goal_verifier import GoalCompletionRequest


logger = logging.getLogger(__name__)
# Without a token budget, only the model's update_goal ends a Goal. A model
# that never calls it must not open Turns forever, so after this many
# continuations in a row that nobody asked for, the Goal waits for the user.
GOAL_UNATTENDED_CONTINUATION_LIMIT = 20
# Automatic Turns in a row in which no step succeeded (no tool calls at all,
# or every step failed or was declined) before the Goal is stopped as
# blocked, budget or not (Codex's rule).
GOAL_STALLED_TURN_LIMIT = 3
_EVIDENCE_KINDS = frozenset(
    {
        ItemKind.TOOL_CALL,
        ItemKind.COMMAND_EXECUTION,
        ItemKind.FILE_CHANGE,
        ItemKind.DIFF,
        ItemKind.TEST_RESULT,
        ItemKind.ARTIFACT,
    }
)
# A finished file change: the agent got on with the work.
_CHANGE_KINDS = frozenset({ItemKind.FILE_CHANGE, ItemKind.DIFF})
# A recorded result. Anything else is a call still in flight.
_SETTLED_STATUSES = frozenset(
    {ItemStatus.COMPLETED, ItemStatus.FAILED, ItemStatus.DECLINED}
)

GoalUpdateSink = Callable[[str, ThreadGoal | None], None]
GoalLifecycleSink = Callable[[str, str, dict[str, Any]], None]
GoalContinuationGuard = Callable[[ThreadGoal], None]
# Says whether something that runs Goals without anyone watching (an
# Automation) owns this Goal.
GoalUnattendedOwner = Callable[[ThreadGoal], bool]


def _is_goal_bookkeeping(item: Item) -> bool:
    name = str(item.payload.get("name") or "").strip().lower()
    return item.kind is ItemKind.TOOL_CALL and name in GOAL_TOOL_NAMES


def _goal_work(items: Iterable[Item]) -> list[Item]:
    """A Turn's work that can back a Goal decision, oldest first.

    Items of the evidence kinds, without the Goal tools' own calls: reading
    or updating the Goal is bookkeeping, not work.
    """
    return [
        item
        for item in sorted(items, key=lambda candidate: candidate.ordinal)
        if item.kind in _EVIDENCE_KINDS and not _is_goal_bookkeeping(item)
    ]


def _evidence_summary(item: Item) -> str:
    return (item.summary.strip() or item.kind.value.replace("_", " "))[
        :GOAL_OUTCOME_EVIDENCE_SUMMARY_MAX_CHARS
    ]


def _checklist_section(goal: ThreadGoal) -> str:
    """What the continuation prompt says about the Goal's checklist."""

    if goal.checks:
        lines = [
            "The user confirmed this checklist. When you claim completion, "
            "DeepCode runs each command itself in the workspace, with your "
            "command rights, and turns the claim back if one does not exit 0:"
        ]
        for check in goal.checks:
            command = (
                f" — `{' '.join(check.command)}`"
                if check.command
                else " — no command: show it in your own audit"
            )
            lines.append(f"- {check.requirement}{command}")
        lines.append(
            "Make the work pass them; never change a check or what it tests "
            "to make it pass."
        )
        return "\n".join(lines)
    if goal.proposed_checks:
        return (
            "Your proposed checklist is waiting for the user to confirm it. "
            "Keep working meanwhile; propose again only if the Goal changed."
        )
    if goal.checks_dismissed:
        return (
            "The user dismissed your proposed checklist. Do not propose "
            "another unless the user asks for one."
        )
    return (
        "The Goal has no checklist yet. Early in this Turn, once you know the "
        "project, call propose_goal_checks with the Goal's requirements, each "
        "with the command that proves it where one exists (an argument list "
        "run in the workspace without a shell, such as "
        '["python", "-m", "pytest", "-q", "tests/test_cart.py"]). The user '
        "confirms the list; then DeepCode runs those commands whenever you "
        "claim completion. Keep working on the Goal after proposing."
    )


class GoalContinueDisposition(StrEnum):
    STARTED = "started"
    ALREADY_RUNNING = "alreadyRunning"


@dataclass(frozen=True, slots=True)
class GoalContinueResult:
    goal: ThreadGoal
    disposition: GoalContinueDisposition
    turn_id: str


class GoalContinuationRejected(ConflictError):
    """A durable owner or settlement invariant prevents continuation."""


class GoalIdentityRetiredError(ConflictError):
    """A caller-owned Goal was explicitly cleared and cannot be recreated."""


class GoalExtension(GoalRuntimeHandler):
    """Persist one optional Goal and react to ordinary Turn lifecycle events."""

    def __init__(
        self,
        store: ThreadGoalStore,
        turns: GoalTurnPort,
        *,
        update_sink: GoalUpdateSink | None = None,
        lifecycle_sink: GoalLifecycleSink | None = None,
    ) -> None:
        self.store = store
        self.turns = turns
        self._update_sink = update_sink
        self._lifecycle_sink = lifecycle_sink
        self._locks_guard = threading.Lock()
        self._locks: dict[str, threading.RLock] = {}
        self._continuation_guards: list[GoalContinuationGuard] = []
        self._unattended_owners: list[GoalUnattendedOwner] = []
        # Goals left active at a restart only for a Turn the user had queued:
        # that Turn runs, then the Goal pauses instead of continuing alone.
        self._pause_after_queued: set[str] = set()
        self._continuation_template = (
            files("core.application.goal_prompts")
            .joinpath("continuation.md")
            .read_text(encoding="utf-8")
            .strip()
        )

    def add_unattended_owner(self, owner: GoalUnattendedOwner) -> None:
        self._unattended_owners.append(owner)

    def _runs_unattended(self, goal: ThreadGoal) -> bool:
        for owner in tuple(self._unattended_owners):
            try:
                if owner(goal):
                    return True
            except Exception:
                logger.warning("Could not ask who owns Goal %s", goal.id, exc_info=True)
        return False

    def add_continuation_guard(self, guard: GoalContinuationGuard) -> None:
        """Register an owner policy without coupling Goal to that owner."""

        if guard not in self._continuation_guards:
            self._continuation_guards.append(guard)

    def read(self, thread_id: str) -> ThreadGoal | None:
        return self.store.read(thread_id)

    def is_turn_accounted(
        self,
        thread_id: str,
        *,
        goal_id: str,
        turn_id: str,
    ) -> bool:
        """Report whether Goal usage settlement for a Turn is durable."""

        return self.store.has_turn_settlement(
            thread_id,
            goal_id=goal_id,
            turn_id=turn_id,
        )

    def execution_settled(self, goal: ThreadGoal, outcome: GoalOutcome | None) -> bool:
        """A terminal Goal is ready only after its deciding Turn is accounted.

        ``outcome`` is the one read with ``goal`` (see read_with_outcome): read
        again, a reopened Goal has none and its running Turn looked settled.
        """
        if goal.status is ThreadGoalStatus.ACTIVE:
            return False
        deciding_turn_id = outcome.decided_by_turn_id if outcome else None
        if deciding_turn_id is None:
            return True
        try:
            turn = self.turns.read(deciding_turn_id).turn
        except TurnNotFoundError:
            return True
        return turn.status.is_terminal and self.is_turn_accounted(
            goal.thread_id, goal_id=goal.id, turn_id=turn.id
        )

    def are_turns_accounted(
        self,
        thread_id: str,
        *,
        goal_id: str,
        turn_ids: tuple[str, ...],
    ) -> bool:
        return self.store.has_turn_settlements(
            thread_id,
            goal_id=goal_id,
            turn_ids=turn_ids,
        )

    def read_outcome(self, thread_id: str) -> GoalOutcome | None:
        return self.read_with_outcome(thread_id)[1]

    def read_with_outcome(
        self, thread_id: str
    ) -> tuple[ThreadGoal | None, GoalOutcome | None]:
        """The Goal and its outcome from one ledger read, so they agree.

        Read apart, a Turn settling in between paired an active Goal with
        the outcome that Turn had just recorded.
        """
        record = self.store.read_record(thread_id)
        return record.goal, self._with_evidence(record.outcome)

    def _with_evidence(self, outcome: GoalOutcome | None) -> GoalOutcome | None:
        if outcome is None or outcome.decided_by_turn_id is None:
            return outcome
        try:
            snapshot = self.turns.read(outcome.decided_by_turn_id)
        except TurnNotFoundError as exc:
            logger.info(
                "Goal outcome Turn %s is unavailable: %s",
                outcome.decided_by_turn_id,
                exc,
            )
            return outcome
        # The deciding Turn's latest settled work, chosen as the completion
        # check chooses (see ``completion_request``).
        settled = [
            item
            for item in _goal_work(snapshot.items)
            if item.status in _SETTLED_STATUSES
        ]
        evidence = tuple(
            GoalEvidenceRef(
                item_id=item.id,
                turn_id=item.turn_id,
                kind=item.kind.value,
                status=item.status.value,
                summary=_evidence_summary(item),
            )
            for item in settled[-GOAL_OUTCOME_EVIDENCE_MAX_ITEMS:]
        )
        return replace(outcome, evidence_refs=evidence)

    def read_guarded(self, thread_id: str, directory: Path) -> ThreadGoal | None:
        return self.store.read_guarded(thread_id, directory)

    def read_reviews(
        self, thread_id: str, goal: ThreadGoal | None, *, limit: int = 5
    ) -> tuple[dict[str, Any], ...]:
        """The latest completion reviews of ``goal``, oldest first."""

        if goal is None:
            return ()
        try:
            return self.store.read_reviews(thread_id, goal_id=goal.id, limit=limit)
        except Exception:  # noqa: BLE001 - history is never needed for state
            logger.exception("Goal reviews of %s could not be read", thread_id)
            return ()

    def read_state(
        self, thread_id: str, *, limit: int = 5
    ) -> tuple[ThreadGoal | None, GoalOutcome | None, tuple[dict[str, Any], ...]]:
        goal, outcome = self.read_with_outcome(thread_id)
        return goal, outcome, self.read_reviews(thread_id, goal, limit=limit)

    def confirm_checks(
        self,
        thread_id: str,
        *,
        expected_goal_id: str,
        checks: tuple[GoalCheck, ...],
    ) -> ThreadGoal:
        """The user's checklist: it replaces the confirmed one and the proposal."""

        clean = self._checks(checks)
        return self._update_checks(
            thread_id,
            expected_goal_id=expected_goal_id,
            # Removing every check also means: do not ask for a new list.
            transform=lambda current: current.with_checks(
                checks=clean, proposed_checks=(), dismissed=not clean
            ),
            reason="checks confirmed" if clean else "checks removed",
            source="user",
        )

    def dismiss_proposed_checks(
        self, thread_id: str, *, expected_goal_id: str
    ) -> ThreadGoal:
        return self._update_checks(
            thread_id,
            expected_goal_id=expected_goal_id,
            transform=lambda current: current.with_checks(
                proposed_checks=(), dismissed=True
            ),
            reason="proposed checks dismissed",
            source="user",
        )

    def propose_checks(
        self,
        context: GoalRuntimeContext,
        checks: tuple[GoalCheck, ...],
    ) -> dict[str, Any]:
        """The agent's checklist, kept as a proposal until the user confirms it."""

        clean = self._checks(checks)
        if not clean:
            raise InvalidArgumentError("propose at least one check")
        self._ensure_turn_owns_goal(context)

        def propose(current: ThreadGoal) -> ThreadGoal:
            if current.status is not ThreadGoalStatus.ACTIVE:
                raise ThreadGoalConflictError(
                    f"the Goal is {current.status.value}; checks can be "
                    "proposed only while it is active"
                )
            return current.with_checks(proposed_checks=clean)

        updated = self._update_checks(
            context.thread_id,
            expected_goal_id=context.goal_id,
            transform=propose,
            reason="checks proposed",
            source="agent",
        )
        return {
            "goalId": updated.id,
            "proposed": len(clean),
            "note": (
                "Proposed. The user confirms the checklist; until then DeepCode "
                "does not run it. Keep working on the Goal meanwhile."
            ),
        }

    def _update_checks(
        self,
        thread_id: str,
        *,
        expected_goal_id: str,
        transform: Callable[[ThreadGoal], ThreadGoal],
        reason: str,
        source: str,
    ) -> ThreadGoal:
        with self._lock(thread_id):
            try:
                updated = self.store.update(
                    thread_id,
                    expected_goal_id=expected_goal_id,
                    transform=transform,
                    reason=reason,
                    source=source,
                )
            except ThreadGoalConflictError as exc:
                raise ConflictError(str(exc)) from exc
            self._notify(thread_id, updated)
            return updated

    @staticmethod
    def _checks(checks: Iterable[GoalCheck]) -> tuple[GoalCheck, ...]:
        clean: list[GoalCheck] = []
        for check in checks:
            requirement = " ".join(check.requirement.split())
            command = tuple(check.command)
            try:
                normalized = GoalCheck(requirement=requirement, command=command)
            except ValueError as exc:
                raise InvalidArgumentError(str(exc)) from exc
            if normalized not in clean:
                clean.append(normalized)
        try:
            return validate_goal_checks(tuple(clean))
        except ValueError as exc:
            raise InvalidArgumentError(str(exc)) from exc

    def turn_association(self, thread_id: str) -> GoalTurnAssociation | None:
        record = self.store.read_record(thread_id)
        goal = record.goal
        if goal is None or goal.status is not ThreadGoalStatus.ACTIVE:
            return None
        return GoalTurnAssociation(
            goal_id=goal.id,
            skill_ids=goal.skill_ids,
            turn_settlement_ids=record.turn_settlement_ids,
        )

    @contextmanager
    def turn_submission_scope(
        self,
        thread_id: str,
    ) -> Iterator[GoalTurnAssociation | None]:
        """Freeze Goal association until the proposed Turn has committed.

        The Session file lock is held only across the short SQLite submission
        transaction. This closes clear/replace races without moving Goal state
        into TurnService or introducing an Automation-specific branch.
        """

        with self._lock(thread_id), self.store.guarded_record(thread_id) as record:
            goal = record.goal
            yield (
                GoalTurnAssociation(
                    goal_id=goal.id,
                    skill_ids=goal.skill_ids,
                    turn_settlement_ids=record.turn_settlement_ids,
                )
                if goal is not None and goal.status is ThreadGoalStatus.ACTIVE
                else None
            )

    @contextmanager
    def settlement_scope(self, thread_id: str) -> Iterator[None]:
        """Keep Goal settlement still while a caller reads Goal and Turn state.

        Settling a Turn accounts it and then starts the next continuation, both
        under this lock. A reader outside it can see the Goal between the two
        steps, accounted with nothing running, and take that for an idle Goal.
        """

        with self._lock(thread_id):
            yield

    def create(
        self,
        thread_id: str,
        *,
        objective: str,
        token_budget: int | None = None,
        skill_ids: tuple[str, ...] = (),
        checks: tuple[GoalCheck, ...] = (),
        time_budget_seconds: int | None = None,
        start: bool = True,
        client_surface: ClientSurface = ClientSurface.INTERNAL,
    ) -> ThreadGoal:
        goal = ThreadGoal(
            thread_id=thread_id,
            objective=self._objective(objective),
            token_budget=token_budget,
            time_budget_seconds=time_budget_seconds,
            skill_ids=self._skills(skill_ids),
            checks=self._checks(checks),
        )
        with self._lock(thread_id):
            try:
                created = self.store.create(goal)
            except ThreadGoalConflictError as exc:
                raise ConflictError(str(exc)) from exc
            self._notify(thread_id, created)
            self._emit(
                thread_id,
                "goal.created",
                {"goalId": created.id, "status": created.status.value},
            )
            if start:
                self._continue_if_idle_locked(
                    created,
                    client_surface=client_surface,
                )
            return self.read(thread_id) or created

    def provision(
        self,
        thread_id: str,
        *,
        goal_id: str,
        objective: str,
        token_budget: int | None = None,
        skill_ids: tuple[str, ...] = (),
    ) -> ThreadGoal:
        """Idempotently provision one caller-owned Goal without starting a Turn.

        Callers may persist ``goal_id`` before invoking this method and safely
        retry after a crash. A retry must present the same declarative Goal
        content; a different identity or content fails with a conflict.
        """

        requested = self._caller_owned_goal(
            thread_id,
            goal_id=goal_id,
            objective=objective,
            token_budget=token_budget,
            skill_ids=skill_ids,
        )
        with self._lock(thread_id):
            try:
                provisioned, created = self.store.provision(requested)
            except ThreadGoalIdentityRetiredError as exc:
                raise GoalIdentityRetiredError(str(exc)) from exc
            except ThreadGoalConflictError as exc:
                raise ConflictError(str(exc)) from exc
            if created:
                self._notify(thread_id, provisioned)
                self._emit(
                    thread_id,
                    "goal.created",
                    {
                        "goalId": provisioned.id,
                        "status": provisioned.status.value,
                    },
                )
            return provisioned

    def provision_replacing_completed(
        self,
        thread_id: str,
        *,
        expected_current_goal_id: str,
        goal_id: str,
        objective: str,
        token_budget: int | None = None,
        skill_ids: tuple[str, ...] = (),
    ) -> ThreadGoal:
        """Atomically replace one exact completed Goal with a fresh identity."""

        requested = self._caller_owned_goal(
            thread_id,
            goal_id=goal_id,
            objective=objective,
            token_budget=token_budget,
            skill_ids=skill_ids,
        )
        with self._lock(thread_id):
            try:
                provisioned = self.store.provision_replacing_completed(
                    requested,
                    expected_current_goal_id=expected_current_goal_id,
                )
            except ThreadGoalIdentityRetiredError as exc:
                raise GoalIdentityRetiredError(str(exc)) from exc
            except ThreadGoalConflictError as exc:
                raise ConflictError(str(exc)) from exc
            self._notify(thread_id, provisioned)
            self._emit(
                thread_id,
                "goal.cleared",
                {"goalId": expected_current_goal_id},
            )
            self._emit(
                thread_id,
                "goal.created",
                {
                    "goalId": provisioned.id,
                    "status": provisioned.status.value,
                },
            )
            return provisioned

    def edit(
        self,
        thread_id: str,
        *,
        expected_goal_id: str,
        objective: str,
        token_budget: int | None,
        skill_ids: tuple[str, ...],
        time_budget_seconds: Any = KEEP_TIME_BUDGET,
        continue_work: bool = True,
        client_surface: ClientSurface = ClientSurface.INTERNAL,
    ) -> ThreadGoal:
        clean_objective = self._objective(objective)
        clean_skills = self._skills(skill_ids)
        with self._lock(thread_id):
            try:
                updated = self.store.update(
                    thread_id,
                    expected_goal_id=expected_goal_id,
                    transform=lambda current: current.edit(
                        clean_objective,
                        token_budget=token_budget,
                        skill_ids=clean_skills,
                        time_budget_seconds=time_budget_seconds,
                    ),
                    reason="objective edited",
                    source="user",
                )
            except ThreadGoalConflictError as exc:
                raise ConflictError(str(exc)) from exc
            self._notify(thread_id, updated)
            active = self.turns.executing_for_thread(thread_id)
            injected = False
            if (
                active is not None
                and active.goal_id == updated.id
                and updated.status is ThreadGoalStatus.ACTIVE
            ):
                injected = self.turns.inject_goal_update(
                    active.id,
                    message_id=self._goal_update_message_id(updated),
                    goal_id=updated.id,
                    objective=updated.objective,
                )
            if continue_work and not injected:
                self._continue_if_idle_locked(
                    updated,
                    client_surface=client_surface,
                )
            self._emit(
                thread_id,
                "goal.updated",
                {
                    "goalId": updated.id,
                    "status": updated.status.value,
                    "injectedIntoTurnId": active.id if injected and active else None,
                },
            )
            return updated

    def pause(self, thread_id: str, *, expected_goal_id: str) -> ThreadGoal:
        return self._user_transition(
            thread_id,
            expected_goal_id=expected_goal_id,
            status=ThreadGoalStatus.PAUSED,
            reason="paused by user",
        )

    def resume(
        self,
        thread_id: str,
        *,
        expected_goal_id: str,
        client_surface: ClientSurface = ClientSurface.INTERNAL,
        connection_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> ThreadGoal:
        with self._lock(thread_id):
            updated = self._user_transition_locked(
                thread_id,
                expected_goal_id=expected_goal_id,
                status=ThreadGoalStatus.ACTIVE,
                reason="resumed by user",
            )
            self._continue_if_idle_locked(
                updated,
                client_surface=client_surface,
                connection_id=connection_id,
                model=model,
                reasoning_effort=reasoning_effort,
            )
            return updated

    def clear(self, thread_id: str, *, expected_goal_id: str) -> None:
        with self._lock(thread_id):
            try:
                changed = self.store.clear(
                    thread_id,
                    expected_goal_id=expected_goal_id,
                )
            except ThreadGoalConflictError as exc:
                raise ConflictError(str(exc)) from exc
            if not changed:
                return
            self._notify(thread_id, None)
            self._emit(
                thread_id,
                "goal.cleared",
                {"goalId": expected_goal_id},
            )

    def continue_goal(
        self,
        thread_id: str,
        *,
        expected_goal_id: str,
        client_surface: ClientSurface = ClientSurface.INTERNAL,
        connection_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> GoalContinueResult:
        """Explicitly continue one active Goal through the ordinary Turn runtime."""

        with self._lock(thread_id):
            goal = self.read(thread_id)
            if goal is None:
                raise GoalNotFoundError(f"no Goal is attached to Session {thread_id}")
            if goal.id != expected_goal_id:
                raise ConflictError(
                    f"Goal identity changed: expected {expected_goal_id}, actual {goal.id}"
                )
            if goal.status is not ThreadGoalStatus.ACTIVE:
                raise ConflictError(
                    "only an active idle Goal can be continued; "
                    f"current status is {goal.status.value}"
                )
            return self._start_continuation_locked(
                goal,
                client_surface=client_surface,
                connection_id=connection_id,
                model=model,
                reasoning_effort=reasoning_effort,
            )

    def continue_if_idle(self, thread_id: str) -> None:
        with self._lock(thread_id):
            goal = self.read(thread_id)
            if goal is not None:
                self._continue_if_idle_locked(goal)

    def reconcile_turn_settlements(
        self,
        thread_id: str,
        *,
        expected_goal_id: str,
        continue_from_latest_completion: bool = False,
    ) -> int:
        """Account durable terminal Turns for one exact current Goal.

        Reconciliation is idempotent and never submits work by default. An
        owning runtime may explicitly restore the ordinary settled-listener
        behavior when the latest Goal Turn completed normally. Interrupted,
        failed, non-terminal, replaced, and cleared Goals are never replayed.
        """

        with self._lock(thread_id):
            current = self.read(thread_id)
            if current is None or current.id != expected_goal_id:
                return 0
            goal_turns = self.turns.list_for_goal(thread_id, expected_goal_id)
            applied = 0
            for turn in goal_turns:
                if not turn.status.is_terminal:
                    continue
                _, settled = self._account_goal_turn_locked(turn)
                applied += int(settled)

            latest = goal_turns[-1] if goal_turns else None
            current = self.read(thread_id)
            if (
                continue_from_latest_completion
                and current is not None
                and current.id == expected_goal_id
                and current.status is ThreadGoalStatus.ACTIVE
                and latest is not None
                and latest.status is TurnStatus.COMPLETED
            ):
                self._continue_if_idle_locked(current)
            return applied

    def read_goal(self, context: GoalRuntimeContext) -> dict[str, Any]:
        goal = self.read(context.thread_id)
        return {
            "goal": thread_goal_view(goal) if goal is not None else None,
            "ownedGoalId": context.goal_id,
            "canUpdate": bool(
                goal is not None
                and goal.id == context.goal_id
                and goal.status is ThreadGoalStatus.ACTIVE
            ),
        }

    def update_goal(
        self,
        context: GoalRuntimeContext,
        *,
        status: str,
        reason: str | None,
        expected_objective: str | None = None,
    ) -> dict[str, Any]:
        try:
            requested = ThreadGoalStatus(status)
        except ValueError as exc:
            raise InvalidArgumentError(
                "update_goal status must be complete or blocked"
            ) from exc
        if requested not in {ThreadGoalStatus.COMPLETE, ThreadGoalStatus.BLOCKED}:
            raise InvalidArgumentError("update_goal status must be complete or blocked")
        self._ensure_turn_owns_goal(context)
        clean_reason = self._reason(
            reason,
            fallback=(
                "Agent marked the Goal complete."
                if requested is ThreadGoalStatus.COMPLETE
                else "Agent reported a persistent blocker."
            ),
        )

        def transform(current: ThreadGoal) -> ThreadGoal:
            if (
                expected_objective is not None
                and current.objective != expected_objective
            ):
                raise ValueError(
                    "The Goal's objective changed while this completion claim "
                    "was being reviewed. Check the work against the new "
                    "objective, then claim completion again."
                )
            return current.agent_transition(requested)

        with self._lock(context.thread_id):
            try:
                updated = self.store.update(
                    context.thread_id,
                    expected_goal_id=context.goal_id,
                    transform=transform,
                    reason=clean_reason,
                    source="agent",
                    turn_id=context.turn_id,
                )
            except ThreadGoalConflictError as exc:
                raise ConflictError(str(exc)) from exc
            except ValueError as exc:
                raise ConflictError(str(exc)) from exc
            self._notify(context.thread_id, updated)
            self._emit(
                context.thread_id,
                (
                    "goal.completed"
                    if requested is ThreadGoalStatus.COMPLETE
                    else "goal.blocked"
                ),
                {
                    "goalId": updated.id,
                    "turnId": context.turn_id,
                    "reason": clean_reason,
                },
            )
            return {
                "goal": thread_goal_view(updated),
                "updated": True,
            }

    def _ensure_turn_owns_goal(self, context: GoalRuntimeContext) -> None:
        turn = self.turns.read(context.turn_id).turn
        if (
            turn.thread_id != context.thread_id
            or turn.goal_id != context.goal_id
            or turn.status.is_terminal
        ):
            raise ConflictError("this Turn no longer owns the current Goal")

    def record_verification_tokens(
        self,
        context: GoalRuntimeContext,
        tokens: int,
    ) -> None:
        """Charge a completion review's tokens to the Goal's usage and budget.

        Best effort: a Goal that changed or went away meanwhile is left as is.
        """

        if tokens <= 0:
            return
        with self._lock(context.thread_id):
            try:
                updated = self.store.update(
                    context.thread_id,
                    expected_goal_id=context.goal_id,
                    transform=lambda current: current.add_usage(
                        tokens=tokens, elapsed_seconds=0
                    ),
                    reason="completion review",
                    source="runtime",
                    # No turn id: a runtime entry with one settles that Turn,
                    # and the Turn's own usage must still be charged.
                )
            except Exception as exc:  # noqa: BLE001 - best effort, see above
                logger.info(
                    "Completion review tokens were not charged to Goal %s: %s",
                    context.goal_id,
                    exc,
                )
                return
            self._notify(context.thread_id, updated)

    def record_review(
        self, context: GoalRuntimeContext, review: dict[str, Any]
    ) -> None:
        with self._lock(context.thread_id):
            self.store.append_review(context.thread_id, review)
            goal = self.read(context.thread_id)
        # Publish again so the Goal's view shows the new review.
        self._notify(context.thread_id, goal)

    def goal_turn_count(self, context: GoalRuntimeContext) -> int:
        # Turns queued behind this one have not worked on the Goal yet.
        return sum(
            1
            for turn in self.turns.list_for_goal(context.thread_id, context.goal_id)
            if turn.status.is_terminal or turn.id == context.turn_id
        )

    def user_declined_in_turn(self, context: GoalRuntimeContext) -> bool:
        return any(
            item.kind is ItemKind.APPROVAL_REQUEST
            and item.status is ItemStatus.DECLINED
            for item in self.turns.read(context.turn_id).items
        )

    def completion_request(
        self,
        context: GoalRuntimeContext,
        *,
        reason: str | None,
    ) -> GoalCompletionRequest:
        """Build the verifier's view: the real objective and this Turn's evidence.

        Evidence is the most recent settled items of the outcome's evidence
        kinds, oldest first, without the Goal tools' own calls (``get_goal``
        is bookkeeping, not work). Calls whose result is not recorded yet —
        siblings of ``update_goal`` in the same model step, whose results the
        agent reports only when that step ends — go to ``pending``.
        """

        from core.agent_runtime.goal_verifier import (
            GoalCompletionRequest,
            GoalEvidenceItem,
        )

        from core.agent_runtime.goal_checks import GoalCheckSpec

        goal = self.read(context.thread_id)
        objective = goal.objective if goal is not None else ""
        checks = (
            tuple(
                GoalCheckSpec(requirement=check.requirement, command=check.command)
                for check in goal.checks
            )
            if goal is not None and goal.id == context.goal_id
            else ()
        )
        try:
            snapshot = self.turns.read(context.turn_id)
        except TurnNotFoundError as exc:
            logger.info(
                "Goal completion Turn %s is unavailable: %s",
                context.turn_id,
                exc,
            )
            return GoalCompletionRequest(
                objective=objective,
                reason=reason or "",
                evidence=(),
                checks=checks,
            )

        def view(item: Item) -> GoalEvidenceItem:
            return GoalEvidenceItem(
                kind=item.kind.value,
                status=item.status.value,
                summary=_evidence_summary(item),
                name=str(item.payload.get("name") or ""),
            )

        items = _goal_work(snapshot.items)
        settled = [view(item) for item in items if item.status in _SETTLED_STATUSES]
        pending = [view(item) for item in items if item.status not in _SETTLED_STATUSES]
        return GoalCompletionRequest(
            objective=objective,
            reason=reason or "",
            evidence=tuple(settled[-GOAL_OUTCOME_EVIDENCE_MAX_ITEMS:]),
            pending=tuple(pending[-GOAL_OUTCOME_EVIDENCE_MAX_ITEMS:]),
            progress_marker=self._progress_marker(snapshot.items),
            checks=checks,
        )

    @staticmethod
    def _progress_marker(items: Iterable[Item]) -> str:
        """The latest file change in the claim's Turn, as an item id ("" for none).

        The Goal runtime compares it with the marker of the previous rejected
        claim: a new id means the agent changed files in between. Changes
        made through shell commands do not count.
        """

        changes = [
            item
            for item in items
            if item.kind in _CHANGE_KINDS and item.status is ItemStatus.COMPLETED
        ]
        return max(changes, key=lambda item: item.ordinal).id if changes else ""

    def recover_incomplete(self) -> int:
        """Replay committed Goal Turns whose ledger settlement may be missing."""

        recovered = 0
        for discovered in self.store.list_current():
            with self._lock(discovered.thread_id):
                current = self.read(discovered.thread_id)
                if current is None or current.id != discovered.id:
                    continue
                turns = self.turns.list_for_goal(current.thread_id, current.id)
                for turn in turns:
                    if not turn.status.is_terminal:
                        continue
                    _, applied = self._account_goal_turn_locked(turn)
                    recovered += int(applied)

                latest = turns[-1] if turns else None
                current = self.read(discovered.thread_id)
                if (
                    current is None
                    or current.id != discovered.id
                    or current.status is not ThreadGoalStatus.ACTIVE
                ):
                    continue
                unattended = self._runs_unattended(current)
                if latest is not None and not latest.status.is_terminal:
                    # A Turn the user queued before the restart still runs; it
                    # was their decision. It approves that Turn, not more.
                    if not unattended:
                        self._pause_after_queued.add(current.id)
                    continue
                if not unattended:
                    # The service stopped while the Goal was working. Nobody
                    # may be watching now, so it waits for the user instead
                    # of spending tokens on its own.
                    self._pause_after_restart_locked(current)
                elif latest is not None and latest.status is not TurnStatus.INTERRUPTED:
                    # Scheduled to run unattended: carry on as before.
                    self._continue_if_idle_locked(current)
        return recovered

    def _pause_after_restart_locked(self, goal: ThreadGoal) -> None:
        reason = "Paused because DeepCode restarted; resume the Goal to continue."
        try:
            updated = self.store.update(
                goal.thread_id,
                expected_goal_id=goal.id,
                transform=lambda current: current.user_transition(
                    ThreadGoalStatus.PAUSED
                ),
                reason=reason,
                source="runtime",
            )
        except (ThreadGoalConflictError, ValueError):
            logger.info("Goal %s changed before it could be paused", goal.id)
            return
        self._notify(goal.thread_id, updated)
        self._emit(
            goal.thread_id,
            "goal.paused",
            {"goalId": updated.id, "status": updated.status.value, "reason": reason},
        )

    def on_turn_settled(self, turn: Turn) -> None:
        """Account a durable Turn and continue only from normal completion."""

        if turn.goal_id is None:
            if turn.status is TurnStatus.COMPLETED:
                self.continue_if_idle(turn.thread_id)
            return
        with self._lock(turn.thread_id):
            updated, _ = self._account_goal_turn_locked(turn)
            goal_turns = (
                self.turns.list_for_goal(turn.thread_id, turn.goal_id)
                if updated is not None
                else ()
            )
            if (
                updated is not None
                and turn.status is TurnStatus.COMPLETED
                and goal_turns
                and goal_turns[-1].id == turn.id
            ):
                self._continue_if_idle_locked(updated)

    def _account_goal_turn_locked(
        self,
        turn: Turn,
    ) -> tuple[ThreadGoal | None, bool]:
        goal = self.read(turn.thread_id)
        if goal is None or goal.id != turn.goal_id:
            return None, False
        tokens = self._turn_tokens(turn.id)
        elapsed = self._turn_elapsed_seconds(turn)
        reason = {
            TurnStatus.COMPLETED: "turn completed",
            TurnStatus.INTERRUPTED: "turn interrupted",
            TurnStatus.FAILED: self._runtime_failure_reason(turn),
        }.get(turn.status, "turn settled")
        try:
            updated, applied = self.store.settle_turn(
                turn.thread_id,
                expected_goal_id=goal.id,
                turn_id=turn.id,
                transform=lambda current: self._settled_goal(
                    current,
                    turn=turn,
                    tokens=tokens,
                    elapsed_seconds=elapsed,
                ),
                reason=reason,
                reason_code=(
                    turn.stop_reason if turn.status is TurnStatus.FAILED else None
                ),
            )
        except ThreadGoalConflictError:
            logger.info(
                "Goal changed while Turn %s was being accounted",
                turn.id,
            )
            return None, False
        if not applied:
            return updated, False
        self._notify(turn.thread_id, updated)
        if (
            turn.status is TurnStatus.FAILED
            and updated.status is ThreadGoalStatus.BLOCKED
        ):
            self._emit(
                turn.thread_id,
                "goal.blocked",
                {
                    "goalId": updated.id,
                    "turnId": turn.id,
                    "reason": reason,
                },
            )
        return updated, True

    def _user_transition(
        self,
        thread_id: str,
        *,
        expected_goal_id: str,
        status: ThreadGoalStatus,
        reason: str,
    ) -> ThreadGoal:
        with self._lock(thread_id):
            return self._user_transition_locked(
                thread_id,
                expected_goal_id=expected_goal_id,
                status=status,
                reason=reason,
            )

    def _user_transition_locked(
        self,
        thread_id: str,
        *,
        expected_goal_id: str,
        status: ThreadGoalStatus,
        reason: str,
    ) -> ThreadGoal:
        try:
            updated = self.store.update(
                thread_id,
                expected_goal_id=expected_goal_id,
                transform=lambda current: current.user_transition(status),
                reason=reason,
                source="user",
                guard=(
                    self._ensure_continuation_allowed_record
                    if status is ThreadGoalStatus.ACTIVE
                    else None
                ),
            )
        except ThreadGoalConflictError as exc:
            raise ConflictError(str(exc)) from exc
        except ValueError as exc:
            raise ConflictError(str(exc)) from exc
        self._notify(thread_id, updated)
        self._emit(
            thread_id,
            f"goal.{status.value}",
            {"goalId": updated.id, "status": updated.status.value},
        )
        return updated

    def _continue_if_idle_locked(
        self,
        goal: ThreadGoal,
        *,
        client_surface: ClientSurface = ClientSurface.INTERNAL,
        connection_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> None:
        latest = self.read(goal.thread_id)
        if (
            latest is None
            or latest.id != goal.id
            or latest.status is not ThreadGoalStatus.ACTIVE
        ):
            return
        if latest.id in self._pause_after_queued:
            self._pause_after_queued.discard(latest.id)
            if client_surface is ClientSurface.INTERNAL:
                self._pause_after_restart_locked(latest)
                return
        if client_surface is ClientSurface.INTERNAL:
            automatic = self._automatic_turn_work(
                latest,
                limit=(
                    GOAL_STALLED_TURN_LIMIT
                    if latest.has_budget
                    else GOAL_UNATTENDED_CONTINUATION_LIMIT
                ),
            )
            stalled = self._stalled_reason(automatic)
            if stalled is None and (
                not latest.has_budget
                and len(automatic) >= GOAL_UNATTENDED_CONTINUATION_LIMIT
            ):
                stalled = (
                    "no_decision",
                    f"Stopped after {GOAL_UNATTENDED_CONTINUATION_LIMIT} automatic "
                    "continuations without a Goal decision; resume the Goal to "
                    "keep working.",
                )
            if stalled is not None:
                self._block_unattended_locked(latest, *stalled)
                return
        try:
            self._start_continuation_locked(
                latest,
                client_surface=client_surface,
                connection_id=connection_id,
                model=model,
                reasoning_effort=reasoning_effort,
            )
        except GoalContinuationRejected as exc:
            logger.info("Goal %s remains idle: %s", latest.id, exc)

    def _start_continuation_locked(
        self,
        goal: ThreadGoal,
        *,
        client_surface: ClientSurface,
        connection_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> GoalContinueResult:
        self._ensure_continuation_allowed(goal)
        active = self.turns.active_for_thread(goal.thread_id)
        if active is not None:
            return GoalContinueResult(
                goal=goal,
                disposition=GoalContinueDisposition.ALREADY_RUNNING,
                turn_id=active.id,
            )
        try:
            snapshot = self.turns.start(
                goal.thread_id,
                prompt=self._continuation_prompt(goal),
                connection_id=connection_id,
                model=model,
                reasoning_effort=reasoning_effort,
                client_surface=client_surface,
                input_source=TurnInputSource.GOAL_CONTINUATION,
                expected_goal_id=goal.id,
            )
        except TurnAlreadyRunningError as exc:
            actual_turn_id = exc.details.get("actualTurnId")
            if not isinstance(actual_turn_id, str) or not actual_turn_id:
                active = self.turns.active_for_thread(goal.thread_id)
                if active is None:
                    raise
                actual_turn_id = active.id
            return GoalContinueResult(
                goal=goal,
                disposition=GoalContinueDisposition.ALREADY_RUNNING,
                turn_id=actual_turn_id,
            )
        return GoalContinueResult(
            goal=goal,
            disposition=GoalContinueDisposition.STARTED,
            turn_id=snapshot.turn.id,
        )

    def _automatic_turn_work(self, goal: ThreadGoal, *, limit: int) -> list[list[Item]]:
        """The work of up to ``limit`` latest completed Turns the runtime
        started on its own, newest first.

        A Turn the user started, including a continuation they requested by
        creating, editing, resuming, or continuing the Goal, ends the run.
        """

        found: list[list[Item]] = []
        recent = self.turns.list_for_goal(goal.thread_id, goal.id)
        for turn in reversed(recent[-limit:]):
            if turn.status is not TurnStatus.COMPLETED:
                break
            items = self.turns.read(turn.id).items
            prompt = next(
                (item for item in items if item.kind is ItemKind.USER_MESSAGE),
                None,
            )
            if (
                prompt is None
                or goal_prompt(prompt.payload) is not GoalPrompt.AUTOMATIC
            ):
                break
            found.append(_goal_work(items))
        return found

    @staticmethod
    def _stalled_reason(automatic: list[list[Item]]) -> tuple[str, str] | None:
        """Why the latest automatic Turns show the Goal is stuck, if they do.

        A code for clients that say it in their own words, and the sentence.
        """

        latest = automatic[:GOAL_STALLED_TURN_LIMIT]
        if len(latest) < GOAL_STALLED_TURN_LIMIT:
            return None

        # Any step that succeeded may be progress: an edit through bash, a
        # search, a check. Only a Turn where nothing worked is stuck.
        def nothing_worked(work: list[Item]) -> bool:
            return all(
                item.status in {ItemStatus.FAILED, ItemStatus.DECLINED} for item in work
            )

        if not all(nothing_worked(work) for work in latest):
            return None
        if all(not work for work in latest):
            return (
                "no_work",
                f"Stopped: the last {GOAL_STALLED_TURN_LIMIT} automatic Turns did no "
                "work. Resume the Goal to keep working.",
            )
        return (
            "no_step_succeeded",
            f"Stopped: the last {GOAL_STALLED_TURN_LIMIT} automatic Turns had no step "
            "that succeeded. Resume the Goal to keep working.",
        )

    def _block_unattended_locked(
        self, goal: ThreadGoal, reason_code: str, reason: str
    ) -> None:
        try:
            updated = self.store.update(
                goal.thread_id,
                expected_goal_id=goal.id,
                # The same runtime stop as after a failed Turn.
                transform=lambda current: current.block_after_error(),
                reason=reason,
                reason_code=reason_code,
                source="runtime",
            )
        except ThreadGoalConflictError:
            logger.info("Goal %s changed before it could be stopped", goal.id)
            return
        self._notify(goal.thread_id, updated)
        self._emit(
            goal.thread_id,
            "goal.blocked",
            {"goalId": updated.id, "reason": reason},
        )

    def _ensure_continuation_allowed(self, goal: ThreadGoal) -> None:
        terminal_turn_ids = tuple(
            turn.id
            for turn in self.turns.list_for_goal(goal.thread_id, goal.id)
            if turn.status.is_terminal
        )
        if terminal_turn_ids and not self.store.has_turn_settlements(
            goal.thread_id,
            goal_id=goal.id,
            turn_ids=terminal_turn_ids,
        ):
            raise GoalContinuationRejected(
                "Goal Turn settlement is incomplete; recover it before continuing"
            )
        for guard in tuple(self._continuation_guards):
            guard(goal)

    def _ensure_continuation_allowed_record(
        self,
        record: ThreadGoalRecord,
    ) -> None:
        """Revalidate a resume inside the canonical Goal mutation lock."""

        goal = record.goal
        if goal is None:
            raise GoalContinuationRejected("Goal no longer exists")
        terminal_turn_ids = tuple(
            turn.id
            for turn in self.turns.list_for_goal(goal.thread_id, goal.id)
            if turn.status.is_terminal
        )
        if any(
            turn_id not in record.turn_settlement_ids for turn_id in terminal_turn_ids
        ):
            raise GoalContinuationRejected(
                "Goal Turn settlement is incomplete; recover it before continuing"
            )
        for guard in tuple(self._continuation_guards):
            guard(goal)

    def _continuation_prompt(self, goal: ThreadGoal) -> str:
        prompt = self._continuation_template.replace(
            "{{OBJECTIVE}}",
            goal.objective,
        )
        return f"{prompt}\n\n{_checklist_section(goal)}"

    def _turn_tokens(self, turn_id: str) -> int:
        for item in reversed(self.turns.read(turn_id).items):
            if item.kind is not ItemKind.COMPLETION:
                continue
            usage = item.payload.get("usage")
            if not isinstance(usage, dict):
                return 0
            total = usage.get("total_tokens")
            # A total of 0 means the provider left it out, not a free Turn.
            if isinstance(total, int) and not isinstance(total, bool) and total > 0:
                return total
            return sum(
                value
                for key, value in usage.items()
                if key in {"prompt_tokens", "completion_tokens"}
                and isinstance(value, int)
                and not isinstance(value, bool)
                and value > 0
            )
        return 0

    @staticmethod
    def _turn_elapsed_seconds(turn: Turn) -> int:
        if turn.started_at is None or turn.completed_at is None:
            return 0
        return max(0, int((turn.completed_at - turn.started_at).total_seconds()))

    @staticmethod
    def _settled_goal(
        goal: ThreadGoal,
        *,
        turn: Turn,
        tokens: int,
        elapsed_seconds: int,
    ) -> ThreadGoal:
        updated = goal.add_usage(tokens=tokens, elapsed_seconds=elapsed_seconds)
        if turn.status is TurnStatus.FAILED:
            updated = updated.block_after_error()
        return updated

    def _notify(self, thread_id: str, goal: ThreadGoal | None) -> None:
        if self._update_sink is None:
            return
        try:
            self._update_sink(thread_id, goal)
        except Exception:  # noqa: BLE001 - canonical ledger already committed
            logger.exception("failed to publish Goal update for %s", thread_id)

    def _emit(
        self,
        thread_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        if self._lifecycle_sink is None:
            return
        try:
            self._lifecycle_sink(thread_id, event_type, payload)
        except Exception:  # noqa: BLE001 - canonical ledger already committed
            logger.exception(
                "failed to publish Goal lifecycle event %s for %s",
                event_type,
                thread_id,
            )

    def _lock(self, thread_id: str) -> threading.RLock:
        with self._locks_guard:
            return self._locks.setdefault(thread_id, threading.RLock())

    def _caller_owned_goal(
        self,
        thread_id: str,
        *,
        goal_id: str,
        objective: str,
        token_budget: int | None,
        skill_ids: tuple[str, ...],
    ) -> ThreadGoal:
        try:
            return ThreadGoal(
                id=goal_id,
                thread_id=thread_id,
                objective=self._objective(objective),
                token_budget=token_budget,
                skill_ids=self._skills(skill_ids),
            )
        except ValueError as exc:
            raise InvalidArgumentError(str(exc)) from exc

    @staticmethod
    def _objective(value: str) -> str:
        clean = value.strip()
        if not clean:
            raise InvalidArgumentError("Goal objective must not be empty")
        if len(clean) > GOAL_OBJECTIVE_INPUT_MAX_CHARS:
            raise InvalidArgumentError(
                "Goal objective may contain at most "
                f"{GOAL_OBJECTIVE_INPUT_MAX_CHARS} characters"
            )
        return clean

    @staticmethod
    def _skills(values: tuple[str, ...]) -> tuple[str, ...]:
        try:
            clean = tuple(SkillSelection(skill_id=value).skill_id for value in values)
        except (TypeError, ValueError) as exc:
            raise InvalidArgumentError(str(exc)) from exc
        if len(clean) > MAX_SELECTED_SKILLS:
            raise InvalidArgumentError(
                f"a Goal may select at most {MAX_SELECTED_SKILLS} Skills"
            )
        if len(set(clean)) != len(clean):
            raise InvalidArgumentError("Goal Skill IDs must be unique")
        return clean

    @staticmethod
    def _reason(value: str | None, *, fallback: str) -> str:
        clean = value.strip() if value is not None else ""
        clean = clean or fallback
        if len(clean) > GOAL_OUTCOME_REASON_MAX_CHARS:
            raise InvalidArgumentError(
                "Goal update reason may contain at most "
                f"{GOAL_OUTCOME_REASON_MAX_CHARS} characters"
            )
        return clean

    @staticmethod
    def _runtime_failure_reason(turn: Turn) -> str:
        clean = (turn.error_message or "").strip()
        return (clean or "Goal Turn failed.")[:GOAL_OUTCOME_REASON_MAX_CHARS]

    @staticmethod
    def _goal_update_message_id(goal: ThreadGoal) -> str:
        stamp = int(goal.updated_at.timestamp() * 1_000_000)
        return f"goal-update:{goal.id}:{stamp}"


__all__ = [
    "GoalContinueDisposition",
    "GoalContinueResult",
    "GoalExtension",
    "GoalLifecycleSink",
    "GoalUpdateSink",
]
