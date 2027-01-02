"""Going back to before a message: the conversation, the files, and undoing it."""

from __future__ import annotations

import asyncio
import copy
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from core.agent_runtime.tools.base import Tool, tool_parameters
from core.agent_runtime.tools.registry import ToolRegistry
from core.application import DeepCodeApplication, rewind_service
from core.application.errors import (
    ConflictError,
    FileChangedError,
    TurnNotFoundError,
)
from core.domain import TrustState
from core.domain.turn import TurnStatus
from core.events import AgentSession
from core.harness import snapshot
from core.harness.tools.files import WriteTool
from core.persistence.execution_repository import TurnRepository
from core.providers.base import LLMResponse, ToolCallRequest
from core.sessions import SessionStore

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


@tool_parameters({"type": "object", "properties": {"command": {"type": "string"}}})
class _Command(Tool):
    """Stands in for a command that writes ``made.txt``."""

    name = "bash"
    description = "Run."

    def __init__(self, workspace: str) -> None:
        self.workspace = Path(workspace)

    async def execute(self, **_kwargs: Any) -> Any:
        (self.workspace / "made.txt").write_text("made\n")
        return "done"


class _Agent:
    """Does what each prompt says: ``write FILE TEXT``, ``run`` or ``say``."""

    def __init__(self) -> None:
        self.requests: list[list[dict[str, Any]]] = []
        self.go_on = threading.Event()
        self.go_on.set()

    def get_default_model(self) -> str:
        return "scripted"

    async def chat_with_retry(self, **kwargs: Any) -> LLMResponse:
        messages = [dict(message) for message in kwargs["messages"]]
        self.requests.append(messages)
        while not self.go_on.is_set():
            await asyncio.sleep(0.01)
        if messages[-1]["role"] == "tool":
            return LLMResponse(content="ok")
        verb, *rest = str(messages[-1]["content"]).split(" ", 2)
        if verb == "write":
            call = ("write", {"file_path": rest[0], "content": rest[1]})
        elif verb == "run":
            call = ("bash", {"command": "make"})
        else:
            return LLMResponse(content="ok")
        return LLMResponse(
            content="",
            tool_calls=[ToolCallRequest(id="call", name=call[0], arguments=call[1])],
            finish_reason="tool_calls",
        )

    def create(self, *, workspace, model, approval_callback, **_kwargs):
        tools = ToolRegistry()

        async def no_diagnostics(_path):
            return []

        tools.register(
            WriteTool(workspace, no_diagnostics, allow_outside_workspace=True)
        )
        tools.register(_Command(workspace))
        return AgentSession(
            self,
            tools,
            model="scripted",
            workspace=workspace,
            approval_callback=approval_callback,
        )


class _Desk:
    def __init__(self, tmp_path: Path) -> None:
        self.folder = tmp_path / "folder"
        self.folder.mkdir(exist_ok=True)
        self.agent = _Agent()
        self.home = tmp_path
        self.open("state.sqlite3")
        project = self.application.projects.add(
            str(self.folder), trust_state=TrustState.TRUSTED
        )
        self.project = project.id
        self.thread = self.application.threads.start(project.id, title="Desk").id

    def open(self, database: str) -> None:
        self.application = DeepCodeApplication.open(
            self.home / database,
            session_factory=self.agent,
            session_store=SessionStore(self.home / "sessions"),
        )

    def say(self, prompt: str, thread: str | None = None) -> str:
        started = self.application.turns.start(thread or self.thread, prompt=prompt)
        self.wait(started.turn.id)
        return started.turn.id

    def wait(self, turn: str) -> None:
        deadline = time.monotonic() + 10
        while (
            status := self.application.turns.read(turn).turn.status
        ) is not TurnStatus.COMPLETED:
            assert time.monotonic() < deadline, status
            time.sleep(0.01)

    def back(self, turn: str, files: set[str] | None = None):
        offer = self.application.rewinds.offer(self.thread, turn)
        if files is None:
            files = {f.path for f in offer.files if f.note in {None, "command"}}
        return self.back_as(offer, files)

    def back_as(self, offer, files: set[str] = frozenset()):
        turns = offer.turns
        return self.application.rewinds.rewind(
            turns[0].thread_id,
            turns[0].id,
            last_turn_id=turns[-1].id,
            files={f.path: f.revision for f in offer.files if f.path in files},
        )

    def prompts(self, thread: str | None = None) -> list[str]:
        self.application.threads.read(thread or self.thread)
        turns = self.application.turns.list_for_thread(thread or self.thread)
        return [turn.prompt for turn in turns]

    def said_to_model(self) -> list[str]:
        return [
            str(message["content"])
            for message in self.agent.requests[-1]
            if message["role"] == "user"
            and not str(message["content"]).startswith("<environment")
        ]


