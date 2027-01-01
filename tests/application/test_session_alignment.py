from __future__ import annotations

import threading
from pathlib import Path

import pytest

from core.application import DeepCodeApplication
from core.application.errors import ConflictError, ProjectNotTrustedError
from core.domain.common import utc_now
from core.domain.execution_security import (
    ExecutionAccessPreset,
    ExecutionSecurityProfile,
)
from core.domain.item import Item, ItemKind, ItemStatus
from core.domain.message_provenance import GoalPrompt, goal_prompt
from core.domain.project import Project
from core.domain.runtime_coordination import ExecutionClass
from core.domain.thread import Thread, ThreadMode
from core.domain.turn import Turn, TurnStatus
from core.persistence.database import Database
from core.persistence.execution_repository import ItemRepository, TurnRepository
from core.persistence.legacy_import_repository import LegacyImportRepository
from core.persistence.project_repository import ProjectRepository
from core.persistence.thread_repository import ThreadRepository
from core.sessions import SessionStore


def _seed_cli_session(store: SessionStore, workspace: Path, title: str = "CLI work"):
    session = store.create_session(
        title=title,
        metadata={"kind": "tui", "workspace": str(workspace)},
    )
    store.append_message(session.session_id, "user", "remember this")
    store.append_message(session.session_id, "assistant", "remembered")
    return store.get_session(session.session_id)


def test_desktop_projects_existing_cli_session_without_copying_it(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    session = _seed_cli_session(store, workspace)
    source = store.root / session.session_id / "session.jsonl"
    before = source.read_bytes()

    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3",
        session_store=store,
    )
    try:
        threads = application.threads.list()
        assert [thread.id for thread in threads] == [session.session_id]
        assert threads[0].workspace_path == str(workspace)
        assert source.read_bytes() == before

        with application.database.read() as connection:
            turns = TurnRepository(connection).list_for_thread(session.session_id)
            items = ItemRepository(connection).conversation_for_thread(
                session.session_id
            )
        assert len(turns) == 1
        assert [item.payload["text"] for item in items] == [
            "remember this",
            "remembered",
        ]
    finally:
        application.close()


