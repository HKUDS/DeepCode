"""Take a conversation, and the files it changed, back to before a message."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import subprocess
import threading
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from core.application.errors import (
    ApplicationError,
    ConflictError,
    FileChangedError,
    ThreadNotFoundError,
    TurnNotFoundError,
)
from core.application.event_service import EventBroker
from core.application.turn_service import TurnAdmissionContext, TurnService
from core.application.workspace_service import WorkspaceContext, WorkspaceService
from core.domain.common import new_id
from core.domain.item import Item, ItemKind, ItemStatus
from core.domain.message_provenance import TurnInputSource
from core.domain.turn import Turn, TurnExecutor, TurnStatus
from core.events.protocol import ToolActivityKind
from core.harness.snapshot import (
    BlockedError,
    FileChange,
    FileHistory,
    FileHistoryError,
    FilesChangedError,
    HalfDoneError,
)
from core.persistence.database import Database
from core.persistence.event_repository import EventRepository
from core.persistence.execution_repository import ItemRepository, TurnRepository
from core.sessions import Session, SessionStore
from core.sessions.transcript import opens_turn

logger = logging.getLogger(__name__)

# A longer list of files is not offered: it has to fit into one message.
MAX_OFFER_CHARS = 512 * 1024

# Steps that change no file, and need no guess about what they did.
_LOOKING = {
    kind.value
    for kind in (
        ToolActivityKind.READ,
        ToolActivityKind.SEARCH,
        ToolActivityKind.LIST,
        ToolActivityKind.PLAN,
    )
}
_STEP_KINDS = {
    ItemKind.TOOL_CALL,
    ItemKind.COMMAND_EXECUTION,
    ItemKind.FILE_CHANGE,
    ItemKind.TEST_RESULT,
}


@dataclass(frozen=True, slots=True)
class RewoundFile:
    path: str
    # What going back does: "revert", "recreate" or "delete" the file.
    effect: str
    # Why it may not be the agent's change: "command" (a command changed it, or
    # someone did meanwhile), "changed_since" or "not_ours". Only a file with
    # no note or "command" goes back unless the user says so.
    note: str | None
    # Names the file in exactly this state.
    revision: str


@dataclass(frozen=True, slots=True)
class RewindOffer:
    turns: tuple[Turn, ...]
    files: tuple[RewoundFile, ...]
    # Ignored by git, too large or outside the folder: there is no earlier
    # version of these.
    unrecorded_files: tuple[str, ...]
    # Some of these Turns may have changed files that are not listed.
    incomplete: bool
    changes: tuple[FileChange, ...]


@dataclass(frozen=True, slots=True)
class RewindResult:
    rewind_id: str
    turn_ids: tuple[str, ...]
    files: tuple[str, ...]
    # Left alone by an undo: changed after going back.
    kept: tuple[str, ...] = ()


class RewindService:
    def __init__(
        self,
        database: Database,
        broker: EventBroker,
        session_store: SessionStore,
        workspaces: WorkspaceService,
        turns: TurnService,
        *,
        goal_at_work: Callable[[str], bool],
    ) -> None:
        self.database = database
        self.broker = broker
        self.session_store = session_store
        self.workspaces = workspaces
        self.turns = turns
        self._goal_at_work = goal_at_work
        self._lock = threading.Lock()
        self._rewinding: set[str] = set()
        turns.add_admission_guard(self._refuse_turn_while_rewinding)

    def offer(self, thread_id: str, turn_id: str) -> RewindOffer:
        """What going back to before this Turn's message would do."""

        context = self.workspaces.resolve(thread_id, require_trusted=True)
        with self.database.read() as connection:
            _refuse_at_work(connection, thread_id)
        return self._offer(context, self._turns_from(thread_id, turn_id))

    def rewind(
        self,
        thread_id: str,
        turn_id: str,
        *,
        last_turn_id: str,
        files: Mapping[str, str],
    ) -> RewindResult:
        """Go back, together with the chosen ones of the offered files.

        ``files`` names each with the revision it was offered in, and
        ``last_turn_id`` the newest Turn then: nothing goes back unseen.
        """

        context = self.workspaces.resolve(thread_id, require_trusted=True)
        with self._alone(thread_id):
            turns = self._turns_from(thread_id, turn_id)
            if turns[-1].id != last_turn_id:
                raise ConflictError(
                    "Something new was said since this was opened. Look at it again."
                )
            session = self.session_store.get_session(thread_id)
            if session is None:
                raise ThreadNotFoundError(f"thread not found: {thread_id}")
            keep = self._messages_before(session, turns[0])
            rewind_id = new_id("rewind")
            if files:
                chosen = [
                    change
                    for change in self._offer(context, turns).changes
                    if files.get(change.path) == _revision(change)
                ]
                if len(chosen) != len(files):
                    raise _files_changed()
                self._restore(context, rewind_id, chosen)
            result = RewindResult(
                rewind_id, tuple(turn.id for turn in turns), tuple(sorted(files))
            )
            try:
                self._settle(
                    context,
                    "thread.rewound",
                    result,
                    lambda stored: stored.set_rewound(
                        thread_id, turns[0].ordinal, rewind_id
                    ),
                    do=lambda: self.session_store.rewind_session(
                        thread_id, rewind_id, keep=keep
                    ),
                    undo=lambda: self.session_store.undo_rewind(thread_id, rewind_id),
                )
            except Exception:
                if files:
                    self._undo_files(context, rewind_id)
                raise
        return result

    def undo(self, thread_id: str, rewind_id: str) -> RewindResult:
        """Bring back what :meth:`rewind` took away, until something new is
        said. A file changed after going back stays as it is now."""

        context = self.workspaces.resolve(thread_id, require_trusted=True)
        with self._alone(thread_id):
            session = self.session_store.get_session(thread_id)
            if session is None:
                raise ThreadNotFoundError(f"thread not found: {thread_id}")
            if session.rewound != rewind_id:
                raise ConflictError(
                    "The conversation has gone on since, so this can no longer be "
                    "undone."
                )
            files, kept = self._undo_files(context, rewind_id)
            result = RewindResult(rewind_id, (), files, kept)
            self._settle(
                context,
                "thread.rewind_undone",
                result,
                lambda stored: stored.undo_rewound(thread_id, rewind_id),
                do=lambda: self.session_store.undo_rewind(thread_id, rewind_id),
                undo=lambda: self.session_store.rewind_session(
                    thread_id, rewind_id, keep=len(session.messages)
                ),
            )
        return result

    # -- the conversation --------------------------------------------------

    @contextmanager
    def _alone(self, thread_id: str) -> Iterator[None]:
        """Keep Turns of this Session away, here and in other processes."""

        with self._lock:
            if thread_id in self._rewinding:
                raise _going_back()
            self._rewinding.add(thread_id)
        lease = None
        try:
            # In a write transaction, so a Turn being submitted is seen.
            with self.database.transaction() as connection:
                _refuse_at_work(connection, thread_id)
            if self._goal_at_work(thread_id):
                raise ConflictError(
                    "This Session's Goal is still being worked on. Pause it first."
                )
            lease = self.session_store.acquire_run_lease(
                thread_id, holder=self.turns.holder_label
            )
            if lease is None:
                # `/compact`, or a Turn another process runs.
                raise ConflictError(
                    "DeepCode is still busy with this Session. Try again in a moment."
                )
            yield
            # Its next Turn reads the conversation from the file again.
            self.turns.session_runtimes.mark_stale(thread_id)
        finally:
            if lease is not None:
                lease.close()
            with self._lock:
                self._rewinding.discard(thread_id)

    def _refuse_turn_while_rewinding(self, context: TurnAdmissionContext) -> None:
        with self._lock:
            if context.thread.id in self._rewinding:
                raise _going_back()

    def _turns_from(self, thread_id: str, turn_id: str) -> tuple[Turn, ...]:
        """The Turn and every later one, oldest first."""

        with self.database.read() as connection:
            turns = TurnRepository(connection).list_for_thread(thread_id)
        first = next((i for i, turn in enumerate(turns) if turn.id == turn_id), None)
        if first is None:
            raise TurnNotFoundError(f"turn not found: {turn_id}")
        if any(turn.executor is TurnExecutor.WORKFLOW for turn in turns[first:]):
            raise ConflictError("A Paper2Code run cannot be taken back.")
        return tuple(turns[first:])

    def _messages_before(self, session: Session, turn: Turn) -> int:
        """How many of the Session's messages came before the Turn's own."""

        with self.database.read() as connection:
            turns = TurnRepository(connection).list_for_thread(session.session_id)
        places = {
            (message.metadata or {}).get("turnId"): index
            for index, message in reversed(list(enumerate(session.messages)))
        }
        # Of a Turn read back from the file the records name another one, or
        # none: both sides hold these prompts in the same order.
        ran_here = {t.id for t in turns}
        prompts = [
            index
            for index, message in enumerate(session.messages)
            if opens_turn(message)
            and (message.metadata or {}).get("turnId") not in ran_here
        ]
        for t in turns:
            if t.id in places:
                continue
            found = bool(prompts) and session.messages[prompts[0]].content == t.prompt
            if not found and t.status is not TurnStatus.COMPLETED:
                continue  # it ended before its message was written
            if not found and t.id == turn.id:
                raise ConflictError(
                    "This message's place in the conversation was not found."
                )
            if prompts:
                places[t.id] = prompts.pop(0)
        later = (places.get(t.id) for t in turns if t.ordinal >= turn.ordinal)
        place = next((p for p in later if p is not None), len(session.messages))
        # What the Turn's model was told when it took over goes with the Turn.
        before = session.messages[place - 1].metadata or {} if place else {}
        if before.get("source") == TurnInputSource.MODEL_CHANGE.value:
            place -= 1
        return place

    def _settle(
        self,
        context: WorkspaceContext,
        event_type: str,
        result: RewindResult,
        mark: Callable[[TurnRepository], None],
        *,
        do: Callable[[], bool],
        undo: Callable[[], bool],
    ) -> None:
        """Change the Session file and the Turns together, or neither.

        The file changes inside the transaction, so that nobody reads the one
        without the other. Its lock comes first, as when a Turn is submitted.
        """

        thread_id = context.thread.id
        done = False
        with self.session_store.session_guard(thread_id):
            try:
                with self.database.transaction() as connection:
                    mark(TurnRepository(connection))
                    event = EventRepository(connection).append(
                        thread_id=thread_id,
                        type=event_type,
                        payload=rewind_view(result),
                    )
                    done = do()
                    if not done:
                        raise ThreadNotFoundError(f"thread not found: {thread_id}")
            except Exception:
                if done:
                    undo()
                raise
        self.broker.publish(event)

    # -- the files ---------------------------------------------------------

    def _offer(self, context: WorkspaceContext, turns: Sequence[Turn]) -> RewindOffer:
        try:
            taken = FileHistory(context.root).changes(
                context.thread.id, [turn.id for turn in turns]
            )
        except (FileHistoryError, OSError, subprocess.SubprocessError):
            logger.warning("no file history for %s", context.root, exc_info=True)
            taken = None
        edited, ran = self._work_of(context.root, turns)
        if taken is None:
            return RewindOffer(
                tuple(turns), (), (), bool(ran or any(edited.values())), ()
            )
        files = []
        for change in taken.changes:
            if change.changed_since:
                note = "changed_since"
            elif any(change.path in edited[step] for step in change.steps):
                note = None
            else:
                # Where every edit is known, another change is someone else's.
                note = "command" if ran & set(change.steps) else "not_ours"
            effect = (
                "delete"
                if change.before is None
                else "recreate"
                if change.now is None
                else "revert"
            )
            files.append(RewoundFile(change.path, effect, note, _revision(change)))
        missed = {
            path
            for turn in turns
            for path in edited[turn.id]
            if path not in taken.known and (context.root / path).is_file()
        }
        offer = RewindOffer(
            turns=tuple(turns),
            files=tuple(files),
            unrecorded_files=tuple(sorted(missed | taken.unrecorded)),
            incomplete=any(
                turn.id not in taken.recorded and (turn.id in ran or edited[turn.id])
                for turn in turns
            ),
            changes=taken.changes,
        )
        if len(json.dumps(rewind_offer_view(offer))) > MAX_OFFER_CHARS:
            return replace(
                offer, files=(), unrecorded_files=(), incomplete=True, changes=()
            )
        return offer

    def _work_of(
        self, root: Path, turns: Sequence[Turn]
    ) -> tuple[dict[str, set[str]], set[str]]:
        """The files each Turn edited by name, and the Turns whose steps can
        have changed others: commands, and tools that say nothing of files."""

        edited: dict[str, set[str]] = {turn.id: set() for turn in turns}
        ran: set[str] = set()
        with self.database.read() as connection:
            items = ItemRepository(connection)
            steps = [
                item
                for turn in turns
                for item in items.list_for_turn(turn.id)
                if item.kind in _STEP_KINDS
            ]
        for item in steps:
            activity = item.payload.get("activity") or {}
            if activity.get("kind") in _LOOKING:
                continue
            path = _edited_path(root, item, str(activity.get("subject") or ""))
            if path is None:
                ran.add(item.turn_id)
            elif item.status is ItemStatus.COMPLETED:
                edited[item.turn_id].add(path)
        return edited, ran

    def _restore(
        self, context: WorkspaceContext, step: str, changes: Sequence[FileChange]
    ) -> None:
        with self.database.read() as connection:
            if TurnRepository(connection).another_works_beside(context.thread):
                raise ConflictError(
                    "Another Session is working in this folder. Wait until it is "
                    "done, or leave the files as they are."
                )
        try:
            FileHistory(context.root).restore(context.thread.id, step, changes)
        except FilesChangedError as exc:
            raise _files_changed() from exc
        except BlockedError as exc:
            raise ApplicationError(
                f"something is in the way of {exc.path}",
                user_message=(
                    f"{exc.path} cannot be changed back: something else is in its "
                    "place, or its folder cannot be written. Nothing was changed."
                ),
            ) from exc
        except HalfDoneError as exc:
            logger.warning("could not put files back", exc_info=True)
            raise ApplicationError(
                f"files were left changed: {exc}",
                user_message=(
                    "Going back failed half way, and these files are not as they "
                    f"were: {', '.join(exc.paths)}"
                ),
            ) from exc
        except (FileHistoryError, OSError, subprocess.SubprocessError) as exc:
            logger.warning("could not take files back", exc_info=True)
            raise ApplicationError(
                f"files could not be taken back: {exc}",
                user_message="The files could not be taken back, so nothing was changed.",
            ) from exc

    def _undo_files(
        self, context: WorkspaceContext, rewind_id: str
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        try:
            taken = FileHistory(context.root).changes(context.thread.id, [rewind_id])
        except (FileHistoryError, OSError, subprocess.SubprocessError) as exc:
            raise ApplicationError(
                f"files could not be brought back: {exc}",
                user_message="The files could not be brought back, so nothing was changed.",
            ) from exc
        ours = [change for change in taken.changes if not change.changed_since]
        if ours:
            self._restore(context, new_id("rewind"), ours)
        kept = {c.path for c in taken.changes if c.changed_since}
        kept |= taken.unrecorded & taken.touched
        back = taken.touched - kept
        return tuple(sorted(back)), tuple(sorted(kept))


def _revision(change: FileChange) -> str:
    return hashlib.sha256(repr(change).encode()).hexdigest()[:16]


def _edited_path(root: Path, item: Item, subject: str) -> str | None:
    """The file an edit step names, relative to the folder it is in."""

    if item.kind is not ItemKind.FILE_CHANGE or not subject:
        return None
    if subject.endswith("…") or item.payload.get("name") == "apply_patch":
        return None
    file = Path(root, subject)
    try:
        file = file.resolve()
    except (OSError, RuntimeError):
        return None
    if file.is_relative_to(root):
        file = file.relative_to(root)
    return unicodedata.normalize("NFC", file.as_posix())


def _refuse_at_work(connection: sqlite3.Connection, thread_id: str) -> None:
    if TurnRepository(connection).active_for_thread(thread_id) is not None:
        raise ConflictError("DeepCode is still working in this Session. Stop it first.")


def _files_changed() -> FileChangedError:
    return FileChangedError("Files changed since this was opened. Look at them again.")


def _going_back() -> ConflictError:
    return ConflictError("This Session is being taken back to an earlier message.")


def rewind_view(result: RewindResult) -> dict[str, object]:
    return {
        "rewindId": result.rewind_id,
        "turnIds": list(result.turn_ids),
        "files": list(result.files),
        "keptFiles": list(result.kept),
    }


def rewind_offer_view(offer: RewindOffer) -> dict[str, object]:
    return {
        "turnCount": len(offer.turns),
        "files": [
            {
                "path": file.path,
                "effect": file.effect,
                "note": file.note,
                "revision": file.revision,
            }
            for file in offer.files
        ],
        "unrecordedFiles": list(offer.unrecorded_files),
        "incomplete": offer.incomplete,
        "lastTurnId": offer.turns[-1].id,
    }


__all__ = [
    "RewindOffer",
    "RewindResult",
    "RewindService",
    "rewind_offer_view",
    "rewind_view",
]