@pytest.fixture
def desk(tmp_path):
    desk = _Desk(tmp_path)
    yield desk
    desk.application.close()


def test_the_conversation_and_the_files_go_back_and_forth_together(desk):
    (desk.folder / "a.py").write_text("0\n")
    desk.say("say hello")
    second = desk.say("write a.py 1")
    desk.say("write b.py 1")

    offer = desk.application.rewinds.offer(desk.thread, second)
    assert [(f.path, f.effect, f.note) for f in offer.files] == [
        ("a.py", "revert", None),
        ("b.py", "delete", None),
    ]
    assert not offer.incomplete and not offer.unrecorded_files

    gone = desk.back(second)
    assert (desk.folder / "a.py").read_text() == "0\n"
    assert not (desk.folder / "b.py").exists()
    assert desk.prompts() == ["say hello"]
    assert desk.application.turns.conversation_count(desk.thread) == 2

    back = desk.application.rewinds.undo(desk.thread, gone.rewind_id)
    assert back.files == ("a.py", "b.py") and not back.kept
    assert (desk.folder / "a.py").read_text() == "1"
    assert (desk.folder / "b.py").read_text() == "1"
    assert desk.prompts() == ["say hello", "write a.py 1", "write b.py 1"]

    # The message is said again in other words: the model knows nothing of
    # what was taken back, and there is no way back any more.
    gone = desk.back(second)
    desk.say("say something else")
    assert desk.said_to_model() == ["say hello", "say something else"]
    with pytest.raises(ConflictError):
        desk.application.rewinds.undo(desk.thread, gone.rewind_id)
    assert desk.prompts() == ["say hello", "say something else"]
    kinds = [event.type for event in desk.application.events.replay(desk.thread)]
    assert "thread.projection_conflict" not in kinds
    assert kinds.count("thread.rewound") == 2
    assert kinds.count("thread.rewind_undone") == 1


def test_it_is_told_apart_who_changed_a_file(desk, tmp_path):
    (desk.folder / ".gitignore").write_text(".env\n")
    (desk.folder / ".env").write_text("0")
    first = desk.say("run")
    desk.say("write mine.py 1")
    desk.say("write .env 1")
    desk.say(f"write {tmp_path / 'outside.txt'} 1")
    (desk.folder / "mine.py").write_text("edited by hand")

    offer = desk.application.rewinds.offer(desk.thread, first)
    assert {f.path: f.note for f in offer.files} == {
        "made.txt": "command",
        "mine.py": "changed_since",
    }
    assert offer.unrecorded_files == (".env", str(tmp_path / "outside.txt"))
    desk.back(first)
    assert not (desk.folder / "made.txt").exists()
    assert (desk.folder / "mine.py").read_text() == "edited by hand"
    assert (desk.folder / ".env").read_text() == "1"


def test_a_file_the_user_saved_during_an_edit_is_not_taken_back(desk):
    desk.agent.go_on.clear()
    started = desk.application.turns.start(desk.thread, prompt="write a.py 1")
    while not desk.agent.requests:
        time.sleep(0.01)
    (desk.folder / "own.py").write_text("saved in the editor")
    desk.agent.go_on.set()
    desk.wait(started.turn.id)
    offer = desk.application.rewinds.offer(desk.thread, started.turn.id)
    assert {f.path: f.note for f in offer.files} == {"a.py": None, "own.py": "not_ours"}


def test_files_that_changed_since_they_were_shown_stop_it(desk):
    first = desk.say("write a.py 1")
    offer = desk.application.rewinds.offer(desk.thread, first)
    (desk.folder / "a.py").write_text("saved just now")
    with pytest.raises(FileChangedError):
        desk.back_as(offer, {"a.py"})
    assert (desk.folder / "a.py").read_text() == "saved just now"
    assert desk.prompts() == ["write a.py 1"]
    # Another file, that keeps changing, stands in nobody's way.
    (desk.folder / "server.log").write_text("1")
    second = desk.say("write b.py 1")
    offer = desk.application.rewinds.offer(desk.thread, second)
    (desk.folder / "server.log").write_text("2")
    desk.back_as(offer, {"b.py"})
    assert not (desk.folder / "b.py").exists()
    # Only the conversation: no file is looked at.
    offer = desk.application.rewinds.offer(desk.thread, first)
    gone = desk.back_as(offer)
    assert desk.prompts() == [] and gone.files == ()
    assert (desk.folder / "a.py").read_text() == "saved just now"