def test_reading_an_up_to_date_thread_takes_no_write_lock(tmp_path: Path) -> None:
    """Reads used to compare JSONL with SQLite inside a write transaction.

    Every read, list and resume then waited for any writer, and held up the
    next one, for as long as comparing a long Session took.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    session = _seed_cli_session(store, workspace)
    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3",
        session_store=store,
    )
    holding = threading.Event()
    release = threading.Event()

    def hold_write_lock() -> None:
        with application.database.transaction():
            holding.set()
            release.wait(30)

    writer = threading.Thread(target=hold_write_lock)
    try:
        application.threads.read(session.session_id)
        writer.start()
        assert holding.wait(5)
        read = application.threads.read(session.session_id)
        listed = application.threads.list()
        release.set()
        writer.join()
        assert read.id == session.session_id
        assert [thread.id for thread in listed] == [session.session_id]

        # A Session that changed is still brought up to date.
        store.append_message(session.session_id, "user", "and this")
        application.threads.read(session.session_id)
        with application.database.read() as connection:
            items = ItemRepository(connection).conversation_for_thread(
                session.session_id
            )
        assert [item.payload["text"] for item in items] == [
            "remember this",
            "remembered",
            "and this",
        ]
    finally:
        release.set()
        if writer.is_alive():
            writer.join()
        application.close()


def test_a_rebuilt_tool_result_shows_people_what_a_live_one_shows(
    tmp_path: Path,
) -> None:
    from core.agent_runtime.tools.model_notes import ERROR_HINT, with_hook_context

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    session = store.create_session(
        title="tool work",
        metadata={"kind": "tui", "workspace": str(workspace)},
    )
    sid = session.session_id
    output = "Error: " + "lint failed\n" * 100 + "2 issues"
    store.append_message(sid, "user", "lint it")
    store.append_message(sid, "assistant", "", metadata={"toolCalls": [{"id": "c1"}]})
    store.append_message(
        sid,
        "tool",
        with_hook_context(output + ERROR_HINT, ["ruff ran"]),
        metadata={"toolCallId": "c1", "name": "bash"},
    )
    store.append_message(sid, "assistant", "two issues remain")

    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3",
        session_store=store,
    )
    try:
        application.threads.list()
        with application.database.read() as connection:
            items = [
                item
                for turn in TurnRepository(connection).list_for_thread(sid)
                for item in ItemRepository(connection).list_for_turn(turn.id)
            ]
    finally:
        application.close()

    preview = next(
        item.payload["resultPreview"]
        for item in items
        if item.kind is ItemKind.COMMAND_EXECUTION
    )
    assert preview.endswith("2 issues")
    assert "Analyze the error" not in preview and "[hook]" not in preview
    assert len(preview) <= 405


def test_rebuild_from_jsonl_shows_tool_activity_and_stays_idempotent(
    tmp_path: Path,
) -> None:
    """Phase 1 persisted the agent's actions; the rebuild has to render them.

    The canonical file now carries tool calls and results. A session rebuilt
    from it used to show only what the agent SAID. It must also show what it
    DID — and projecting twice must not duplicate anything, because this path
    reconciles against items the live stream may also have written.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    session = store.create_session(
        title="tool work",
        metadata={"kind": "tui", "workspace": str(workspace)},
    )
    sid = session.session_id
    store.append_message(sid, "user", "list the files")
    call = {"id": "c1", "function": {"name": "bash", "arguments": '{"command": "ls"}'}}
    store.append_message(sid, "assistant", "", metadata={"toolCalls": [call]})
    store.append_message(
        sid, "tool", "total 0", metadata={"toolCallId": "c1", "name": "bash"}
    )
    store.append_message(sid, "assistant", "the directory is empty")

    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3",
        session_store=store,
    )
    try:
        application.threads.list()
        with application.database.read() as connection:
            first = [
                item
                for turn in TurnRepository(connection).list_for_thread(sid)
                for item in ItemRepository(connection).list_for_turn(turn.id)
            ]
        # A second pass over an unchanged file must be a no-op.
        application.threads.list()
        with application.database.read() as connection:
            second = [
                item
                for turn in TurnRepository(connection).list_for_thread(sid)
                for item in ItemRepository(connection).list_for_turn(turn.id)
            ]
    finally:
        application.close()

    kinds = [item.kind.value for item in first]
    assert "command_execution" in kinds, kinds
    assert kinds == [item.kind.value for item in second], "projected twice"
    assert len(first) == len(second), f"{len(first)} → {len(second)}: duplicated"
    command = next(item for item in first if item.kind is ItemKind.COMMAND_EXECUTION)
    assert command.payload["name"] == "bash"
    assert command.payload["callId"] == "c1"
    # Named by the command it ran, as a live step is, not by what that printed.
    assert command.summary == "ls"
    assert command.payload["activity"]["kind"] == "run"


