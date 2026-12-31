import os
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from core.application import DeepCodeApplication
from core.application.errors import (
    ConflictError,
    InvalidArgumentError,
    ThreadNotFoundError,
    ThreadUnreadableError,
    WorkspaceOutOfScopeError,
)
from core.application.event_service import EventBroker
from core.application.views import project_view
from core.domain import (
    AutomationActivationStatus,
    AutomationScheduleKind,
    ThreadStatus,
    TrustState,
)
from core.persistence.thread_repository import ThreadRepository
from tests.app_server.support import PausedFactory


def test_project_and_thread_survive_application_restart(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    database_path = tmp_path / "state.sqlite3"

    first = DeepCodeApplication.open(database_path)
    project = first.projects.add(str(workspace), trust_state=TrustState.TRUSTED)
    thread = first.threads.start(project.id, title="Persistent thread")

    second = DeepCodeApplication.open(database_path)
    assert second.projects.read(project.id) == project
    assert second.threads.read(thread.id) == thread
    assert second.threads.list(project.id) == [thread]


def test_adding_same_canonical_project_is_idempotent(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")

    first = application.projects.add(str(workspace), display_name="First")
    second = application.projects.add(str(workspace / "."), display_name="Ignored")

    assert second.id == first.id
    assert second.display_name == "First"
    assert len(application.projects.list()) == 1


def test_a_removed_project_leaves_the_list_until_its_folder_is_opened_again(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    other = tmp_path / "other"
    workspace.mkdir()
    other.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(
        str(workspace), display_name="Renamed", trust_state=TrustState.TRUSTED
    )
    kept = application.projects.add(str(other))
    thread = application.threads.start(project.id, title="Kept history")

    application.projects.remove(project.id)

    # Reading the Sessions from disk again does not bring the project back.
    application.threads.reconcile()
    assert [entry.id for entry in application.projects.list()] == [kept.id]
    assert application.threads.list() == []
    assert application.threads.list(project.id) == [thread]

    opened = application.projects.add(str(workspace))
    assert (opened.id, opened.display_name) == (project.id, "Renamed")
    assert {entry.id for entry in application.projects.list()} == {
        project.id,
        kept.id,
    }
    assert application.threads.list() == [thread]


@pytest.mark.parametrize("status", [ThreadStatus.RUNNING, ThreadStatus.WAITING])
def test_a_project_with_work_going_on_stays_on_the_list(
    tmp_path: Path, status: ThreadStatus
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace), trust_state=TrustState.TRUSTED)
    thread = application.threads.start(project.id, title="At work")
    with application.database.transaction() as connection:
        ThreadRepository(connection).update(replace(thread, status=status))

    with pytest.raises(ConflictError, match="running Session") as refused:
        application.projects.remove(project.id)

    assert "still at work" in refused.value.user_message
    assert len(application.projects.list()) == 1


def test_a_project_says_whether_its_folder_is_still_there(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    assert project_view(project)["folderExists"] is True

    workspace.rename(tmp_path / "moved")

    assert project_view(application.projects.list()[0])["folderExists"] is False


def test_a_project_with_a_scheduled_automation_stays_on_the_list(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace), trust_state=TrustState.TRUSTED)
    created = application.automations.create(
        project_id=project.id,
        name="Nightly",
        prompt="Look after the repository",
        schedule_kind=AutomationScheduleKind.INTERVAL,
        interval_seconds=3600,
    )

    with pytest.raises(ConflictError, match="scheduled automation"):
        application.projects.remove(project.id)

    application.automations.update(
        created.automation.id, status=AutomationActivationStatus.PAUSED
    )
    assert application.projects.remove(project.id)
    # A new name is no reason to come back, a schedule is.
    application.automations.update(created.automation.id, name="Renamed")
    assert application.projects.list() == []
    changed: list[bool] = []
    application.projects.subscribe_changes(lambda: changed.append(True))
    application.automations.update(
        created.automation.id, status=AutomationActivationStatus.ENABLED
    )
    assert [entry.id for entry in application.projects.list()] == [project.id]
    assert changed


@pytest.mark.parametrize("work", ["session", "fork", "message", "automation"])
def test_new_work_brings_a_removed_project_back(tmp_path: Path, work: str) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    factory = PausedFactory()
    factory.release.set()
    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3", session_factory=factory
    )
    try:
        project = application.projects.add(
            str(workspace), trust_state=TrustState.TRUSTED
        )
        thread = application.threads.start(project.id, title="Opened elsewhere")
        application.projects.remove(project.id)

        # Another window still shows the Session, or the CLI works in the folder.
        if work == "session":
            application.threads.start(project.id, title="New")
        elif work == "fork":
            application.threads.fork(thread.id)
        elif work == "message":
            application.turns.start(thread.id, prompt="go on")
            assert factory.finished.wait(5)
        else:
            application.automations.create(
                project_id=project.id,
                name="Nightly",
                prompt="Look after the repository",
                schedule_kind=AutomationScheduleKind.MANUAL,
            )

        assert [entry.id for entry in application.projects.list()] == [project.id]
    finally:
        application.close()


def test_workspace_cannot_escape_project_through_symlink(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    escape = workspace / "escape"
    escape.symlink_to(outside, target_is_directory=True)
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))

    with pytest.raises(WorkspaceOutOfScopeError):
        application.threads.start(
            project.id,
            title="Escape",
            workspace_path=str(escape),
        )


