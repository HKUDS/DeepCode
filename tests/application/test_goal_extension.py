from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import timedelta

import pytest

from core.agent_runtime.goal_runtime import GoalRuntimeContext
from core.application.errors import ConflictError
from core.application.goal_extension import (
    GoalContinueDisposition,
    GoalExtension,
)
from core.domain.common import utc_now
from core.domain.item import Item, ItemKind, ItemStatus
from core.domain.message_provenance import ClientSurface, TurnInputSource
from core.domain.thread_goal import GoalDecisionSource, ThreadGoalStatus
from core.domain.turn import Turn, TurnStatus
from core.sessions import SessionStore
from core.sessions.thread_goal_store import ThreadGoalStore


@dataclass(frozen=True)
class _Snapshot:
    turn: Turn
    items: tuple[Item, ...] = ()


class _Turns:
    def __init__(self) -> None:
        self.active: Turn | None = None
        self.snapshots: dict[str, _Snapshot] = {}
        self.started: list[str] = []
        self.start_options: list[dict] = []
        self.injected: list[tuple[str, str, str]] = []

    def start(self, thread_id: str, *, prompt: str, **kwargs) -> _Snapshot:
        self.started.append(prompt)
        self.start_options.append(kwargs)
        turn = Turn(thread_id=thread_id, ordinal=len(self.started), prompt=prompt)
        self.active = turn
        snapshot = _Snapshot(turn)
        self.snapshots[turn.id] = snapshot
        return snapshot

    def read(self, turn_id: str) -> _Snapshot:
        return self.snapshots[turn_id]

    def active_for_thread(self, _thread_id: str) -> Turn | None:
        return self.active

    def executing_for_thread(self, _thread_id: str) -> Turn | None:
        if self.active is not None and self.active.status in {
            TurnStatus.RUNNING,
            TurnStatus.WAITING_APPROVAL,
        }:
            return self.active
        return None

    def list_for_goal(self, thread_id: str, goal_id: str) -> tuple[Turn, ...]:
        return tuple(
            snapshot.turn
            for snapshot in sorted(
                self.snapshots.values(),
                key=lambda candidate: candidate.turn.ordinal,
            )
            if snapshot.turn.thread_id == thread_id and snapshot.turn.goal_id == goal_id
        )

    def inject_goal_update(
        self,
        turn_id: str,
        *,
        message_id: str,
        goal_id: str,
        objective: str,
    ) -> bool:
        self.injected.append((turn_id, goal_id, objective))
        return True


def _extension(tmp_path) -> tuple[GoalExtension, _Turns, str]:
    sessions = SessionStore(tmp_path / "sessions", use_index=False)
    session = sessions.create_session(title="Goal extension test")
    turns = _Turns()
    return GoalExtension(ThreadGoalStore(sessions), turns), turns, session.session_id


def _terminal_turn(
    *,
    thread_id: str,
    goal_id: str,
    status: TurnStatus,
    error_message: str | None = None,
) -> tuple[Turn, Item]:
    started = utc_now()
    turn = Turn(
        thread_id=thread_id,
        ordinal=1,
        prompt="work",
        goal_id=goal_id,
        status=status,
        error_code="AGENT_EXECUTION_ERROR" if status is TurnStatus.FAILED else None,
        error_message=error_message if status is TurnStatus.FAILED else None,
        started_at=started,
        completed_at=started + timedelta(seconds=3),
    )
    completion = Item(
        thread_id=thread_id,
        turn_id=turn.id,
        ordinal=1,
        kind=ItemKind.COMPLETION,
        status=(
            ItemStatus.COMPLETED
            if status is TurnStatus.COMPLETED
            else ItemStatus.FAILED
        ),
        summary="settled",
        payload={"usage": {"total_tokens": 42}},
    )
    return turn, completion


def test_active_goal_is_attributed_to_every_ordinary_turn(tmp_path) -> None:
    goals, _, session_id = _extension(tmp_path)
    created = goals.create(
        session_id,
        objective="Ship",
        skill_ids=("sk_0123456789abcdef01234567",),
        start=False,
    )

    association = goals.turn_association(session_id)

    assert association is not None
    assert association.goal_id == created.id
    assert association.skill_ids == created.skill_ids


