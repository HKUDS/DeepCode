"""TUI attachment using the shared service, with no local execution owner."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from pathlib import Path

from app_server.blocking_client import BlockingServiceClient
from app_server.protocol.notifications import ITEM_DELTA, SERVER_WARNING
from app_server.service_state import ServiceFiles
from cli.rpc_models import from_view
from cli.service_catalogs import (
    ServiceGoals,
    ServiceLLM,
    ServiceMCP,
    ServicePlugins,
    ServiceSkills,
)
from cli.service_events import ServiceEventRenderer
from cli.service_turns import ServiceTurns
from cli.thread_client import ThreadListing, TurnDelivery, turn_access_summary
from core.application.errors import ProjectNotTrustedError
from core.application.views import approval_view
from core.application.interactive_turn_router import InteractiveTurnRouter
from core.domain.approval import Approval, ApprovalStatus
from core.domain.common import new_id
from core.domain.event import DomainEvent
from core.domain.execution_profile import ExecutionProfile
from core.domain.execution_security import ExecutionSecurityProfile
from core.domain.message_provenance import ClientSurface
from core.domain.project import Project, TrustState
from core.domain.thread import Thread
from core.events import ErrorEvent, Event
from core.persistence.database import default_database_path
from core.sessions import SessionStore

logger = logging.getLogger(__name__)

# How long the event pump keeps retrying an unreachable service before it
# stops and points the user at /reconnect (which can start it again).
_RECONNECT_WINDOW_S = 120.0
# The pump renders the events and streamed text the service pushes. It
# replays the Session's event log when it may have missed some, and also this
# often in case a push went missing without a warning.
_SAFETY_REPLAY_S = 10.0
# Pushes waiting to be rendered; past this, the oldest are dropped for a replay.
_PUSH_BACKLOG = 4096
# Pushed instead of an event: replay before rendering more.
_REPLAY = object()


class ServiceThreadClient:
    runtime_mode = "service"

    def __init__(
        self,
        *,
        workspace,
        model,
        connection_id,
        reasoning_effort,
        max_iterations,
        streaming,
        trust_workspace=False,
        resume_id=None,
        store=None,
        event_sink=None,
        database=None,
        surface="cli",
    ):
        if max_iterations is not None:
            raise ValueError("--max-iterations is not supported by the shared service")
        self.workspace = str(Path(workspace or Path.cwd()).expanduser().resolve())
        self._event_sink = event_sink
        self._domain_task = None
        self._renderer = ServiceEventRenderer()
        # What a running Turn had shown before this client selected its
        # Session, rendered before anything newer: its events, then the
        # approvals it waits on.
        self._joined = []
        self._joined_approvals = []
        self._domain_sink = None
        self._selection_generation = 0
        self._sequence = 0
        # Pushes from the RPC thread, taken by the pump or by drain_events.
        self._inbox = deque()
        self._push_loop = None
        self._pushed = None  # set on the pump's loop when the inbox fills
        self.rpc = BlockingServiceClient(
            ServiceFiles(database or default_database_path()),
            surface=surface,
            notify=self._on_push,
            on_close=lambda: self._hand_to_pump(_REPLAY),
        )
        try:
            self.llm = ServiceLLM(self.rpc)
            self.skills = ServiceSkills(self.rpc)
            self.plugins = ServicePlugins(self.rpc)
            self.mcp = ServiceMCP(self.rpc)
            self.goals = ServiceGoals(self.rpc)
            self.turns = ServiceTurns(self.rpc)
            self.router = InteractiveTurnRouter(
                self.turns, client_surface=ClientSurface.CLI
            )
            diagnostics = self.rpc.call("diagnostics/read", {})["diagnostics"]
            self.store = store or SessionStore(Path(diagnostics["sessionStorePath"]))
            if resume_id is None:
                project = self.rpc.call(
                    "project/add",
                    {
                        "path": self.workspace,
                        "trustState": "trusted" if trust_workspace else "untrusted",
                    },
                )["project"]
                self.project = from_view(Project, project)
                if trust_workspace and not self.project_trusted:
                    self.project = from_view(
                        Project,
                        self.rpc.call(
                            "project/update",
                            {"projectId": self.project.id, "trustState": "trusted"},
                        )["project"],
                    )
                self._require_trust()
                value = self.rpc.call(
                    "thread/start",
                    {
                        "projectId": self.project.id,
                        "title": "New task",
                        "connectionId": connection_id,
                        "model": model,
                        "reasoningEffort": reasoning_effort,
                    },
                )
                self._replace_thread(from_view(Thread, value["thread"]))
            else:
                existing = from_view(
                    Thread,
                    self.rpc.call("thread/read", {"threadId": resume_id})["thread"],
                )
                if workspace is None:
                    self.workspace = existing.workspace_path
                project = (
                    self.rpc.call("project/add", {"path": self.workspace})["project"]
                    if workspace is not None
                    else self.rpc.call(
                        "project/read", {"projectId": existing.project_id}
                    )["project"]
                )
                self.project = from_view(Project, project)
                if trust_workspace:
                    self.project = from_view(
                        Project,
                        self.rpc.call(
                            "project/update",
                            {"projectId": self.project.id, "trustState": "trusted"},
                        )["project"],
                    )
                self._require_trust()
                value = self.rpc.call(
                    "thread/resume",
                    {"sessionId": resume_id, "workspacePath": self.workspace},
                )
                self._replace_thread(from_view(Thread, value["thread"]))
                if surface != "headless" and (
                    model is not None
                    or connection_id is not None
                    or reasoning_effort is not None
                ):
                    self.switch_execution(
                        connection_id=connection_id or self.thread.connection_id,
                        model=model or self.thread.model,
                        reasoning_effort=reasoning_effort
                        if reasoning_effort is not None
                        else self.thread.reasoning_effort,
                        context_window=self.thread.context_window,
                    )
        except BaseException:
            self.rpc.close()
            raise

    @property
    def session_id(self):
        return self.thread.id

    @property
    def model(self):
        return self.execution_profile.model_id

    @property
    def project_trusted(self):
        return self.project.trust_state is TrustState.TRUSTED

    @property
    def access_preset_override(self):
        return self.thread.access_preset_override

    def _require_trust(self):
        if not self.project_trusted:
            raise ProjectNotTrustedError(
                "Project is untrusted; inspect it and use --trust explicitly"
            )

    def _replace_thread(self, thread):
        project = from_view(
            Project,
            self.rpc.call("project/read", {"projectId": thread.project_id})["project"],
        )
        if project.trust_state is not TrustState.TRUSTED:
            raise ProjectNotTrustedError(
                "Project is untrusted; inspect it and use --trust explicitly"
            )
        profile = self.rpc.call("thread/execution/read", {"threadId": thread.id})
        execution = ExecutionProfile.from_dict(profile["executionProfile"])
        security = ExecutionSecurityProfile.from_dict(profile["securityProfile"])
        if execution is None or security is None:
            raise ValueError("Service returned an invalid execution profile")
        sequence = self.rpc.call("event/replay", {"threadId": thread.id, "limit": 1})[
            "headSequence"
        ]
        # Read after the head: an event between the two is replayed, and the
        # renderer skips what the snapshot already showed.
        running = self._running_turn(thread.id)
        renderer = ServiceEventRenderer()
        joined, approvals = [], []
        if running is not None:
            joined = renderer.join(running.turn.id, running.items)
            approvals = [
                DomainEvent(
                    sequence=max(1, sequence),
                    type="approval.requested",
                    thread_id=thread.id,
                    turn_id=running.turn.id,
                    payload={"approval": approval_view(approval)},
                )
                for approval in running.approvals
                if approval.status is ApprovalStatus.PENDING
            ]
        # Everything that can fail is done: switch in one step.
        self.thread, self.project = thread, project
        self.execution_profile, self._security = execution, security
        self._sequence, self._renderer = sequence, renderer
        self._joined, self._joined_approvals = joined, approvals
        self._selection_generation += 1
        if running is not None:
            self._hand_to_pump(_REPLAY)  # wakes the pump to show it now

    def access_summary(self):
        override = self.thread.access_preset_override
        if override is not None:
            return override.value.replace("_", " ")
        profile = self._security
        if profile.access_preset is not None:
            return f"default ({profile.access_preset.value.replace('_', ' ')})"
        return f"legacy ({profile.permission_mode.value})"

    def frozen_access_summaries(self):
        turns = self.turns.list_for_thread(self.thread.id)
        current = next(
            (
                turn
                for turn in turns
                if turn.status.value in {"running", "waiting_approval"}
            ),
            None,
        )
        return turn_access_summary(current) if current else None, tuple(
            turn_access_summary(turn) for turn in turns if turn.status.value == "queued"
        )

    def send(self, prompt, *, skill_ids=()):
        active = self.turns.executing_for_thread(self.thread.id)
        result = self.router.send(
            self.thread.id,
            prompt=prompt,
            message_id=new_id("tinp"),
            cached_active_turn_id=active.id if active else None,
            skill_ids=skill_ids,
        )
        if result.delivery.value in {"started", "queued"}:
            self._title_from_first_prompt(prompt)
        return TurnDelivery(result.delivery.value, result.turn)

    def queue(self, prompt, *, skill_ids=()):
        snapshot = self.turns.enqueue(
            self.thread.id,
            prompt=prompt,
            message_id=new_id("tinp"),
            skill_ids=skill_ids,
        )
        self._title_from_first_prompt(prompt)
        return TurnDelivery("queued", snapshot.turn)

    def has_active_turn(self):
        return self.turns.active_for_thread(self.thread.id) is not None

    def rename_thread(self, title):
        self.thread = from_view(
            Thread,
            self.rpc.call(
                "thread/rename", {"threadId": self.thread.id, "title": title}
            )["thread"],
        )
        return self.thread

    def delete_session(self, session_id):
        if session_id == self.thread.id:
            raise RuntimeError("cannot delete the current Session; /new first")
        self.rpc.call("thread/delete", {"threadId": session_id})

    def last_terminal_turn(self):
        return next(
            (
                turn
                for turn in reversed(self.turns.list_for_thread(self.thread.id))
                if turn.status.is_terminal
            ),
            None,
        )

    def retry_turn(self, turn_id):
        return self.turns.retry(turn_id, use_current_selection=True).turn

    def list_turns(self):
        return self.turns.list_for_thread(self.thread.id)

    def rewind_preview(self, turn_id):
        return self.rpc.call(
            "thread/rewind/preview", {"threadId": self.thread.id, "turnId": turn_id}
        )

    def rewind(self, turn_id, last_turn_id, files):
        return self.rpc.call(
            "thread/rewind",
            {
                "threadId": self.thread.id,
                "turnId": turn_id,
                "lastTurnId": last_turn_id,
                "files": files,
            },
        )

    def undo_rewind(self, rewind_id):
        return self.rpc.call(
            "thread/rewind/undo",
            {"threadId": self.thread.id, "rewindId": rewind_id},
        )

    def interrupt(self):
        active = self.turns.active_for_thread(self.thread.id)
        return self.turns.interrupt(self.thread.id, active.id) if active else None

    def pending_approval(self):
        active = self.turns.executing_for_thread(self.thread.id)
        if active is None:
            return None
        return next(
            (
                approval
                for approval in self.turns.read(active.id).approvals
                if approval.status is ApprovalStatus.PENDING
            ),
            None,
        )

    def respond_to_approval(self, approval_id, decision):
        return from_view(
            Approval,
            self.rpc.call(
                "approval/respond",
                {"approvalId": approval_id, "decision": decision.value},
            )["approval"],
        )

    async def wait_until_idle(self):
        while await asyncio.to_thread(self.has_active_turn):
            await asyncio.sleep(0.05)
        await self.drain_events_async()
        await asyncio.sleep(0)

    def _require_idle(self):
        if self.has_active_turn():
            raise RuntimeError(
                "the current Turn is still active; stop it before changing Session"
            )

    def new_thread(self, *, title=""):
        self._require_idle()
        # Carry over only what this Session chose explicitly. A Session that
        # follows the defaults starts its successor on the defaults too, as a
        # Desktop "new task" does; passing the resolved profile pinned
        # whatever the default model happened to be at that moment.
        current = self.thread
        value = self.rpc.call(
            "thread/start",
            {
                "projectId": self.project.id,
                "title": title.strip() or "New task",
                "connectionId": current.connection_id,
                "model": current.model,
                "reasoningEffort": current.reasoning_effort,
                "contextWindow": current.context_window,
            },
        )
        self._replace_thread(from_view(Thread, value["thread"]))
        return self.thread

    def resume(self, session_id):
        self._require_idle()
        existing = from_view(
            Thread, self.rpc.call("thread/read", {"threadId": session_id})["thread"]
        )
        project = from_view(
            Project,
            self.rpc.call("project/read", {"projectId": existing.project_id})[
                "project"
            ],
        )
        if project.trust_state is not TrustState.TRUSTED:
            raise ProjectNotTrustedError("Project is untrusted")
        value = self.rpc.call(
            "thread/resume", {"sessionId": session_id, "workspacePath": self.workspace}
        )
        self._replace_thread(from_view(Thread, value["thread"]))
        self._require_trust()
        return self.thread

    def list_recent(self, *, limit, include_all):
        result = self.rpc.call(
            "thread/list",
            {"cwd": None if include_all else self.workspace, "limit": limit},
        )
        listings = []
        for value in result["threads"]:
            thread = from_view(Thread, value)
            session = self.store.get_session(thread.id)
            if session and session.messages:
                listings.append(
                    ThreadListing(
                        thread.id,
                        thread.title,
                        len(session.messages),
                        thread.updated_at,
                        thread.workspace_path,
                        thread.id == self.thread.id,
                    )
                )
        return listings

    def switch_execution(
        self, *, connection_id, model, reasoning_effort, context_window
    ):
        value = self.rpc.call(
            "thread/execution/update",
            {
                "threadId": self.thread.id,
                "connectionId": connection_id,
                "model": model,
                "reasoningEffort": reasoning_effort,
                "contextWindow": context_window,
            },
        )
        self.thread = from_view(Thread, value["thread"])
        profile = self.rpc.call("thread/execution/read", {"threadId": self.thread.id})
        self.execution_profile = ExecutionProfile.from_dict(profile["executionProfile"])
        return self.execution_profile

    def set_access_preset(self, access_preset):
        value = self.rpc.call(
            "thread/permission/update",
            {
                "threadId": self.thread.id,
                "accessPreset": access_preset.value if access_preset else None,
                "riskAcknowledged": access_preset is not None
                and access_preset.value == "full_access",
            },
        )
        self.thread = from_view(Thread, value["thread"])
        return self.thread

    def set_agent_preset(self, preset_id):
        self.rpc.call(
            "preset/select", {"threadId": self.thread.id, "agentPreset": preset_id}
        )
        return self.refresh_thread()

    def current_agent_preset_id(self):
        return self.rpc.call("preset/current", {"threadId": self.thread.id})[
            "agentPreset"
        ]

    def refresh_thread(self):
        thread_id = self.thread.id
        thread = from_view(
            Thread, self.rpc.call("thread/read", {"threadId": thread_id})["thread"]
        )
        profile = self.rpc.call("thread/execution/read", {"threadId": thread_id})
        execution = ExecutionProfile.from_dict(profile["executionProfile"])
        security = ExecutionSecurityProfile.from_dict(profile["securityProfile"])
        if execution is None or security is None:
            raise ValueError("Service returned an invalid execution profile")
        if self.thread.id == thread_id:
            self.thread, self.execution_profile, self._security = (
                thread,
                execution,
                security,
            )
        return self.thread

    def clear_context(self):
        self.rpc.call("thread/context/clear", {"threadId": self.thread.id})

    async def compact_context(self):
        return await asyncio.to_thread(
            self.rpc.call, "thread/context/compact", {"threadId": self.thread.id}
        )

    def set_event_loop(self, loop):
        # Events are consumed on the TUI loop by the bounded pump below.
        pass

    def _consume_page(self, page):
        resynced = False
        for value in page["events"]:
            event = from_view(DomainEvent, value)
            if event.sequence <= self._sequence:
                continue
            if event.sequence != self._sequence + 1:
                self._resync(
                    f"events {self._sequence + 1}-{event.sequence - 1} were missing",
                    announce=not resynced,
                )
                resynced = True
            try:
                if self._domain_sink:
                    self._domain_sink(event)
                self._emit(self._renderer.convert(event))
            except Exception as exc:  # noqa: BLE001 - one bad event must not stop the TUI
                logger.exception("could not render service event %s", event.type)
                self._resync(
                    f"a {event.type} event could not be shown ({type(exc).__name__})",
                    announce=not resynced,
                )
                resynced = True
            self._sequence = event.sequence

    def _running_turn(self, thread_id):
        """The Session's running Turn as it stands now, or None."""

        try:
            active = self.turns.executing_for_thread(thread_id)
            return self.turns.read(active.id) if active else None
        except (RuntimeError, OSError):
            logger.exception("could not read the running Turn")
            return None

    def _show_joined(self):
        joined, approvals = self._joined, self._joined_approvals
        self._joined, self._joined_approvals = [], []
        self._emit(joined)
        for approval in approvals:
            if self._domain_sink:
                self._domain_sink(approval)

    def _resync(self, reason, *, announce=True):
        # The screen already has the running Turn's text so far: follow it
        # from here without showing that again.
        self._renderer = ServiceEventRenderer()
        running = self._running_turn(self.thread.id)
        if running is not None:
            self._renderer.seed(running.items, turn_id=running.turn.id)
        if announce:
            self._notify_connection(
                f"The display was resynchronized with the service: {reason}."
            )

    def _notify_connection(self, message):
        if self._event_sink:
            self._event_sink(Event("connection", ErrorEvent(message)))

    def drain_events(self):
        """Render what happened since the last call (for callers without the pump)."""

        self._show_joined()
        through = None
        while True:
            params = {"threadId": self.thread.id, "after": self._sequence, "limit": 100}
            if through is not None:
                params["through"] = through
            page = self.rpc.call("event/replay", params)
            through = page["headSequence"]
            self._consume_page(page)
            if not page["hasMore"]:
                break
        pushed, _ = self._take_pushes()
        for turn_id in self._render_pushed(pushed):
            items = self._streamed_items(turn_id)
            if items is not None:
                self._emit(self._renderer.convert_streamed(items))

    async def drain_events_async(self):
        self._show_joined()
        through = None
        generation = self._selection_generation
        while True:
            params = {"threadId": self.thread.id, "after": self._sequence, "limit": 100}
            if through is not None:
                if through <= self._sequence:
                    return
                params["through"] = through
            page = await asyncio.to_thread(self.rpc.call, "event/replay", params)
            if generation != self._selection_generation:
                return
            through = page["headSequence"]
            self._consume_page(page)
            if not page["hasMore"]:
                return

    def _on_push(self, message):
        """Runs on the RPC thread for each notification the service pushes."""
        params = message.get("params") or {}
        method = message.get("method")
        if method == SERVER_WARNING:
            if params.get("replayRequired"):
                self._hand_to_pump(_REPLAY)
        elif method == ITEM_DELTA or "eventId" in params:
            self._hand_to_pump(params)

    def _hand_to_pump(self, value):
        if len(self._inbox) >= _PUSH_BACKLOG:
            self._inbox.clear()
            value = _REPLAY  # The log recovers the events; streamed text is read.
        self._inbox.append(value)
        loop, pushed = self._push_loop, self._pushed
        if loop is not None:
            try:
                loop.call_soon_threadsafe(pushed.set)
            except RuntimeError:
                pass  # The TUI loop has already closed.

    def _take_pushes(self):
        """This Session's pushes in arrival order, and whether to replay first."""

        values = []
        while self._inbox:
            values.append(self._inbox.popleft())
        replay = any(value is _REPLAY for value in values)
        pushed = [
            value
            for value in values
            if value is not _REPLAY and value["threadId"] == self.thread.id
        ]
        expected = self._sequence + 1
        for value in pushed:
            if "sequence" in value:
                if value["sequence"] > expected:
                    replay = True  # A push is missing between these.
                expected = max(expected, value["sequence"] + 1)
        return pushed, replay

    async def _next_pushes(self):
        self._pushed.clear()
        if not self._inbox:
            try:
                await asyncio.wait_for(self._pushed.wait(), _SAFETY_REPLAY_S)
            except TimeoutError:
                return [], True
        return self._take_pushes()

    def _render_pushed(self, pushed):
        """Render pushes in order; returns the Turns whose stream missed a delta."""

        self._show_joined()
        gaps = set()
        for value in pushed:
            if "eventId" in value:
                # Events a replay already rendered are skipped by sequence.
                self._consume_page({"events": [value]})
                continue
            rendered = self._renderer.convert_live(value)
            if rendered is None:
                gaps.add(value["turnId"])
            else:
                self._emit(rendered)
        return gaps

    def _streamed_items(self, turn_id):
        """The Turn's items with the text streamed so far, or None."""

        try:
            return self.turns.read(turn_id).items
        except (RuntimeError, OSError) as exc:
            # Its completion still brings the whole text.
            logger.warning("could not read streamed text of turn %s: %s", turn_id, exc)
            return None

    def _emit(self, rendered):
        for event in rendered:
            if self._event_sink:
                self._event_sink(event)

    async def start_domain_events(self, sink):
        if self._domain_task is not None and not self._domain_task.done():
            return
        self._domain_sink = sink
        self._pushed = asyncio.Event()
        self._push_loop = asyncio.get_running_loop()

        async def pump():
            replay = True  # Catch up on what happened before the pump ran.
            failing_since = None
            failures = 0
            while True:
                generation = self._selection_generation
                pushed = []
                if not replay:
                    pushed, replay = await self._next_pushes()
                if replay:
                    try:
                        await self.drain_events_async()
                    except (RuntimeError, OSError) as exc:
                        failing_since = failing_since or time.monotonic()
                        if not self._replay_failed(exc, failures, failing_since):
                            return
                        failures += 1
                        await asyncio.sleep(min(5, 0.25 * 2**failures))
                        continue
                    replay, failing_since, failures = False, None, 0
                if generation != self._selection_generation:
                    continue
                for turn_id in self._render_pushed(pushed):
                    items = await asyncio.to_thread(self._streamed_items, turn_id)
                    if items is not None and generation == self._selection_generation:
                        self._emit(self._renderer.convert_streamed(items))

        self._domain_task = asyncio.create_task(pump())

    def _replay_failed(self, exc, failures, failing_since):
        """Tell the user what a failed replay means; False stops the pump."""
        code = getattr(exc, "code", None)
        if code == "THREAD_NOT_FOUND":
            self._notify_connection(
                "This Session no longer exists in the service; it may have been "
                "deleted elsewhere. Use /new or /resume."
            )
            return False
        if code == "THREAD_UNREADABLE":
            # Its file is locked, syncing or unreadable for now: keep trying.
            if failures == 0:
                self._notify_connection(f"{exc} Trying again until it can be read.")
            return True
        # An internal error is an answer: the service is reachable, perhaps
        # briefly unable to read its database. Saying so mid-answer would split
        # the text, so it is only logged unless it persists.
        answered = code == "INTERNAL_ERROR"
        if time.monotonic() - failing_since >= _RECONNECT_WINDOW_S:
            self._notify_connection(
                f"The DeepCode service keeps failing to send this Session's "
                f"updates ({exc}). Use /reconnect to try again, or see "
                "`deepcode service logs`."
                if answered
                else "Still cannot reach the DeepCode service. Use /reconnect to "
                "start it again, or check `deepcode service status`."
            )
            return False
        if failures == 0:
            if answered:
                logger.warning("Could not replay Session events: %s", exc)
            else:
                self._notify_connection(
                    f"Lost connection to the DeepCode service ({exc}). Retrying "
                    "for up to 2 minutes; tasks it already accepted keep running."
                )
        return True

    async def reconnect(self):
        """Reconnect, starting the service again if it is no longer running."""

        await self.stop_domain_events()
        await asyncio.to_thread(self.rpc.reconnect, start=True)
        # The renderer stays: it knows how much streamed text is on screen,
        # and the replay brings whatever happened while disconnected.
        await self.start_domain_events(self._domain_sink)

    async def stop_domain_events(self):
        self._push_loop = None
        if self._domain_task is not None:
            self._domain_task.cancel()
            await asyncio.gather(self._domain_task, return_exceptions=True)
            self._domain_task = None

    async def close(self):
        await self.stop_domain_events()
        await asyncio.to_thread(self.rpc.close)

    def _title_from_first_prompt(self, prompt):
        if self.thread.title == "New task" and prompt.strip():
            try:
                self.rename_thread(prompt.strip().splitlines()[0][:60])
            except (RuntimeError, OSError):
                # Admission already succeeded. A presentation write cannot
                # make the composer report that the submitted input failed.
                pass