def test_a_session_at_work_is_not_taken_back(desk):
    first = desk.say("say hello")
    other = desk.application.threads.start(desk.project, title="Other").id
    wrote = desk.say("write a.py 1")
    desk.agent.go_on.clear()
    beside = desk.application.turns.start(other, prompt="say slowly").turn.id
    while desk.application.turns.read(beside).turn.status is not TurnStatus.RUNNING:
        time.sleep(0.01)
    # Another Session works in this folder: its files stay as they are.
    with pytest.raises(ConflictError):
        desk.back(wrote)
    desk.back(wrote, files=set())
    assert desk.prompts() == ["say hello"]
    offer = desk.application.rewinds.offer(desk.thread, first)
    waiting = desk.application.turns.start(desk.thread, prompt="say next").turn.id
    with pytest.raises(ConflictError, match="still working"):
        desk.back_as(offer)
    with pytest.raises(ConflictError, match="still working"):
        desk.application.rewinds.offer(desk.thread, first)
    desk.agent.go_on.set()
    desk.wait(beside)
    desk.wait(waiting)
    with pytest.raises(TurnNotFoundError):
        desk.back(wrote, files=set())


def test_it_holds_after_a_restart_with_a_new_database(desk):
    desk.say("say one")
    second = desk.say("say two")
    desk.back(second)
    desk.say("say three")
    desk.application.close()

    desk.open("rebuilt.sqlite3")
    [project] = desk.application.projects.list()
    desk.application.projects.update(project.id, trust_state=TrustState.TRUSTED)
    assert desk.prompts() == ["say one", "say three"]
    # Turns read back from the file, and a fork's, name no Turn of their own.
    fork = desk.application.threads.fork(desk.thread).id
    for thread in (desk.thread, fork):
        turns = desk.application.turns.list_for_thread(thread)
        gone = desk.back_as(desk.application.rewinds.offer(thread, turns[1].id))
        assert desk.prompts(thread) == ["say one"]
        desk.application.rewinds.undo(thread, gone.rewind_id)
        assert desk.prompts(thread) == ["say one", "say three"]


def test_a_model_that_was_taken_back_is_not_spoken_of(desk):
    def choose(model):
        desk.application.threads.set_model(desk.thread, model)

    choose("maker/first")
    desk.say("say one")
    choose("maker/second")
    second = desk.say("say two")
    one, note, two = desk.said_to_model()
    assert "maker/first answered" in note and "you do: maker/second" in note
    desk.back(second)
    choose("maker/first")
    desk.say("say three")
    assert desk.said_to_model() == ["say one", "say three"]


def test_a_failure_changes_nothing(desk, monkeypatch):
    first = desk.say("write a.py 1")
    monkeypatch.setattr(
        type(desk.application.session_store),
        "rewind_session",
        lambda *_args, **_kwargs: False,
    )
    with pytest.raises(Exception, match="not found"):
        desk.back(first)
    assert (desk.folder / "a.py").read_text() == "1"
    assert desk.prompts() == ["write a.py 1"]
    desk.say("say still there")


def test_nothing_goes_back_unseen(desk, monkeypatch):
    first = desk.say("write a.py 1")
    offer = desk.application.rewinds.offer(desk.thread, first)
    desk.say("say more")
    with pytest.raises(ConflictError):
        desk.back_as(offer)
    assert desk.prompts() == ["write a.py 1", "say more"]
    # A list too long for one message is left out, not refused.
    monkeypatch.setattr(rewind_service, "MAX_OFFER_CHARS", 100)
    offer = desk.application.rewinds.offer(desk.thread, first)
    assert offer.incomplete and not offer.files and not offer.unrecorded_files
    desk.back_as(offer)
    assert desk.prompts() == [] and (desk.folder / "a.py").exists()


def test_an_edit_through_a_link_is_known_as_the_agents(desk):
    (desk.folder / "AGENTS.md").write_text("0")
    (desk.folder / "CLAUDE.md").symlink_to("AGENTS.md")
    first = desk.say("write CLAUDE.md 1")
    offer = desk.application.rewinds.offer(desk.thread, first)
    assert [(f.path, f.note) for f in offer.files] == [("AGENTS.md", None)]


