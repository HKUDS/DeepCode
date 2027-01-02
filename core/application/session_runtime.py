"""Long-lived AgentSession runtimes keyed by canonical SessionStore identity."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
import threading
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from core.private_storage import ensure_private_directory, open_private_file

from core.agent_presets import METADATA_KEY as PRESET_METADATA_KEY
from core.agent_presets import AgentPresetSnapshot
from core.agent_runtime.goal_runtime import (
    GoalRuntimeContext,
    GoalRuntimeHandler,
    GoalRuntimeRouter,
)
from core.agent_runtime.injections import (
    TurnInputMailbox,
    TurnInputReservation,
    TurnRuntimeInput,
)
from core.application.agent_adapter import (
    AgentSessionFactory,
    AgentSessionPort,
    ApprovalCallback,
)
from core.application.errors import (
    ConflictError,
    ThreadNotFoundError,
    ThreadUnreadableError,
)
from core.domain.execution_permission import ExecutionPermissionMode
from core.domain.execution_profile import ExecutionProfile
from core.domain.execution_security import ExecutionSecurityProfile
from core.domain.message_provenance import InputDeliveryState, TurnInputSource
from core.file_lock import FileLease
from core.harness.hooks.trust import declaration_digest
from core.sessions import Session, SessionStore
from core.sessions.transcript import (
    COMPACTION_META,
    new_records_from_history,
    visible_kernel_history,
)
from core.skills.host import SkillWorkspaceRegistry

if TYPE_CHECKING:
    from core.harness.hooks.trust import ProjectHookApproval

logger = logging.getLogger(__name__)

# How often a Turn re-checks a Session that `/compact` is still rewriting.
_COMPACTION_POLL_SECONDS = 0.05
_MODEL_CHANGE_NOTE = (
    "[Note from DeepCode, not from the user] The user chose another model. Up to "
    "here {previous} answered, from here on you do: {model}. What the answers above "
    "say they can or cannot do, such as seeing pictures, does not hold for you. If "
    "the user asks for that again, try it with your tools."
)


class ApprovalRouter:
    """Keep a stable AgentSession callback while Turns provide fresh context."""

    def __init__(self) -> None:
        self.current: ApprovalCallback | None = None

    async def __call__(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        reason: str | None,
    ) -> bool:
        callback = self.current
        if callback is None:
            return False
        result = callback(tool_name, arguments, reason)
        if inspect.isawaitable(result):
            result = await result
        return bool(result)


class HistoryRouter:
    """Keep a stable AgentSession history sink while Turns provide the recorder."""

    def __init__(self) -> None:
        self.current: Callable[[list[dict[str, Any]]], None] | None = None

    def __call__(self, history: list[dict[str, Any]]) -> None:
        recorder = self.current
        if recorder is not None:
            recorder(history)


@dataclass(slots=True)
class LiveSessionRuntime:
    session_id: str
    workspace: str
    model: str | None
    execution_profile: ExecutionProfile | None
    execution_security_profile: ExecutionSecurityProfile | None
    permission_mode_override: ExecutionPermissionMode | None
    agent: AgentSessionPort
    approvals: ApprovalRouter
    history: HistoryRouter
    # The state of the canonical Session the agent's history is in step with.
    canonical_mark: tuple[int, str] | None
    runtime_key: object
    inputs: TurnInputMailbox
    inputs_enabled: bool
    goals: GoalRuntimeRouter
    goals_enabled: bool
    # The project hook approval the agent was built under; a rebuild keeps it.
    project_hook_approval: ProjectHookApproval | None = None
    active: bool = False
    # Held for the duration of one execution window: the cross-process
    # guarantee that only one process runs this Session at a time.
    run_lease: FileLease | None = None
    # Set while `/compact` rewrites the resident history. Compaction runs on
    # an RPC thread, not on the Turn worker, so a Turn that arrives meanwhile
    # waits for it rather than running on the same agent at the same time.
    compacting: bool = False


class SessionRuntimeRegistry:
    """Retain one AgentSession per loaded Thread, with bounded idle residency."""

    def __init__(
        self,
        store: SessionStore,
        factory: AgentSessionFactory,
        *,
        max_live_sessions: int = 16,
        holder_label: str | None = None,
        skill_hosts: SkillWorkspaceRegistry | None = None,
    ) -> None:
        if max_live_sessions < 1:
            raise ValueError("max_live_sessions must be positive")
        self.store = store
        self.factory = factory
        self.max_live_sessions = max_live_sessions
        # Names this process in the refusal another process sees.
        self.holder_label = (
            holder_label or f"another DeepCode process (pid {os.getpid()})"
        )
        self.skill_hosts = skill_hosts
        self._runtimes: OrderedDict[str, LiveSessionRuntime] = OrderedDict()
        self._mailbox_lock = threading.Lock()
        self._mailboxes: dict[str, TurnInputMailbox] = {}
        # The record a committed Steer is written with when the Turn reads
        # it, by (session, message id); a Steer never read leaves no record.
        self._steer_records: dict[tuple[str, str], dict[str, Any]] = {}
        # Notes a running Turn will not read, held until it ends (see the
        # note sink), by session.
        self._held_notes: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        self._goal_handler: GoalRuntimeHandler | None = None
        self._goal_runtimes: dict[str, GoalRuntimeRouter] = {}

    def configure_goal_handler(self, handler: GoalRuntimeHandler) -> None:
        """Attach application persistence without rebuilding live sessions."""

        with self._mailbox_lock:
            self._goal_handler = handler
            for runtime in self._goal_runtimes.values():
                runtime.configure(handler)

    async def acquire(
        self,
        session_id: str,
        *,
        workspace: str,
        model: str | None,
        execution_profile: ExecutionProfile | None = None,
        execution_security_profile: ExecutionSecurityProfile | None = None,
        permission_mode_override: ExecutionPermissionMode | None = None,
        approval_callback: ApprovalCallback,
        history_recorder: Callable[[list[dict[str, Any]]], None] | None = None,
        project_hook_approval: ProjectHookApproval | None = None,
    ) -> AgentSessionPort:
        """Take the Session's agent for one Turn.

        ``history_recorder`` receives the model history as the agent reports
        it, for the Turn to record as it happens. ``project_hook_approval``
        decides which project hooks the agent may run; a different approval
        rebuilds the agent, so a new approval applies from the next Turn.
        """
        await self._wait_for_compaction(session_id)
        canonical = self.store.get_session(session_id)
        if canonical is None:
            if not self.store.is_missing(session_id):
                raise ThreadUnreadableError(session_id)
            raise ThreadNotFoundError(f"session not found: {session_id}")

        # The canonical Session carries its own resolved composition (the
        # by-value preset snapshot) — no caller has to thread it through.
        agent_preset = AgentPresetSnapshot.from_metadata(
            canonical.metadata.get(PRESET_METADATA_KEY)
        )
        runtime_key = self._runtime_key(
            workspace=workspace,
            model=model,
            execution_profile=execution_profile,
            execution_security_profile=execution_security_profile,
            permission_mode_override=permission_mode_override,
            agent_preset=agent_preset,
            project_hook_approval=project_hook_approval,
        )
        runtime = self._runtimes.pop(session_id, None)
        if runtime is not None and runtime.active:
            self._runtimes[session_id] = runtime
            raise ConflictError(f"session runtime is already active: {session_id}")
        if runtime is not None and runtime.runtime_key != runtime_key:
            await runtime.agent.aclose()
            runtime = None
        if runtime is None:
            runtime = self._create(
                canonical,
                workspace=workspace,
                model=model,
                execution_profile=execution_profile,
                execution_security_profile=execution_security_profile,
                permission_mode_override=permission_mode_override,
                agent_preset=agent_preset,
                runtime_key=runtime_key,
                project_hook_approval=project_hook_approval,
            )
        else:
            self._catch_up(runtime, canonical)

        # Cross-process gate (the dsh rule, enforced): one live writer per
        # Session. Taken only around an execution window, so another process
        # may hold the Session OPEN and take the next turn once this one
        # settles; what is refused is running at the same time — the case
        # that races the SQLite coordination layer. The OS releases the lock
        # if this process dies, so a crash never wedges the Session.
        run_lease = self.store.acquire_run_lease(session_id, holder=self.holder_label)
        if run_lease is None:
            self._runtimes[session_id] = runtime
            holder = self.store.run_holder(session_id) or "another process"
            raise ConflictError(
                f"session is being run by {holder}: {session_id}",
                user_message=(
                    f"This Session is currently running a turn in {holder}. "
                    "Wait for it to finish there, or continue in that window."
                ),
            )
        runtime.run_lease = run_lease
        runtime.approvals.current = approval_callback
        runtime.history.current = history_recorder
        runtime.active = True
        self._runtimes[session_id] = runtime
        # For a Turn, not for `/compact`, and only now that no other process can
        # be writing to the Session.
        if history_recorder is not None:
            try:
                self._note_model_change(runtime)
            except Exception:  # noqa: BLE001 - the Turn can do without the note
                logger.exception("could not note the new model for %s", session_id)
        await self._evict_idle()
        return runtime.agent

    def prepare_inputs(self, session_id: str, *, turn_id: str) -> None:
        """Claim input ownership before asynchronous Session startup.

        A coordinator claim is durable before the AgentSession coroutine gets
        CPU time. Preparing the mailbox at that boundary lets an immediate
        Steer wait for activation instead of observing a false ``closed``
        state. Whether the adapter supports live input is a factory capability,
        not a property of an already-created runtime.
        """

        if not _accepts_keyword(self.factory.create, "injection_callback"):
            return
        self._mailbox(session_id).prepare(turn_id)

    def activate_inputs(self, session_id: str, *, turn_id: str) -> None:
        """Open injection after the Turn's first user message is durable."""

        runtime = self._runtimes.get(session_id)
        if runtime is None or not runtime.active:
            raise ConflictError(f"session runtime is not active: {session_id}")
        if not runtime.inputs_enabled:
            return
        runtime.inputs.activate(turn_id)

    def activate_goal(
        self,
        session_id: str,
        *,
        context: GoalRuntimeContext,
    ) -> None:
        """Expose Goal tools only for the owning Goal-associated Turn."""

        runtime = self._runtimes.get(session_id)
        if runtime is None or not runtime.active:
            raise ConflictError(f"session runtime is not active: {session_id}")
        if not runtime.goals_enabled:
            return
        runtime.goals.activate(context)

    def release(self, session_id: str, *, turn_id: str | None = None) -> None:
        runtime = self._runtimes.get(session_id)
        if turn_id is not None:
            self._mailbox(session_id).deactivate(turn_id)
            self._goal_runtime(session_id).deactivate(turn_id)
            with self._mailbox_lock:
                for key, record in tuple(self._steer_records.items()):
                    if key[0] == session_id and record.get("turnId") == turn_id:
                        del self._steer_records[key]
        if runtime is None:
            return
        runtime.approvals.current = None
        runtime.history.current = None
        # Still holding the Session, so nothing another process runs next
        # lands ahead of them.
        self._write_held_notes(session_id)
        runtime.active = False
        if runtime.run_lease is not None:
            runtime.run_lease.close()
            runtime.run_lease = None

    def _write_held_notes(self, session_id: str) -> None:
        with self._mailbox_lock:
            held = self._held_notes.pop(session_id, [])
        for text, metadata in held:
            try:
                self.store.append_message(session_id, "user", text, metadata=metadata)
            except Exception:  # noqa: BLE001 - releasing the Session must go on
                logger.exception("could not write a held note for %s", session_id)

    def reserve_input(
        self,
        session_id: str,
        value: TurnRuntimeInput,
    ) -> TurnInputReservation | None:
        """Reserve bounded input only while the expected Turn is active."""

        return self._mailbox(session_id).reserve(value)

    def commit_input(
        self,
        session_id: str,
        reservation: TurnInputReservation,
        *,
        record: dict[str, Any] | None = None,
    ) -> None:
        """Hand reserved input to the Turn; ``record`` is a Steer's metadata.

        The Steer is written to the canonical Session with it when the Turn
        reads it, in the place the model reads it.
        """

        if record is not None:
            with self._mailbox_lock:
                self._steer_records[(session_id, reservation.message_id)] = record
        self._mailbox(session_id).commit(reservation)

    def cancel_input(
        self,
        session_id: str,
        reservation: TurnInputReservation,
    ) -> None:
        self._mailbox(session_id).cancel(reservation)
        with self._mailbox_lock:
            self._steer_records.pop((session_id, reservation.message_id), None)

    def inject_transient(
        self,
        session_id: str,
        value: TurnRuntimeInput,
    ) -> bool:
        """Inject ledger-backed internal context without duplicating persistence."""

        return self._mailbox(session_id).put_transient(value)

    def mark_persisted(self, session_id: str) -> None:
        runtime = self._runtimes.get(session_id)
        canonical = self.store.get_session(session_id)
        if runtime is not None and canonical is not None:
            runtime.canonical_mark = _mark(canonical)

    def mark_stale(self, session_id: str) -> None:
        """Rebuild the resident history from the canonical Session next time."""

        runtime = self._runtimes.get(session_id)
        if runtime is not None:
            runtime.canonical_mark = None

    def _catch_up(self, runtime: LiveSessionRuntime, canonical: Session) -> None:
        """Reload an agent whose history is not the canonical Session's.

        Another DeepCode process appended to the shared Session, or the
        conversation was taken back. Visible JSONL history wins; reloading is
        safer than silently forking.
        """

        if runtime.canonical_mark != (mark := _mark(canonical)):
            runtime.agent.load_history(self._visible_history(canonical))
            runtime.canonical_mark = mark

    def clear_live_history(self, session_id: str) -> None:
        """Start the model's context afresh, preserving canonical history.

        A checkpoint with nothing in it goes into the canonical file, so the
        context stays cleared when the agent is rebuilt from there: for
        another model, after an eviction, or after a restart.
        """

        runtime = self._runtimes.get(session_id)
        if runtime is not None and runtime.active:
            raise ConflictError(f"session runtime is active: {session_id}")
        canonical = self.store.get_session(session_id)
        if canonical is None:
            raise ThreadNotFoundError(f"session not found: {session_id}")
        if canonical.messages:
            run_lease = self._run_lease(session_id)
            try:
                self.store.append_message(
                    session_id,
                    "user",
                    "",
                    metadata={COMPACTION_META: {"reset": True, "retain": 0}},
                )
            finally:
                run_lease.close()
        if runtime is not None:
            runtime.agent.load_history([])
            self.mark_persisted(session_id)

    async def compact_live_history(
        self,
        session_id: str,
        *,
        execution_profile: ExecutionProfile | None = None,
    ) -> dict[str, Any]:
        """Summarize the resident model context in place (`/compact`).

        After replacing the resident history, a compaction checkpoint is
        appended to the canonical file so resume rebuilds the compacted
        shape instead of the pre-compact giant.

        ``execution_profile`` is the Thread's *current* resolved selection;
        when given, a stale idle runtime is rebuilt first (see
        :meth:`_refresh_idle_runtime`).
        """
        runtime = self._runtimes.get(session_id)
        if runtime is None:
            raise ConflictError(
                "No resident context to compact — this Session's context is "
                "rebuilt fresh on its next Turn.",
                user_message=(
                    "DeepCode has not loaded this Session since it started. Send "
                    "a message first; after that it can be compacted."
                ),
            )
        if runtime.active:
            raise ConflictError(f"session runtime is active: {session_id}")
        # Claim the Session the way a Turn does. The run lease refuses a Turn
        # that would execute on it meanwhile (here or in another process);
        # ``active`` keeps eviction, deletion and /clear away from an agent
        # that is mid-summary; ``compacting`` makes a new Turn wait.
        run_lease = self._run_lease(session_id)
        runtime.active = runtime.compacting = True
        try:
            if execution_profile is not None:
                runtime = await self._refresh_idle_runtime(runtime, execution_profile)
            canonical = self.store.get_session(session_id)
            if canonical is None:
                raise ThreadNotFoundError(f"session not found: {session_id}")
            self._catch_up(runtime, canonical)
            compact = getattr(runtime.agent, "compact", None)
            if not callable(compact):
                raise ConflictError(
                    "This Session's runtime does not support manual compaction."
                )
            try:
                report = await compact()
            except RuntimeError as exc:
                # The agent refuses with a stable reason ("still too short to
                # compact", "would not shrink", a failed summary). As a
                # bare RuntimeError the service reported it as "internal error".
                raise ConflictError(str(exc)) from exc
            self.persist_kernel_history(session_id, runtime.agent.history)
            # A message that waited meanwhile and was stopped is only in the file.
            self.mark_stale(session_id)
            return report
        finally:
            runtime.active = runtime.compacting = False
            run_lease.close()

    def _run_lease(self, session_id: str) -> FileLease:
        """The Session, held the way a Turn holds it; refused while one runs."""

        run_lease = self.store.acquire_run_lease(session_id, holder=self.holder_label)
        if run_lease is None:
            holder = self.store.run_holder(session_id) or "another process"
            raise ConflictError(f"session is being run by {holder}: {session_id}")
        return run_lease

    async def _wait_for_compaction(self, session_id: str) -> None:
        """Let an in-flight `/compact` finish before a Turn takes the agent."""

        while True:
            runtime = self._runtimes.get(session_id)
            if runtime is None or not runtime.compacting:
                return
            await asyncio.sleep(_COMPACTION_POLL_SECONDS)

    async def discard(self, session_id: str) -> None:
        """Close and forget one idle runtime after permanent Session deletion."""

        runtime = self._runtimes.pop(session_id, None)
        if runtime is None:
            with self._mailbox_lock:
                self._mailboxes.pop(session_id, None)
                self._goal_runtimes.pop(session_id, None)
            return
        if runtime.active:
            self._runtimes[session_id] = runtime
            raise ConflictError(f"session runtime is active: {session_id}")
        runtime.approvals.current = None
        await runtime.agent.aclose()
        with self._mailbox_lock:
            self._mailboxes.pop(session_id, None)
            self._goal_runtimes.pop(session_id, None)

    async def close_all(self) -> None:
        runtimes = tuple(self._runtimes.values())
        self._runtimes.clear()
        for runtime in runtimes:
            runtime.approvals.current = None
            if runtime.run_lease is not None:
                # Shutdown can arrive mid-turn; hand the Session back.
                runtime.run_lease.close()
                runtime.run_lease = None
            try:
                await runtime.agent.aclose()
            except Exception:
                # Shutdown must continue so every other session gets a chance
                # to release AgentControl and tool subprocesses.
                continue
        with self._mailbox_lock:
            self._mailboxes.clear()
            self._goal_runtimes.clear()

    @property
    def live_session_ids(self) -> tuple[str, ...]:
        return tuple(self._runtimes)

    def _create(
        self,
        canonical: Session,
        *,
        workspace: str,
        model: str | None,
        execution_profile: ExecutionProfile | None,
        execution_security_profile: ExecutionSecurityProfile | None,
        permission_mode_override: ExecutionPermissionMode | None,
        runtime_key: object,
        agent_preset: AgentPresetSnapshot | None = None,
        project_hook_approval: ProjectHookApproval | None = None,
    ) -> LiveSessionRuntime:
        approvals = ApprovalRouter()
        history = HistoryRouter()
        inputs = self._mailbox(canonical.session_id)
        goals = self._goal_runtime(canonical.session_id)
        create = self.factory.create
        create_kwargs = {
            "workspace": workspace,
            "model": model,
            "approval_callback": approvals,
        }
        if agent_preset is not None and _accepts_keyword(create, "agent_preset"):
            create_kwargs["agent_preset"] = agent_preset
        if project_hook_approval is not None and _accepts_keyword(
            create, "project_hook_approval"
        ):
            create_kwargs["project_hook_approval"] = project_hook_approval
        if _accepts_keyword(create, "execution_profile"):
            create_kwargs["execution_profile"] = execution_profile
        if _accepts_keyword(create, "execution_security_profile"):
            create_kwargs["execution_security_profile"] = execution_security_profile
        if _accepts_keyword(create, "permission_mode_override"):
            create_kwargs["permission_mode_override"] = permission_mode_override
        inputs_enabled = _accepts_keyword(create, "injection_callback")
        if inputs_enabled:
            create_kwargs["injection_callback"] = inputs.drain
        if _accepts_keyword(create, "active_turn_id_provider"):
            create_kwargs["active_turn_id_provider"] = lambda: inputs.active_turn_id
        if _accepts_keyword(create, "runtime_input_sink"):
            create_kwargs["runtime_input_sink"] = inputs.put_transient
        if _accepts_keyword(create, "history_sink"):
            create_kwargs["history_sink"] = history
        if _accepts_keyword(create, "subagent_transcript_sink"):
            # The child-autopsy channel: every sub-agent turn dumps its full
            # conversation under the parent Session's own directory, where
            # Goal-ledger companion data already lives. Without it a failed
            # child leaves nothing to inspect but a one-line error string.
            create_kwargs["subagent_transcript_sink"] = self._subagent_transcript_sink(
                canonical.session_id
            )
        if _accepts_keyword(create, "context_note_sink"):
            # Model-visible means logged: the runner reports each mid-turn
            # message it adds to model history that no service persisted —
            # sub-agent results, repeat-call reminders — and this sink appends
            # them to the canonical Session. Without it a resume rebuilds a
            # history the model never actually saw (steering survives, these
            # vanish). ``mark_persisted`` keeps the append from reading as a
            # foreign process's write on the next acquire.
            create_kwargs["context_note_sink"] = self._context_note_sink(
                canonical.session_id, inputs
            )
        goals_enabled = _accepts_keyword(create, "goal_runtime")
        if goals_enabled:
            create_kwargs["goal_runtime"] = goals
        if self.skill_hosts is not None and _accepts_keyword(create, "skill_runtime"):
            create_kwargs["skill_runtime"] = self.skill_hosts.new_runtime(workspace)
        agent = create(**create_kwargs)
        agent.load_history(self._visible_history(canonical))
        return LiveSessionRuntime(
            session_id=canonical.session_id,
            workspace=workspace,
            model=model,
            execution_profile=execution_profile,
            execution_security_profile=execution_security_profile,
            permission_mode_override=permission_mode_override,
            agent=agent,
            approvals=approvals,
            history=history,
            canonical_mark=_mark(canonical),
            runtime_key=runtime_key,
            inputs=inputs,
            inputs_enabled=inputs_enabled,
            goals=goals,
            goals_enabled=goals_enabled,
            project_hook_approval=project_hook_approval,
        )

    async def _refresh_idle_runtime(
        self,
        runtime: LiveSessionRuntime,
        execution_profile: ExecutionProfile,
    ) -> LiveSessionRuntime:
        """Apply acquire's rebuild-on-config-change rule to an idle runtime.

        Turns always pass through :meth:`acquire`, whose runtime-key gate
        rebuilds the agent when the execution configuration changed.
        On-demand maintenance (`/compact`) reuses the resident agent
        directly, so it must honor the same rule — otherwise a model switch
        would keep summarizing with the previous provider/model.
        """
        canonical = self.store.get_session(runtime.session_id)
        if canonical is None:
            raise ThreadNotFoundError(f"session not found: {runtime.session_id}")
        agent_preset = AgentPresetSnapshot.from_metadata(
            canonical.metadata.get(PRESET_METADATA_KEY)
        )
        runtime_key = self._runtime_key(
            workspace=runtime.workspace,
            model=execution_profile.model_id,
            execution_profile=execution_profile,
            execution_security_profile=runtime.execution_security_profile,
            permission_mode_override=runtime.permission_mode_override,
            agent_preset=agent_preset,
            project_hook_approval=runtime.project_hook_approval,
        )
        if runtime_key == runtime.runtime_key:
            return runtime
        await runtime.agent.aclose()
        rebuilt = self._create(
            canonical,
            workspace=runtime.workspace,
            model=execution_profile.model_id,
            execution_profile=execution_profile,
            execution_security_profile=runtime.execution_security_profile,
            permission_mode_override=runtime.permission_mode_override,
            agent_preset=agent_preset,
            runtime_key=runtime_key,
            project_hook_approval=runtime.project_hook_approval,
        )
        # The rebuilt runtime inherits the caller's claim before it becomes
        # visible, so a Turn never sees it as idle mid-compaction.
        rebuilt.active, rebuilt.compacting = runtime.active, runtime.compacting
        self._runtimes[runtime.session_id] = rebuilt
        return rebuilt

    def _mailbox(self, session_id: str) -> TurnInputMailbox:
        with self._mailbox_lock:
            mailbox = self._mailboxes.get(session_id)
            if mailbox is None:
                mailbox = TurnInputMailbox()
                self._mailboxes[session_id] = mailbox
            return mailbox

    def _goal_runtime(self, session_id: str) -> GoalRuntimeRouter:
        with self._mailbox_lock:
            runtime = self._goal_runtimes.get(session_id)
            if runtime is None:
                runtime = GoalRuntimeRouter()
                if self._goal_handler is not None:
                    runtime.configure(self._goal_handler)
                self._goal_runtimes[session_id] = runtime
            return runtime

    def _runtime_key(
        self,
        *,
        workspace: str,
        model: str | None,
        execution_profile: ExecutionProfile | None,
        execution_security_profile: ExecutionSecurityProfile | None,
        permission_mode_override: ExecutionPermissionMode | None,
        agent_preset: AgentPresetSnapshot | None = None,
        project_hook_approval: ProjectHookApproval | None = None,
    ) -> object:
        resolver = getattr(self.factory, "runtime_key", None)
        if callable(resolver):
            kwargs = {"workspace": workspace, "model": model}
            if _accepts_keyword(resolver, "execution_profile"):
                kwargs["execution_profile"] = execution_profile
            if _accepts_keyword(resolver, "execution_security_profile"):
                kwargs["execution_security_profile"] = execution_security_profile
            if _accepts_keyword(resolver, "permission_mode_override"):
                kwargs["permission_mode_override"] = permission_mode_override
            if _accepts_keyword(resolver, "agent_preset"):
                kwargs["agent_preset"] = agent_preset
            factory_key = resolver(**kwargs)
        else:
            factory_key = (
                workspace,
                model,
                (
                    execution_profile.connection_id,
                    execution_profile.config_revision,
                    execution_profile.context_window,
                    execution_profile.max_output_tokens,
                    execution_profile.max_tokens,
                    execution_profile.temperature,
                    execution_profile.reasoning_effort,
                )
                if execution_profile
                else None,
            )
        return (
            factory_key,
            agent_preset.fingerprint() if agent_preset is not None else None,
            (
                permission_mode_override.value
                if permission_mode_override is not None
                else None
            ),
            (
                execution_security_profile.to_dict()
                if execution_security_profile is not None
                else None
            ),
            # A new approval, or changed project hook declarations, rebuild
            # the agent: its hooks engine holds the handlers it was built with.
            project_hook_approval,
            (
                declaration_digest(workspace)
                if project_hook_approval is not None
                else None
            ),
        )

    async def _evict_idle(self) -> None:
        while len(self._runtimes) > self.max_live_sessions:
            victim_id = next(
                (
                    session_id
                    for session_id, runtime in self._runtimes.items()
                    if not runtime.active
                ),
                None,
            )
            if victim_id is None:
                return
            victim = self._runtimes.pop(victim_id)
            await victim.agent.aclose()

    def _subagent_transcript_sink(self, session_id: str):
        """A per-child transcript writer rooted in the Session's directory.

        Transcripts are companion data, not canonical history: they live
        beside the Session JSONL (like the Goal ledger) under ``subagents/``,
        one file per child, replaced whole on every turn so the file is
        always a complete, self-describing snapshot. ``session_guard`` gives
        the same cross-process lock every other companion mutation takes.
        """

        def write(
            agent_id: str,
            task: str,
            status: str,
            messages: list[dict[str, Any]],
        ) -> None:
            safe_id = re.sub(r"[^A-Za-z0-9_-]+", "-", agent_id) or "subagent"
            with self.store.session_guard(session_id) as directory:
                if directory is None:
                    return
                transcripts = ensure_private_directory(directory / "subagents")
                path = transcripts / f"{safe_id}.jsonl"
                header = {
                    "_type": "subagent_transcript",
                    "agentId": agent_id,
                    "task": task,
                    "status": status,
                    "updatedAt": datetime.now(UTC).isoformat(),
                }
                temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
                descriptor = open_private_file(
                    temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                )
                try:
                    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                        for row in (header, *messages):
                            json.dump(row, handle, ensure_ascii=False, default=str)
                            handle.write("\n")
                    os.replace(temporary, path)
                except BaseException:
                    temporary.unlink(missing_ok=True)
                    raise

        return write

    def _note_model_change(self, runtime: LiveSessionRuntime) -> None:
        """Tell a new model that the answers so far are another model's.

        It takes them for its own otherwise, and after one that takes no
        pictures it says that it cannot see any either.
        """

        model, previous = runtime.model, None
        canonical = self.store.get_session(runtime.session_id)
        if canonical is None:
            return
        for message in reversed(canonical.messages):
            metadata = message.metadata or {}
            if metadata.get("source") == TurnInputSource.MODEL_CHANGE.value:
                previous = metadata.get("model")
                break
            # What Paper2Code reports names no model.
            if message.role == "assistant" and metadata.get("executionProfile"):
                previous = metadata["executionProfile"].get("modelId")
                break
        if not model or not previous or previous == model:
            return
        # Whoever runs the endpoint chose these names: one short line, no more.
        named = {
            key: " ".join(str(name).split())[:200]
            for key, name in (("previous", previous), ("model", model))
        }
        self.store.append_message(
            runtime.session_id,
            "user",
            _MODEL_CHANGE_NOTE.format(**named),
            metadata={
                "schemaVersion": 3,
                "delivery": "between_turns",
                "source": TurnInputSource.MODEL_CHANGE.value,
                "model": model,
            },
        )
        canonical = self.store.get_session(runtime.session_id)
        if canonical is not None:
            self._catch_up(runtime, canonical)

    def _context_note_sink(self, session_id: str, inputs: TurnInputMailbox):
        """The runner's mid-turn persistence callback for one live Session."""

        def note(
            content: str,
            source: str,
            *,
            already_in_history: bool = True,
            message_id: str | None = None,
        ) -> None:
            # Kept exactly as the model reads it, or the record would not be
            # recognized as this message and would be written a second time.
            text = str(content or "")
            if not text.strip():
                return
            metadata: dict[str, Any] = {
                "schemaVersion": 3,
                "delivery": ("mid_turn" if already_in_history else "between_turns"),
                "source": source,
                **({"turnId": inputs.active_turn_id} if inputs.active_turn_id else {}),
            }
            if source == TurnInputSource.STEER.value and message_id is not None:
                # A Steer is user input, not a note: it keeps the receipt it
                # was accepted with, and it was delivered since it is read now.
                with self._mailbox_lock:
                    record = self._steer_records.pop((session_id, message_id), None)
                metadata = {
                    "schemaVersion": 3,
                    "messageId": message_id,
                    "source": source,
                    **(record or {}),
                    "deliveryState": InputDeliveryState.ACCEPTED.value,
                }
            runtime = self._runtimes.get(session_id)
            if (
                not already_in_history
                and runtime is not None
                and runtime.history.current is not None
            ):
                # A Turn is writing this Session as it happens, and will not
                # read this (a sub-agent result its full or closing mailbox
                # refused). Written now it could land between a tool call and
                # its result, which providers refuse; it is written when the
                # Turn ends, for the next Turn to read.
                with self._mailbox_lock:
                    self._held_notes.setdefault(session_id, []).append((text, metadata))
                return
            stored = self.store.append_message(
                session_id,
                "user",
                text,
                metadata=metadata,
            )
            if stored is None:
                return
            # ``already_in_history`` decides whether the live runtime's model
            # history holds this text. Mid-turn notes do (the runner adds each
            # one right after reporting it), so the count is synced to keep
            # the resident history authoritative. A note written
            # AFTER its Turn closed — a sub-agent result that lost the
            # delivery race — is only in the canonical log, so the count is
            # deliberately left stale: the next acquire sees the mismatch and
            # reloads visible history, which is exactly what carries the
            # message into the model's next Turn.
            if already_in_history:
                self.mark_persisted(session_id)

        return note

    def persist_kernel_history(
        self,
        session_id: str,
        history: object,
        extra_metadata: dict[str, Any] | None = None,
    ) -> None:
        """Append model-visible history that is not yet in the canonical file."""
        canonical = self.store.get_session(session_id)
        if canonical is None:
            return
        extra = extra_metadata or {}
        for record in new_records_from_history(history or (), canonical.messages):
            metadata = {**(record.metadata or {}), **extra}
            stored = self.store.append_message(
                session_id,
                record.role,
                record.content,
                metadata=metadata or None,
            )
            if stored is None:
                return
        self.mark_persisted(session_id)

    @staticmethod
    def _visible_history(session: Session) -> list[dict[str, Any]]:
        return visible_kernel_history(session.messages)


def _mark(session: Session) -> tuple[int, str]:
    """Tells one state of a conversation from another. Its length alone does
    not: a Session taken back can have grown to the same length again."""

    messages = session.messages
    return len(messages), messages[-1].timestamp if messages else ""


def _accepts_keyword(callable_object, name: str) -> bool:
    parameters = inspect.signature(callable_object).parameters.values()
    return any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD or parameter.name == name
        for parameter in parameters
    )


__all__ = [
    "ApprovalRouter",
    "HistoryRouter",
    "LiveSessionRuntime",
    "SessionRuntimeRegistry",
]