def test_compaction_checkpoint_does_not_open_a_desktop_turn(
    tmp_path: Path,
) -> None:
    """A checkpoint rides a user-role record but is not a prompt.

    Grouping on role alone opened an extra Turn whose title was the summary
    preamble, so a session compacted in the CLI grew a phantom turn the
    moment Desktop projected it.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    session = _seed_cli_session(store, workspace)
    store.append_message(
        session.session_id,
        "user",
        "An earlier agent worked on this task and produced the summary below:"
        "\nEARLIER WORK",
        metadata={"compaction": {"reset": True, "retain": 2}},
    )
    store.append_message(session.session_id, "user", "carry on")
    store.append_message(session.session_id, "assistant", "carrying on")

    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3",
        session_store=store,
    )
    try:
        application.threads.list()
        with application.database.read() as connection:
            turns = TurnRepository(connection).list_for_thread(session.session_id)
        prompts = [turn.prompt for turn in turns]
    finally:
        application.close()

    assert prompts == ["remember this", "carry on"], prompts
    assert not any("EARLIER WORK" in prompt for prompt in prompts)


def test_projection_database_can_be_deleted_and_rebuilt_from_jsonl(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    session = _seed_cli_session(store, workspace)
    database = tmp_path / "state.sqlite3"

    first = DeepCodeApplication.open(database, session_store=store)
    assert first.threads.read(session.session_id).id == session.session_id
    first.close()
    for suffix in ("", "-wal", "-shm"):
        path = Path(f"{database}{suffix}")
        if path.exists():
            path.unlink()

    rebuilt = DeepCodeApplication.open(database, session_store=store)
    try:
        thread = rebuilt.threads.read(session.session_id)
        assert thread.id == session.session_id
        with rebuilt.database.read() as connection:
            items = ItemRepository(connection).conversation_for_thread(thread.id)
        assert [item.payload["text"] for item in items] == [
            "remember this",
            "remembered",
        ]
    finally:
        rebuilt.close()


def test_projection_rebuild_restores_the_canonical_turn_security_snapshot(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    session = store.create_session(
        title="secured",
        metadata={"kind": "tui", "workspace": str(workspace)},
    )
    profile = ExecutionSecurityProfile.for_preset(ExecutionAccessPreset.FULL_ACCESS)
    metadata = {
        "executionSecurityProfile": profile.to_dict(),
        "goalId": "goal_projection",
        "executionClass": "scheduled_automation",
    }
    store.append_message(session.session_id, "user", "change it", metadata=metadata)
    store.append_message(session.session_id, "assistant", "done", metadata=metadata)

    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3",
        session_store=store,
    )
    try:
        with application.database.read() as connection:
            turns = TurnRepository(connection).list_for_thread(session.session_id)
        assert len(turns) == 1
        assert turns[0].execution_security_profile == profile
        assert turns[0].execution_permission_mode is profile.permission_mode
        assert turns[0].goal_id == "goal_projection"
        assert turns[0].execution_class is ExecutionClass.SCHEDULED_AUTOMATION
    finally:
        application.close()


def test_projection_rebuild_keeps_a_retried_goal_prompt_recognizable(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    session = store.create_session(
        title="goal",
        metadata={"kind": "tui", "workspace": str(workspace)},
    )
    retry_of = {"turnId": "turn_0", "source": "goal_continuation", "client": "internal"}
    store.append_message(
        session.session_id,
        "user",
        "Continue working toward the active Thread Goal.",
        metadata={"source": "retry", "client": "internal", "retryOf": retry_of},
    )
    store.append_message(session.session_id, "assistant", "done")

    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3",
        session_store=store,
    )
    try:
        with application.database.read() as connection:
            items = ItemRepository(connection).conversation_for_thread(
                session.session_id
            )
        prompt = next(item for item in items if item.kind is ItemKind.USER_MESSAGE)
        assert prompt.payload["retryOf"] == retry_of
        assert goal_prompt(prompt.payload) is GoalPrompt.REQUESTED
    finally:
        application.close()


def test_projection_rebuild_rejects_a_corrupt_canonical_security_snapshot(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    session = store.create_session(
        title="corrupt",
        metadata={"kind": "tui", "workspace": str(workspace)},
    )
    store.append_message(
        session.session_id,
        "user",
        "change it",
        metadata={"executionSecurityProfile": {"permissionMode": "full_auto"}},
    )

    with pytest.raises(ConflictError, match="invalid execution security profile"):
        DeepCodeApplication.open(
            tmp_path / "state.sqlite3",
            session_store=store,
        )


def test_session_access_preset_is_canonical_and_forks_fail_closed(
    tmp_path: Path,
    monkeypatch,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    database = tmp_path / "state.sqlite3"
    application = DeepCodeApplication.open(database, session_store=store)
    try:
        project = application.projects.add(str(workspace))
        source = application.threads.start(
            project.id,
            title="Explicit full access",
            access_preset_override=ExecutionAccessPreset.FULL_ACCESS,
        )
        assert source.access_preset_override is ExecutionAccessPreset.FULL_ACCESS
        assert (
            store.get_session(source.id).metadata["access_preset_override"]
            == "full_access"
        )

        fork = application.threads.fork(source.id)
        assert fork.access_preset_override is None
        assert store.get_session(fork.id).metadata["access_preset_override"] is None

        changed = application.threads.set_access_preset(
            source.id,
            ExecutionAccessPreset.ASK,
        )
        assert changed.access_preset_override is ExecutionAccessPreset.ASK
        assert application.events.replay(source.id)[-1].type == (
            "thread.permission_changed"
        )
        # A limit is not a grant: it stays, unless the default is stricter.
        kept = application.threads.fork(source.id)
        assert kept.access_preset_override is ExecutionAccessPreset.ASK
        monkeypatch.setenv("DEEPCODE_PERMISSION_MODE", "plan")
        assert application.threads.fork(source.id).access_preset_override is None
    finally:
        application.close()

    reopened = DeepCodeApplication.open(database, session_store=store)
    try:
        assert (
            reopened.threads.read(source.id).access_preset_override
            is ExecutionAccessPreset.ASK
        )
        inherited_default = reopened.threads.set_access_preset(source.id, None)
        assert inherited_default.access_preset_override is None
        # Explicitly clearing the canonical setting must win over stale
        # compatibility metadata and cannot resurrect Full Access.
        store.update_metadata(source.id, {"accessPresetOverride": "full_access"})
        assert reopened.threads.read(source.id).access_preset_override is None
        store.update_metadata(source.id, {"access_preset_override": "corrupt"})
        assert (
            reopened.threads.read(source.id).access_preset_override
            is ExecutionAccessPreset.ASK
        )
    finally:
        reopened.close()


def test_session_listing_supports_exact_cwd_and_all_directories(tmp_path: Path) -> None:
    first_workspace = tmp_path / "one"
    second_workspace = tmp_path / "two"
    first_workspace.mkdir()
    second_workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    first = _seed_cli_session(store, first_workspace, "one")
    second = _seed_cli_session(store, second_workspace, "two")
    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3",
        session_store=store,
    )
    try:
        assert {thread.id for thread in application.threads.list()} == {
            first.session_id,
            second.session_id,
        }
        assert [
            thread.id for thread in application.threads.list(cwd=str(first_workspace))
        ] == [first.session_id]
    finally:
        application.close()


def test_explicit_cross_directory_resume_is_process_local_and_stable(
    tmp_path: Path,
) -> None:
    original_workspace = tmp_path / "original"
    resumed_workspace = tmp_path / "resumed"
    original_workspace.mkdir()
    resumed_workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    session = _seed_cli_session(store, original_workspace)
    source = store.root / session.session_id / "session.jsonl"
    before = source.read_bytes()
    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3",
        session_store=store,
    )
    try:
        resumed = application.threads.resume(
            session.session_id,
            workspace_path=str(resumed_workspace),
        )
        assert resumed.workspace_path == str(resumed_workspace)
        assert application.threads.read(session.session_id).workspace_path == str(
            resumed_workspace
        )
        listed = next(
            thread
            for thread in application.threads.list()
            if thread.id == session.session_id
        )
        assert listed.workspace_path == str(resumed_workspace)
        with pytest.raises(ProjectNotTrustedError):
            application.turns.start(session.session_id, prompt="must remain fenced")
        assert source.read_bytes() == before
        assert store.get_session(session.session_id).metadata["workspace"] == str(
            original_workspace
        )
    finally:
        application.close()


def test_p6_import_projection_tail_merges_back_into_original_session(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = SessionStore(tmp_path / "sessions")
    original = _seed_cli_session(store, workspace)
    database_path = tmp_path / "state.sqlite3"
    database = Database(database_path)
    database.initialize()
    now = utc_now()
    project = Project(
        canonical_path=str(workspace),
        display_name="workspace",
        created_at=now,
        updated_at=now,
        last_opened_at=now,
    )
    imported_thread = Thread(
        id="thr_p6_projection",
        project_id=project.id,
        title=original.title,
        mode=ThreadMode.CODE,
        workspace_path=str(workspace),
        created_at=now,
        updated_at=now,
    )
    transcript = [
        ("user", "remember this"),
        ("assistant", "remembered"),
        ("user", "continued under P6"),
        ("assistant", "P6 continuation"),
    ]
    with database.transaction() as connection:
        ProjectRepository(connection).add(project)
        ThreadRepository(connection).add(imported_thread)
        turns = TurnRepository(connection)
        items = ItemRepository(connection)
        for ordinal, pair in enumerate((transcript[:2], transcript[2:]), start=1):
            turn = Turn(
                thread_id=imported_thread.id,
                ordinal=ordinal,
                prompt=pair[0][1],
                status=TurnStatus.COMPLETED,
                stop_reason="completed",
                started_at=now,
                completed_at=now,
            )
            turns.add(turn)
            for item_ordinal, (role, content) in enumerate(pair, start=1):
                items.add(
                    Item(
                        thread_id=imported_thread.id,
                        turn_id=turn.id,
                        ordinal=item_ordinal,
                        kind=(
                            ItemKind.USER_MESSAGE
                            if role == "user"
                            else ItemKind.ASSISTANT_MESSAGE
                        ),
                        status=ItemStatus.COMPLETED,
                        summary=content,
                        payload={"text": content},
                        created_at=now,
                        updated_at=now,
                    )
                )
        LegacyImportRepository(connection).add(
            source_key=f"{store.root.resolve()}::{original.session_id}",
            source_session_id=original.session_id,
            project_id=project.id,
            thread_id=imported_thread.id,
            imported_at=now,
        )

    application = DeepCodeApplication.open(database_path, session_store=store)
    try:
        visible = application.threads.list()
        assert [thread.id for thread in visible] == [original.session_id]
        recovered = store.get_session(original.session_id)
        assert [message.content for message in recovered.messages] == [
            "remember this",
            "remembered",
            "continued under P6",
            "P6 continuation",
        ]
    finally:
        application.close()