def test_provision_is_idempotent_across_process_restart_without_duplicate_write(
    tmp_path,
) -> None:
    goals, turns, session_id = _extension(tmp_path)
    goal_id = "goal_000000000000000000000001"
    created = goals.provision(
        session_id,
        goal_id=goal_id,
        objective=" Keep the repository healthy ",
        token_budget=500,
        skill_ids=("sk_0123456789abcdef01234567",),
    )
    ledger = tmp_path / "sessions" / session_id / "goal.jsonl"
    committed = ledger.read_bytes()

    restarted = GoalExtension(
        ThreadGoalStore(SessionStore(tmp_path / "sessions", use_index=False)),
        _Turns(),
    )
    retried = restarted.provision(
        session_id,
        goal_id=goal_id,
        objective="Keep the repository healthy",
        token_budget=500,
        skill_ids=("sk_0123456789abcdef01234567",),
    )

    assert retried == created
    assert retried.id == goal_id
    assert ledger.read_bytes() == committed
    assert not turns.started


def test_concurrent_provision_retries_converge_on_one_ledger_entry(tmp_path) -> None:
    first, _turns, session_id = _extension(tmp_path)
    second = GoalExtension(
        ThreadGoalStore(SessionStore(tmp_path / "sessions", use_index=False)),
        _Turns(),
    )
    goal_id = "goal_000000000000000000000001"

    def provision(goals: GoalExtension):
        return goals.provision(
            session_id,
            goal_id=goal_id,
            objective="Ship",
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = tuple(executor.map(provision, (first, second)))

    ledger = tmp_path / "sessions" / session_id / "goal.jsonl"
    assert results[0] == results[1]
    assert len(ledger.read_text(encoding="utf-8").splitlines()) == 1


def test_provision_retry_returns_advanced_runtime_state_without_writing(
    tmp_path,
) -> None:
    goals, _turns, session_id = _extension(tmp_path)
    goal_id = "goal_000000000000000000000001"
    goals.provision(session_id, goal_id=goal_id, objective="Ship")
    paused = goals.pause(session_id, expected_goal_id=goal_id)
    ledger = tmp_path / "sessions" / session_id / "goal.jsonl"
    committed = ledger.read_bytes()

    retried = goals.provision(session_id, goal_id=goal_id, objective="Ship")

    assert retried == paused
    assert retried.status is ThreadGoalStatus.PAUSED
    assert ledger.read_bytes() == committed


def test_provision_rejects_a_different_existing_goal_identity(tmp_path) -> None:
    goals, _turns, session_id = _extension(tmp_path)
    goals.provision(
        session_id,
        goal_id="goal_000000000000000000000001",
        objective="Ship",
    )

    with pytest.raises(ConflictError, match="different Goal"):
        goals.provision(
            session_id,
            goal_id="goal_000000000000000000000002",
            objective="Ship",
        )


@pytest.mark.parametrize(
    ("objective", "token_budget", "skill_ids"),
    [
        ("Ship a different objective", 500, ("sk_0123456789abcdef01234567",)),
        ("Ship", 700, ("sk_0123456789abcdef01234567",)),
        ("Ship", 500, ("sk_89abcdef0123456701234567",)),
    ],
)
def test_provision_rejects_changed_declarative_content(
    tmp_path,
    objective,
    token_budget,
    skill_ids,
) -> None:
    goals, _turns, session_id = _extension(tmp_path)
    goal_id = "goal_000000000000000000000001"
    goals.provision(
        session_id,
        goal_id=goal_id,
        objective="Ship",
        token_budget=500,
        skill_ids=("sk_0123456789abcdef01234567",),
    )

    with pytest.raises(ConflictError, match="provisioning content changed"):
        goals.provision(
            session_id,
            goal_id=goal_id,
            objective=objective,
            token_budget=token_budget,
            skill_ids=skill_ids,
        )


def test_regular_create_remains_non_idempotent_and_starts_work(tmp_path) -> None:
    goals, turns, session_id = _extension(tmp_path)

    created = goals.create(session_id, objective="Ship")

    assert created.id
    assert len(turns.started) == 1
    with pytest.raises(ConflictError, match="already has a Goal"):
        goals.create(session_id, objective="Ship")


def test_explicit_continue_starts_once_and_is_idempotent_while_active(tmp_path) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)

    started = goals.continue_goal(
        session_id,
        expected_goal_id=created.id,
    )
    repeated = goals.continue_goal(
        session_id,
        expected_goal_id=created.id,
    )

    assert started.goal.id == created.id
    assert started.goal.thread_id == session_id
    assert started.goal.objective == created.objective
    assert started.disposition is GoalContinueDisposition.STARTED
    assert started.turn_id == turns.active.id
    assert repeated.goal.id == created.id
    assert repeated.goal.objective == created.objective
    assert repeated.disposition is GoalContinueDisposition.ALREADY_RUNNING
    assert repeated.turn_id == started.turn_id
    assert len(turns.started) == 1