def test_thread_mutation_and_replay_have_monotonic_sequences(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    thread = application.threads.start(project.id, title="Original")
    renamed = application.threads.rename(thread.id, "Renamed")
    archived = application.threads.archive(thread.id)
    assert application.threads.list(project.id) == []
    restored = application.threads.archive(thread.id, archived=False)
    assert [listed.id for listed in application.threads.list(project.id)] == [thread.id]

    events = application.events.replay(thread.id)
    assert [event.sequence for event in events] == [1, 2, 3, 4]
    assert [event.type for event in events] == [
        "thread.created",
        "thread.renamed",
        "thread.archived",
        "thread.restored",
    ]
    assert renamed.title == "Renamed"
    assert archived.status is ThreadStatus.ARCHIVED
    assert restored.status is ThreadStatus.IDLE
    assert restored.archived_at is None
    assert application.events.replay(thread.id, after=1) == events[1:]


def test_thread_and_authoritative_event_commit_atomically(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))

    with patch(
        "core.application.thread_service.EventRepository.append",
        side_effect=RuntimeError("event write failed"),
    ):
        with pytest.raises(RuntimeError, match="event write failed"):
            application.threads.start(project.id, title="Must roll back")

    assert application.threads.list(project.id) == []


def test_fork_stays_in_project_and_records_parent(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    source = application.threads.start(project.id, title="Source")
    fork = application.threads.fork(source.id)

    assert fork.parent_thread_id == source.id
    assert fork.project_id == project.id
    assert fork.title == "Fork of Source"


def test_live_event_broker_is_bounded_and_reports_loss() -> None:
    broker = EventBroker(default_capacity=2)
    token = broker.subscribe()
    from core.domain import DomainEvent

    for sequence in range(1, 5):
        broker.publish(
            DomainEvent(
                sequence=sequence,
                type="thread.updated",
                thread_id="thr_test",
                payload={"sequence": sequence},
            )
        )

    batch = broker.drain(token)
    assert [event.sequence for event in batch.events] == [3, 4]
    assert batch.dropped == 2
    assert broker.drain(token).events == ()


def _session_file(application: DeepCodeApplication, thread_id: str) -> Path:
    return application.session_store.root / thread_id / "session.jsonl"


@pytest.mark.parametrize("damage", ["truncated", "unreadable"])
def test_a_session_that_cannot_be_read_keeps_its_thread_history(
    tmp_path: Path,
    damage: str,
) -> None:
    # Reconciling used to treat such a Session as removed and delete its
    # thread row, which takes its turns, approvals and events with it.
    if damage == "unreadable" and (sys.platform == "win32" or os.geteuid() == 0):
        pytest.skip("file permissions don't stop this user reading")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    thread = application.threads.start(project.id, title="Original")
    application.threads.rename(thread.id, "Renamed")
    path = _session_file(application, thread.id)
    original = path.read_bytes()

    if damage == "truncated":
        path.write_bytes(b"")
    else:
        path.chmod(0)
        os.utime(path, ns=(1, 1))
    try:
        # Still listed; opening it says why it can't, not that it is gone.
        assert [listed.id for listed in application.threads.list(project.id)] == [
            thread.id
        ]
        with pytest.raises(ThreadUnreadableError, match="could not be read"):
            application.threads.read(thread.id)
        with pytest.raises(ThreadUnreadableError):
            application.threads.resume(thread.id)
    finally:
        path.chmod(0o600)
        path.write_bytes(original)

    assert application.threads.read(thread.id).title == "Renamed"
    assert [event.type for event in application.events.replay(thread.id)] == [
        "thread.created",
        "thread.renamed",
    ]


def test_a_turn_is_refused_while_its_session_cannot_be_read(tmp_path: Path) -> None:
    # It used to be admitted and then fail with "session not found", leaving
    # a failed Turn in the thread's history and no word to the user.
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace), trust_state=TrustState.TRUSTED)
    thread = application.threads.start(project.id, title="Original")
    path = _session_file(application, thread.id)
    original = path.read_bytes()

    path.write_bytes(b"")
    try:
        with pytest.raises(ThreadUnreadableError):
            application.turns.start(thread.id, prompt="hello")
    finally:
        path.write_bytes(original)

    assert application.turns.list_for_thread(thread.id) == ()


def test_a_session_removed_from_disk_drops_its_thread(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace))
    thread = application.threads.start(project.id, title="Removed")

    shutil.rmtree(_session_file(application, thread.id).parent)

    assert application.threads.list(project.id) == []
    with pytest.raises(ThreadNotFoundError):
        application.threads.read(thread.id)


def test_list_directories_shows_visible_subfolders_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    root = home / "code"
    (root / "beta").mkdir(parents=True)
    (root / "Alpha").mkdir()
    (root / ".hidden").mkdir()
    (root / "notes.txt").write_text("not a folder", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")

    listing = application.projects.list_directories(str(root))
    assert listing.path == str(root.resolve())
    assert listing.parent == str(root.resolve().parent)
    assert listing.folders == ("Alpha", "beta")
    assert listing.truncated is False

    # No path means the home folder; "~" is expanded the same way.
    assert application.projects.list_directories().path == str(home.resolve())
    assert application.projects.list_directories("~/code").folders == (
        "Alpha",
        "beta",
    )

    # The filesystem root has no parent to go up to.
    assert application.projects.list_directories(root.anchor).parent is None


def test_list_directories_follows_folder_links(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    try:
        (root / "linked").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available")
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    assert application.projects.list_directories(str(root)).folders == ("linked",)


def test_list_directories_rejects_paths_it_cannot_list(tmp_path: Path) -> None:
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    for bad in ("relative/path", str(tmp_path / "missing"), str(file_path)):
        with pytest.raises(InvalidArgumentError):
            application.projects.list_directories(bad)


def test_list_directories_marks_a_long_listing_truncated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.application import project_service

    for name in ("c", "a", "b"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(project_service, "DIRECTORY_LIST_LIMIT", 2)
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    listing = application.projects.list_directories(str(tmp_path))
    assert listing.folders == ("a", "b")
    assert listing.truncated is True