def test_undoing_is_whole_and_can_be_tried_again(desk, monkeypatch):
    first = desk.say("write a.py 1")
    desk.say("write b.py 1")
    gone = desk.back(first)
    (desk.folder / "b.py").write_text("1")  # made again by hand
    store = type(desk.application.session_store)
    undo = store.undo_rewind

    def refuse(*_args):
        raise sqlite3.OperationalError("disk is full")

    def undo_while_read(*args):
        done = undo(*args)
        reader = threading.Thread(target=desk.prompts)
        reader.start()
        reader.join(0.5)
        return done

    with monkeypatch.context() as patch:
        patch.setattr(TurnRepository, "undo_rewound", refuse)
        with pytest.raises(sqlite3.OperationalError):
            desk.application.rewinds.undo(desk.thread, gone.rewind_id)
    assert desk.prompts() == []
    monkeypatch.setattr(store, "undo_rewind", undo_while_read)
    back = desk.application.rewinds.undo(desk.thread, gone.rewind_id)
    assert back.files == ("a.py", "b.py") and not back.kept
    assert desk.prompts() == ["write a.py 1", "write b.py 1"]


def test_a_conversation_alone_comes_back_in_a_folder_too_large(desk, monkeypatch):
    first = desk.say("say one")
    gone = desk.back(first)
    monkeypatch.setattr(snapshot, "MAX_FILES", 1)
    for name in ("a", "b", "c"):
        (desk.folder / name).write_text("0")
    desk.application.rewinds.undo(desk.thread, gone.rewind_id)
    assert desk.prompts() == ["say one"]


def test_a_stopped_message_goes_back_where_the_records_name_no_turn(desk):
    desk.say("say one")
    desk.agent.go_on.clear()
    stopped = desk.application.turns.start(desk.thread, prompt="say secret").turn.id
    while not desk.agent.requests[1:]:
        time.sleep(0.01)
    desk.application.turns.interrupt(desk.thread, stopped)
    desk.agent.go_on.set()
    while not desk.application.turns.read(stopped).turn.status.is_terminal:
        time.sleep(0.01)
    # As in a file that was written again from the database.
    file = desk.application.session_store._session_jsonl(desk.thread)
    file.write_text(file.read_text().replace('"turnId"', '"wasTurn"'))
    desk.back(stopped)
    assert desk.prompts() == ["say one"]
    desk.say("say next")
    assert desk.said_to_model() == ["say one", "say next"]


def test_a_read_from_before_brings_nothing_back(desk):
    desk.say("say one")
    second = desk.say("say two")
    before = copy.deepcopy(desk.application.session_store.get_session(desk.thread))
    desk.back(second)
    desk.application.threads._ensure_projection(before)
    assert desk.prompts() == ["say one"]


def test_it_waits_for_the_session_file_before_it_holds_the_database(desk):
    first = desk.say("say one")
    offer = desk.application.rewinds.offer(desk.thread, first)
    going_back = threading.Thread(target=desk.back_as, args=(offer,))
    # A Turn is submitted in this order: the store first, then the database.
    with desk.application.session_store.session_guard("another"):
        going_back.start()
        going_back.join(0.5)
        started = time.monotonic()
        with desk.application.database.transaction():
            assert time.monotonic() - started < 2
    going_back.join(10)
    assert desk.prompts() == []


@pytest.mark.parametrize("said_since", [True, False])
def test_another_database_follows_a_session_that_went_back(desk, said_since):
    desk.say("say one")
    second = desk.say("say two")
    desk.application.close()
    shutil.copy(desk.home / "state.sqlite3", desk.home / "older.sqlite3")
    desk.open("state.sqlite3")
    desk.back(second)
    if said_since:
        desk.say("say three")
    desk.application.close()

    desk.open("older.sqlite3")
    assert desk.prompts() == ["say one", "say three"][: 1 + said_since]
    kinds = [event.type for event in desk.application.events.replay(desk.thread)]
    assert "thread.projection_conflict" not in kinds


def test_a_message_stopped_before_its_agent_began_is_kept(desk, monkeypatch):
    begun, go_on = threading.Event(), threading.Event()
    capture = snapshot.FileHistory._capture

    def slow(self, **options):
        begun.set()
        go_on.wait(10)
        return capture(self, **options)

    monkeypatch.setattr(snapshot.FileHistory, "_capture", slow)
    first = desk.application.turns.start(desk.thread, prompt="write a.py 1").turn.id
    assert begun.wait(10)
    started = time.monotonic()
    desk.application.turns.interrupt(desk.thread, first)
    assert time.monotonic() - started < 2
    go_on.set()
    desk.say("say go on")
    said = desk.said_to_model()
    assert said[0] == "write a.py 1" and said[-1] == "say go on"
    # The stopped Turn did nothing, and is not taken for one cut short.
    offer = desk.application.rewinds.offer(desk.thread, first)
    assert not offer.files and not offer.incomplete