def test_explicit_continue_rejects_stale_goal_identity(tmp_path) -> None:
    goals, _turns, session_id = _extension(tmp_path)
    goals.create(session_id, objective="Ship", start=False)

    with pytest.raises(ConflictError, match="Goal identity changed"):
        goals.continue_goal(
            session_id,
            expected_goal_id="goal_000000000000000000000000",
        )


def test_explicit_goal_continuation_preserves_requesting_surface(tmp_path) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)

    goals.continue_goal(
        session_id,
        expected_goal_id=created.id,
        client_surface=ClientSurface.HEADLESS,
        connection_id="router",
        model="model-next",
        reasoning_effort="high",
    )

    assert turns.start_options[-1]["client_surface"] is ClientSurface.HEADLESS
    assert turns.start_options[-1]["input_source"] is TurnInputSource.GOAL_CONTINUATION
    assert turns.start_options[-1]["connection_id"] == "router"
    assert turns.start_options[-1]["model"] == "model-next"
    assert turns.start_options[-1]["reasoning_effort"] == "high"


def test_active_edit_keeps_identity_and_injects_current_turn(tmp_path) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="First", start=False)
    active = Turn(
        thread_id=session_id,
        ordinal=1,
        prompt="work",
        goal_id=created.id,
        status=TurnStatus.RUNNING,
        started_at=utc_now(),
    )
    turns.active = active
    turns.snapshots[active.id] = _Snapshot(active)

    edited = goals.edit(
        session_id,
        expected_goal_id=created.id,
        objective="Corrected objective",
        token_budget=None,
        skill_ids=(),
    )

    assert edited.id == created.id
    assert turns.injected == [(active.id, created.id, "Corrected objective")]
    assert not turns.started


def test_agent_tool_uses_runtime_identity_and_updates_directly(tmp_path) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    active = Turn(
        thread_id=session_id,
        ordinal=1,
        prompt="work",
        goal_id=created.id,
        status=TurnStatus.RUNNING,
        started_at=utc_now(),
    )
    turns.active = active
    turns.snapshots[active.id] = _Snapshot(active)

    result = goals.update_goal(
        GoalRuntimeContext(
            thread_id=session_id,
            goal_id=created.id,
            turn_id=active.id,
        ),
        status="complete",
        reason="The requested implementation and tests are complete.",
    )

    assert result["updated"] is True
    assert result["goal"]["status"] == "complete"
    assert goals.read(session_id).status is ThreadGoalStatus.COMPLETE


def test_outcome_projects_only_bounded_existing_items_from_deciding_turn(
    tmp_path,
) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    active = Turn(
        thread_id=session_id,
        ordinal=1,
        prompt="work",
        goal_id=created.id,
        status=TurnStatus.RUNNING,
        started_at=utc_now(),
    )
    supported = tuple(
        Item(
            thread_id=session_id,
            turn_id=active.id,
            ordinal=ordinal,
            kind=(ItemKind.TEST_RESULT if ordinal % 2 else ItemKind.COMMAND_EXECUTION),
            status=ItemStatus.COMPLETED,
            summary=("verified " + ("x" * 300)) if ordinal == 14 else f"step {ordinal}",
            payload={},
        )
        for ordinal in range(1, 15)
    )
    bookkeeping = Item(
        thread_id=session_id,
        turn_id=active.id,
        ordinal=15,
        kind=ItemKind.TOOL_CALL,
        status=ItemStatus.COMPLETED,
        summary="get goal",
        payload={"name": "get_goal"},
    )
    unsettled = Item(
        thread_id=session_id,
        turn_id=active.id,
        ordinal=16,
        kind=ItemKind.TOOL_CALL,
        status=ItemStatus.IN_PROGRESS,
        summary="still running",
        payload={"name": "bash"},
    )
    unsupported = Item(
        thread_id=session_id,
        turn_id=active.id,
        ordinal=17,
        kind=ItemKind.ASSISTANT_MESSAGE,
        status=ItemStatus.COMPLETED,
        summary="This narrative is not an evidence reference.",
        payload={"text": "done"},
    )
    turns.active = active
    turns.snapshots[active.id] = _Snapshot(
        active, (*supported, bookkeeping, unsettled, unsupported)
    )

    goals.update_goal(
        GoalRuntimeContext(
            thread_id=session_id,
            goal_id=created.id,
            turn_id=active.id,
        ),
        status="complete",
        reason="The implementation and focused tests are complete.",
    )
    outcome = goals.read_outcome(session_id)

    assert outcome is not None
    assert outcome.status is ThreadGoalStatus.COMPLETE
    assert outcome.reason == "The implementation and focused tests are complete."
    assert outcome.decided_by_turn_id == active.id
    # The work the completion check judged: the latest settled steps, without
    # the Goal tools' own calls or work still running.
    assert [evidence.summary for evidence in outcome.evidence_refs][:11] == [
        f"step {ordinal}" for ordinal in range(3, 14)
    ]
    assert outcome.evidence_refs[-1].summary.startswith("verified ")
    assert {evidence.turn_id for evidence in outcome.evidence_refs} == {active.id}
    assert {evidence.kind for evidence in outcome.evidence_refs} <= {
        "test_result",
        "command_execution",
    }
    assert all(len(evidence.summary) <= 240 for evidence in outcome.evidence_refs)


def test_completion_request_reads_settled_work_without_goal_bookkeeping(
    tmp_path,
) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Fix pagination", start=False)
    active = Turn(
        thread_id=session_id,
        ordinal=1,
        prompt="work",
        goal_id=created.id,
        status=TurnStatus.RUNNING,
        started_at=utc_now(),
    )

    def item(ordinal, kind, status, summary, name):
        return Item(
            thread_id=session_id,
            turn_id=active.id,
            ordinal=ordinal,
            kind=kind,
            status=status,
            summary=summary,
            payload={"callId": f"call-{ordinal}", "name": name},
        )

    early = tuple(
        item(
            ordinal, ItemKind.TOOL_CALL, ItemStatus.COMPLETED, f"f{ordinal}.py", "read"
        )
        for ordinal in range(1, 4)
    )
    recent = (
        item(4, ItemKind.TOOL_CALL, ItemStatus.COMPLETED, "get_goal", "get_goal"),
        item(5, ItemKind.COMMAND_EXECUTION, ItemStatus.FAILED, "pytest", "bash"),
        *(
            item(ordinal, ItemKind.FILE_CHANGE, ItemStatus.COMPLETED, "page.py", "edit")
            for ordinal in range(6, 16)
        ),
        item(16, ItemKind.COMMAND_EXECUTION, ItemStatus.COMPLETED, "pytest", "bash"),
        item(
            17, ItemKind.TOOL_CALL, ItemStatus.COMPLETED, "update_goal", "update_goal"
        ),
        item(18, ItemKind.ASSISTANT_MESSAGE, ItemStatus.COMPLETED, "done", ""),
        item(19, ItemKind.COMMAND_EXECUTION, ItemStatus.IN_PROGRESS, "ruff", "bash"),
        item(
            20, ItemKind.TOOL_CALL, ItemStatus.IN_PROGRESS, "update_goal", "update_goal"
        ),
    )
    turns.snapshots[active.id] = _Snapshot(active, (*reversed(recent), *early))

    request = goals.completion_request(
        GoalRuntimeContext(
            thread_id=session_id,
            goal_id=created.id,
            turn_id=active.id,
        ),
        reason="Pagination is fixed.",
    )

    assert request.objective == "Fix pagination"
    assert request.reason == "Pagination is fixed."
    # The 12 most recent settled steps, oldest first (the three early reads
    # fall out of the window); get_goal, update_goal and narrative are not
    # evidence.
    assert [(e.name, e.status) for e in request.evidence] == [
        ("bash", "failed"),
        *([("edit", "completed")] * 10),
        ("bash", "completed"),
    ]
    assert request.evidence[-1].kind == "command_execution"
    assert [(e.name, e.summary) for e in request.pending] == [("bash", "ruff")]


def test_only_normal_completion_starts_a_continuation(tmp_path) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    interrupted, interrupted_item = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.INTERRUPTED,
    )
    turns.snapshots[interrupted.id] = _Snapshot(
        interrupted,
        (interrupted_item,),
    )

    goals.on_turn_settled(interrupted)

    after_interrupt = goals.read(session_id)
    assert after_interrupt is not None
    assert after_interrupt.status is ThreadGoalStatus.ACTIVE
    assert after_interrupt.tokens_used == 42
    assert not turns.started

    completed, completed_item = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.COMPLETED,
    )
    turns.snapshots[completed.id] = _Snapshot(completed, (completed_item,))
    goals.on_turn_settled(completed)

    assert len(turns.started) == 1
    assert "Ship" in turns.started[0]


def test_terminal_turn_error_blocks_without_retry_loop(tmp_path) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    failed, completion = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.FAILED,
        error_message="provider exhausted retries",
    )
    turns.snapshots[failed.id] = _Snapshot(failed, (completion,))

    goals.on_turn_settled(failed)

    current = goals.read(session_id)
    assert current is not None
    assert current.status is ThreadGoalStatus.BLOCKED
    outcome = goals.read_outcome(session_id)
    assert outcome is not None
    assert outcome.reason == "provider exhausted retries"
    assert outcome.decided_by_turn_id == failed.id
    assert not turns.started


class _RecordedTurns(_Turns):
    """Records Goal Turns and their input provenance as TurnService does."""

    def start(self, thread_id: str, *, prompt: str, **kwargs) -> _Snapshot:
        self.started.append(prompt)
        self.start_options.append(kwargs)
        turn = Turn(
            thread_id=thread_id,
            ordinal=len(self.snapshots) + 1,
            prompt=prompt,
            goal_id=kwargs["expected_goal_id"],
            status=TurnStatus.RUNNING,
            started_at=utc_now(),
        )
        user_message = Item(
            thread_id=thread_id,
            turn_id=turn.id,
            ordinal=1,
            kind=ItemKind.USER_MESSAGE,
            status=ItemStatus.COMPLETED,
            summary=prompt[:160],
            payload={
                "client": kwargs["client_surface"].value,
                "source": kwargs["input_source"].value,
            },
        )
        self.active = turn
        self.snapshots[turn.id] = _Snapshot(turn, (user_message,))
        return self.snapshots[turn.id]

    def complete_active(
        self,
        work: tuple[tuple[ItemKind, ItemStatus], ...] = (
            (ItemKind.TOOL_CALL, ItemStatus.COMPLETED),
        ),
    ) -> Turn:
        """Complete the active Turn after ``work`` (by default one good read)."""
        assert self.active is not None
        turn = replace(
            self.active,
            status=TurnStatus.COMPLETED,
            completed_at=utc_now(),
        )
        steps = tuple(
            Item(
                thread_id=turn.thread_id,
                turn_id=turn.id,
                ordinal=2 + n,
                kind=kind,
                status=status,
                summary="step",
                payload={"name": "edit" if kind is ItemKind.FILE_CHANGE else "bash"},
            )
            for n, (kind, status) in enumerate(work)
        )
        completion = Item(
            thread_id=turn.thread_id,
            turn_id=turn.id,
            ordinal=2 + len(steps),
            kind=ItemKind.COMPLETION,
            status=ItemStatus.COMPLETED,
            summary="settled",
            payload={"usage": {"total_tokens": 42}},
        )
        self.snapshots[turn.id] = _Snapshot(
            turn,
            (*self.snapshots[turn.id].items, *steps, completion),
        )
        self.active = None
        return turn


def _recorded_extension(tmp_path) -> tuple[GoalExtension, _RecordedTurns, str]:
    sessions = SessionStore(tmp_path / "sessions", use_index=False)
    session = sessions.create_session(title="Goal continuation limit test")
    turns = _RecordedTurns()
    return GoalExtension(ThreadGoalStore(sessions), turns), turns, session.session_id


def test_goal_without_budget_stops_after_20_unattended_continuations(
    tmp_path,
) -> None:
    goals, turns, session_id = _recorded_extension(tmp_path)
    created = goals.create(
        session_id,
        objective="Ship",
        client_surface=ClientSurface.DESKTOP,
    )

    # The model never calls update_goal: every Turn just completes.
    for _ in range(21):
        goals.on_turn_settled(turns.complete_active())

    assert len(turns.started) == 21
    assert turns.active is None
    current = goals.read(session_id)
    assert current is not None
    assert current.status is ThreadGoalStatus.BLOCKED
    outcome = goals.read_outcome(session_id)
    assert outcome is not None
    assert outcome.source is GoalDecisionSource.RUNTIME
    assert "20 automatic continuations" in outcome.reason
    assert outcome.reason_code == "no_decision"
    assert goals.execution_settled(current, outcome)

    # Resuming is the user's decision to go on, so the count starts over.
    goals.resume(
        session_id,
        expected_goal_id=created.id,
        client_surface=ClientSurface.DESKTOP,
    )
    goals.on_turn_settled(turns.complete_active())

    assert len(turns.started) == 23
    resumed = goals.read(session_id)
    assert resumed is not None and resumed.status is ThreadGoalStatus.ACTIVE


NO_WORK: tuple = ()
FAILED_RUN = (
    (ItemKind.COMMAND_EXECUTION, ItemStatus.FAILED),
    (ItemKind.TOOL_CALL, ItemStatus.DECLINED),
)
# A failing test run beside a command that worked (perhaps an edit through
# bash, which records no file change): possibly progress.
FAILED_RUN_BESIDE_SUCCESS = (
    (ItemKind.COMMAND_EXECUTION, ItemStatus.FAILED),
    (ItemKind.COMMAND_EXECUTION, ItemStatus.COMPLETED),
)


@pytest.mark.parametrize(
    ("work", "reason", "code"),
    [
        ((NO_WORK,) * 3, "did no work", "no_work"),
        ((FAILED_RUN,) * 3, "had no step that succeeded", "no_step_succeeded"),
        (
            (NO_WORK, FAILED_RUN, NO_WORK),
            "had no step that succeeded",
            "no_step_succeeded",
        ),
    ],
)
@pytest.mark.parametrize("budget", [None, 1_000_000])
def test_three_stuck_automatic_turns_block_the_goal(
    tmp_path, work, reason, code, budget
) -> None:
    goals, turns, session_id = _recorded_extension(tmp_path)
    goals.create(
        session_id,
        objective="Ship",
        token_budget=budget,
        client_surface=ClientSurface.DESKTOP,
    )

    # The first Turn is the user's; it never counts toward an automatic run.
    goals.on_turn_settled(turns.complete_active(NO_WORK))
    for steps in work:
        goals.on_turn_settled(turns.complete_active(steps))

    assert len(turns.started) == 4
    current = goals.read(session_id)
    assert current is not None and current.status is ThreadGoalStatus.BLOCKED
    outcome = goals.read_outcome(session_id)
    assert outcome is not None
    assert outcome.source is GoalDecisionSource.RUNTIME
    assert reason in outcome.reason
    assert outcome.reason_code == code


@pytest.mark.parametrize(
    "mixed",
    [
        # Something worked in each: the Goal may be getting somewhere.
        (FAILED_RUN_BESIDE_SUCCESS,) * 3,
        # Something worked in one of them.
        (FAILED_RUN, FAILED_RUN_BESIDE_SUCCESS, FAILED_RUN),
        (NO_WORK, NO_WORK, FAILED_RUN_BESIDE_SUCCESS),
    ],
)
def test_turns_that_are_not_all_stuck_keep_the_goal_going(tmp_path, mixed) -> None:
    goals, turns, session_id = _recorded_extension(tmp_path)
    goals.create(session_id, objective="Ship", client_surface=ClientSurface.DESKTOP)

    goals.on_turn_settled(turns.complete_active())
    for work in mixed:
        goals.on_turn_settled(turns.complete_active(work))

    assert len(turns.started) == 5
    current = goals.read(session_id)
    assert current is not None and current.status is ThreadGoalStatus.ACTIVE


def test_goal_with_token_budget_keeps_continuing_until_the_budget(tmp_path) -> None:
    goals, turns, session_id = _recorded_extension(tmp_path)
    goals.create(
        session_id,
        objective="Ship",
        token_budget=1_000_000,
        client_surface=ClientSurface.DESKTOP,
    )

    for _ in range(25):
        goals.on_turn_settled(turns.complete_active())

    assert len(turns.started) == 26
    current = goals.read(session_id)
    assert current is not None and current.status is ThreadGoalStatus.ACTIVE


def test_terminal_goal_turn_settlement_is_idempotent_across_recovery(
    tmp_path,
) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    interrupted, completion = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.INTERRUPTED,
    )
    turns.snapshots[interrupted.id] = _Snapshot(interrupted, (completion,))

    goals.on_turn_settled(interrupted)
    goals.on_turn_settled(interrupted)
    recovered = goals.recover_incomplete()

    current = goals.read(session_id)
    assert current is not None
    assert current.tokens_used == 42
    assert current.time_used_seconds == 3
    assert recovered == 0
    assert not turns.started


def test_exact_goal_reconciliation_accounts_idempotently_and_continues_opt_in(
    tmp_path,
) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    completed, completion = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.COMPLETED,
    )
    turns.snapshots[completed.id] = _Snapshot(completed, (completion,))

    assert (
        goals.reconcile_turn_settlements(
            session_id,
            expected_goal_id="goal_000000000000000000000001",
        )
        == 0
    )
    assert not goals.is_turn_accounted(
        session_id,
        goal_id=created.id,
        turn_id=completed.id,
    )

    assert (
        goals.reconcile_turn_settlements(
            session_id,
            expected_goal_id=created.id,
        )
        == 1
    )
    assert not turns.started
    assert (
        goals.reconcile_turn_settlements(
            session_id,
            expected_goal_id=created.id,
            continue_from_latest_completion=True,
        )
        == 0
    )
    assert len(turns.started) == 1
    assert (
        goals.reconcile_turn_settlements(
            session_id,
            expected_goal_id=created.id,
            continue_from_latest_completion=True,
        )
        == 0
    )
    assert len(turns.started) == 1


def test_replayed_older_completion_cannot_restart_after_newer_interruption(
    tmp_path,
) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    completed, completed_item = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.COMPLETED,
    )
    interrupted, interrupted_item = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.INTERRUPTED,
    )
    interrupted = Turn(
        id=interrupted.id,
        thread_id=interrupted.thread_id,
        ordinal=2,
        prompt=interrupted.prompt,
        goal_id=interrupted.goal_id,
        status=interrupted.status,
        started_at=interrupted.started_at,
        completed_at=interrupted.completed_at,
    )
    turns.snapshots[completed.id] = _Snapshot(completed, (completed_item,))
    turns.snapshots[interrupted.id] = _Snapshot(
        interrupted,
        (interrupted_item,),
    )

    goals.on_turn_settled(interrupted)
    goals.on_turn_settled(completed)
    goals.on_turn_settled(completed)

    current = goals.read(session_id)
    assert current is not None
    assert current.status is ThreadGoalStatus.ACTIVE
    assert current.tokens_used == 84
    assert not turns.started


def test_continuation_waits_until_all_terminal_goal_turns_are_accounted(
    tmp_path,
) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    first, first_item = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.COMPLETED,
    )
    second, second_item = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.COMPLETED,
    )
    second = Turn(
        id=second.id,
        thread_id=second.thread_id,
        ordinal=2,
        prompt=second.prompt,
        goal_id=second.goal_id,
        status=second.status,
        started_at=second.started_at,
        completed_at=second.completed_at,
    )
    turns.snapshots[first.id] = _Snapshot(first, (first_item,))
    turns.snapshots[second.id] = _Snapshot(second, (second_item,))

    goals.on_turn_settled(second)
    assert not turns.started
    with pytest.raises(ConflictError, match="settlement is incomplete"):
        goals.continue_goal(
            session_id,
            expected_goal_id=created.id,
        )

    goals.on_turn_settled(first)
    continued = goals.continue_goal(
        session_id,
        expected_goal_id=created.id,
    )

    current = goals.read(session_id)
    assert current is not None
    assert current.tokens_used == 84
    assert continued.disposition is GoalContinueDisposition.STARTED
    assert len(turns.started) == 1


def test_recovery_replays_a_terminal_turn_missing_from_the_goal_ledger(
    tmp_path,
) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    failed, completion = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.FAILED,
        error_message="provider disconnected",
    )
    turns.snapshots[failed.id] = _Snapshot(failed, (completion,))

    assert goals.recover_incomplete() == 1
    assert goals.recover_incomplete() == 0

    current = goals.read(session_id)
    assert current is not None
    assert current.status is ThreadGoalStatus.BLOCKED
    assert current.tokens_used == 42
    assert current.time_used_seconds == 3
    assert not turns.started


def test_restart_pauses_an_active_goal_instead_of_continuing(
    tmp_path,
    monkeypatch,
) -> None:
    """The service stopped between Turns. Nobody may be watching now, so the
    Goal waits for the user instead of spending tokens on its own."""
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    completed, completion = _terminal_turn(
        thread_id=session_id,
        goal_id=created.id,
        status=TurnStatus.COMPLETED,
    )
    turns.snapshots[completed.id] = _Snapshot(completed, (completion,))
    monkeypatch.setattr(goals, "_continue_if_idle_locked", lambda _goal: None)

    goals.on_turn_settled(completed)
    assert not turns.started

    restarted = GoalExtension(
        ThreadGoalStore(SessionStore(tmp_path / "sessions", use_index=False)),
        turns,
    )
    assert restarted.recover_incomplete() == 0
    assert not turns.started
    paused = restarted.read(session_id)
    assert paused is not None and paused.status is ThreadGoalStatus.PAUSED


def test_stale_goal_tool_cannot_update_a_replacement_goal(tmp_path) -> None:
    goals, turns, session_id = _extension(tmp_path)
    original = goals.create(session_id, objective="First Goal", start=False)
    active = Turn(
        thread_id=session_id,
        ordinal=1,
        prompt="work",
        goal_id=original.id,
        status=TurnStatus.RUNNING,
        started_at=utc_now(),
    )
    turns.active = active
    turns.snapshots[active.id] = _Snapshot(active)
    goals.clear(session_id, expected_goal_id=original.id)
    replacement = goals.create(
        session_id,
        objective="Replacement Goal",
        start=False,
    )

    with pytest.raises(ConflictError):
        goals.update_goal(
            GoalRuntimeContext(
                thread_id=session_id,
                goal_id=original.id,
                turn_id=active.id,
            ),
            status="complete",
            reason="stale request",
        )

    current = goals.read(session_id)
    assert current is not None
    assert current.id == replacement.id
    assert current.status is ThreadGoalStatus.ACTIVE


def test_restart_leaves_a_goal_with_a_queued_turn_active(tmp_path) -> None:
    """The user queued a message before the restart: that is their decision
    to go on, and the queued Turn must not run against a paused Goal."""
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    queued = Turn(
        thread_id=session_id,
        ordinal=1,
        prompt="keep going",
        goal_id=created.id,
        status=TurnStatus.QUEUED,
    )
    turns.snapshots[queued.id] = _Snapshot(queued)

    restarted = GoalExtension(
        ThreadGoalStore(SessionStore(tmp_path / "sessions", use_index=False)),
        turns,
    )
    restarted.recover_incomplete()

    current = restarted.read(session_id)
    assert current is not None and current.status is ThreadGoalStatus.ACTIVE
    assert not turns.started

    # The queued Turn approved itself, not more: once it settles, the Goal
    # pauses instead of continuing on its own.
    done = replace(queued, status=TurnStatus.COMPLETED, completed_at=utc_now())
    completion = Item(
        thread_id=session_id,
        turn_id=done.id,
        ordinal=1,
        kind=ItemKind.COMPLETION,
        status=ItemStatus.COMPLETED,
        summary="settled",
        payload={"usage": {"total_tokens": 7}},
    )
    turns.snapshots[done.id] = _Snapshot(done, (completion,))
    restarted.on_turn_settled(done)

    paused = restarted.read(session_id)
    assert paused is not None and paused.status is ThreadGoalStatus.PAUSED
    assert not turns.started


def test_a_goal_turn_count_leaves_out_turns_still_queued(tmp_path) -> None:
    goals, turns, session_id = _extension(tmp_path)
    created = goals.create(session_id, objective="Ship", start=False)
    running = Turn(
        thread_id=session_id,
        ordinal=1,
        prompt="work",
        goal_id=created.id,
        status=TurnStatus.RUNNING,
    )
    turns.snapshots[running.id] = _Snapshot(running)
    for ordinal in (2, 3):
        queued = Turn(
            thread_id=session_id,
            ordinal=ordinal,
            prompt="later",
            goal_id=created.id,
            status=TurnStatus.QUEUED,
        )
        turns.snapshots[queued.id] = _Snapshot(queued)

    context = GoalRuntimeContext(
        thread_id=session_id, goal_id=created.id, turn_id=running.id
    )
    assert goals.goal_turn_count(context) == 1
