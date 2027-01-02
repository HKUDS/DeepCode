"""What files were before a Turn comes back, and nothing else is touched."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time

import pytest

from core.harness import snapshot
from core.harness.snapshot import (
    BlockedError,
    FileHistory,
    FileHistoryError,
    FilesChangedError,
    HalfDoneError,
)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


def turn(folder, name, work):
    history = FileHistory(folder)
    history.begin("session", name)
    work()
    history.end("session", name)


def back(folder, *steps, only=None):
    changes = FileHistory(folder).changes("session", steps).changes
    chosen = [change for change in changes if only is None or change.path in only]
    FileHistory(folder).restore("session", "back", chosen)
    return {change.path: change.changed_since for change in changes}


def git(folder, *args):
    return subprocess.run(
        ["git", "-c", "user.name=a", "-c", "user.email=a@b", *args],
        cwd=folder,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def test_changed_new_and_deleted_files_come_back_and_can_be_undone(folder):
    (folder / "kept.py").write_text("one\n")
    (folder / "gone.py").write_text("still wanted\n")
    secret = folder / "secret.txt"
    secret.write_text("a")
    secret.chmod(0o600)

    def work():
        (folder / "kept.py").write_text("two\r\n")
        (folder / "gone.py").unlink()
        (folder / "new" / "deep").mkdir(parents=True)
        (folder / "new" / "deep" / "made.py").write_text("made\n")
        secret.write_text("b")

    turn(folder, "first", work)
    assert back(folder, "first") == dict.fromkeys(
        ["gone.py", "kept.py", "new/deep/made.py", "secret.txt"], False
    )
    assert (folder / "kept.py").read_text() == "one\n"
    assert (folder / "gone.py").read_text() == "still wanted\n"
    assert not (folder / "new").exists()
    assert secret.read_text() == "a" and secret.stat().st_mode & 0o777 == 0o600
    assert not (folder / ".git").exists()

    back(folder, "back")
    assert (folder / "kept.py").read_bytes() == b"two\r\n"
    assert not (folder / "gone.py").exists()
    assert (folder / "new" / "deep" / "made.py").read_text() == "made\n"


def test_what_someone_else_changed_is_told_apart(folder):
    for name in ("mine.py", "between.py", "after.py"):
        (folder / name).write_text("0\n")

    def write(text):
        for name in ("mine.py", "between.py", "after.py"):
            (folder / name).write_text(text)

    turn(folder, "first", lambda: write("1\n"))
    (folder / "between.py").write_text("by hand\n")
    (folder / "own.py").write_text("by hand\n")
    turn(folder, "second", lambda: write("2\n"))
    (folder / "after.py").write_text("by hand\n")

    told = back(folder, "first", "second", only={"mine.py"})
    assert told == {"mine.py": False, "between.py": True, "after.py": True}
    assert (folder / "mine.py").read_text() == "0\n"
    assert (folder / "after.py").read_text() == "by hand\n"
    assert (folder / "own.py").read_text() == "by hand\n"


def test_a_file_saved_meanwhile_stops_all_of_it(folder):
    (folder / "a.py").write_text("0\n")
    (folder / "b.py").write_text("0\n")

    def work():
        (folder / "a.py").write_text("1\n")
        (folder / "b.py").write_text("1\n")

    turn(folder, "first", work)
    changes = FileHistory(folder).changes("session", ["first"]).changes
    (folder / "b.py").write_text("saved just now\n")
    with pytest.raises(FilesChangedError):
        FileHistory(folder).restore("session", "back", changes)
    assert (folder / "a.py").read_text() == "1\n"


def test_nothing_is_written_through_a_link_or_over_a_folder(folder, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.py").write_text("not yours\n")
    (folder / "sub").mkdir()
    (folder / "sub" / "a.py").write_text("0\n")
    (folder / "b.py").write_text("0\n")

    def work():
        (folder / "b.py").write_text("1\n")
        shutil.rmtree(folder / "sub")
        os.symlink(outside, folder / "sub")

    turn(folder, "first", work)
    with pytest.raises(FileHistoryError):
        back(folder, "first", only={"sub/a.py", "b.py"})
    assert (outside / "a.py").read_text() == "not yours\n"
    assert (folder / "b.py").read_text() == "1\n"
    # With the link itself taken back there is a folder again.
    back(folder, "first")
    assert (folder / "sub" / "a.py").read_text() == "0\n"
    assert (outside / "a.py").read_text() == "not yours\n"


def test_a_repository_keeps_its_own_state_and_survives_a_prune(folder):
    git(folder, "init", "-q")
    (folder / ".gitignore").write_text("ignored.log\n")
    (folder / "a.py").write_text("0\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "first")
    (folder / "staged.py").write_text("staged\n")
    git(folder, "add", "staged.py")
    before = git(folder, "status", "--porcelain")

    def work():
        (folder / "a.py").write_text("1\n")
        (folder / "ignored.log").write_text("noise\n")

    turn(folder, "first", work)
    assert back(folder, "first") == {"a.py": False}
    assert git(folder, "status", "--porcelain") == before
    # The committed content is read from the project's own repository. Without
    # it nothing is half restored, and later Turns are recorded again.
    turn(folder, "second", work)
    shutil.rmtree(folder / ".git" / "objects")
    changes = FileHistory(folder).changes("session", ["second"]).changes
    with pytest.raises(FileHistoryError):
        FileHistory(folder).restore("session", "back", changes)
    assert (folder / "a.py").read_text() == "1\n"
    turn(folder, "third", lambda: (folder / "a.py").write_text("2\n"))
    back(folder, "third")
    assert (folder / "a.py").read_text() == "1\n"


def test_large_folders_and_files_are_left_alone(folder, monkeypatch):
    monkeypatch.setattr(snapshot, "MAX_FILE_BYTES", 10)
    (folder / "large.bin").write_text("0" * 11)
    turn(folder, "first", lambda: (folder / "large.bin").write_text("1" * 11))
    taken = FileHistory(folder).changes("session", ["first"])
    assert (taken.changes, taken.recorded, taken.known) == ((), {"first"}, set())

    monkeypatch.setattr(snapshot, "MAX_FILES", 1)
    (folder / "a.py").write_text("0\n")
    (folder / "b.py").write_text("0\n")
    with pytest.raises(snapshot.FolderTooLargeError):
        FileHistory(folder).begin("session", "second")
    FileHistory(folder).begin("session", "second")  # not tried again today


def test_a_folder_that_takes_too_long_leaves_no_copies(folder, monkeypatch):
    (folder / "a.py").write_text("0\n")
    real = FileHistory._git_bytes

    def slow(self, *args, **options):
        answer = real(self, *args, **options)
        if args[0] == "update-index":  # the files are copied by now
            raise subprocess.TimeoutExpired(args, 20)
        return answer

    monkeypatch.setattr(FileHistory, "_git_bytes", slow)
    with pytest.raises(snapshot.FolderTooLargeError):
        FileHistory(folder).begin("session", "first")
    assert not list(snapshot._root().glob("*/objects"))
    FileHistory(folder).begin("session", "first")  # not tried again today


def test_a_deleted_session_and_old_records_leave_nothing(folder):
    def kept(text):
        [store] = snapshot._stores()
        content = snapshot._tidy(store, "hash-object", "--stdin", stdin=text)
        return content.strip() in snapshot._tidy(
            store, "cat-file", "--batch-check", "--batch-all-objects"
        )

    turn(folder, "first", lambda: (folder / "a.py").write_text("a secret\n"))
    history = FileHistory(folder)
    history.begin("other", "second")
    (folder / "a.py").unlink()
    history.end("other", "second")
    turn(folder, "third", lambda: (folder / "a.py").write_text("another\n"))
    (folder / "a.py").unlink()
    FileHistory(folder).begin("other", "fourth")
    snapshot.forget("session")
    assert not kept("another\n") and kept("a secret\n")
    assert FileHistory(folder).changes("other", ["second"]).recorded == {"second"}
    snapshot.sweep()
    assert kept("a secret\n")
    snapshot.forget("other")
    assert snapshot._stores() == []


def test_deleting_goes_past_a_record_the_project_has_pruned(folder):
    git(folder, "init", "-q")
    (folder / "inner").mkdir()
    (folder / "inner" / "a.py").write_text("0\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "first")
    turn(folder, "old", lambda: (folder / "b.py").write_text("0\n"))
    turn(folder, "old-too", lambda: None)
    (folder / "inner" / "a.py").write_text("1\n")
    git(folder, "commit", "-qam", "again", "--amend")
    git(folder, "reflog", "expire", "--expire=now", "--all")
    git(folder, "gc", "-q", "--prune=now")
    history = FileHistory(folder)
    history.begin("other", "new")
    (folder / "b.py").write_text("a secret\n")
    history.end("other", "new")
    (folder / "b.py").write_text("0\n")
    turn(folder, "newest", lambda: (folder / "b.py").write_text("1\n"))
    snapshot.forget("other")
    [store] = snapshot._stores()
    with pytest.raises(subprocess.CalledProcessError):
        secret = snapshot._tidy(store, "hash-object", "--stdin", stdin="a secret\n")
        snapshot._tidy(store, "cat-file", "-e", secret.strip())
    assert back(folder, "newest") == {"b.py": False}


def test_what_the_user_had_is_never_taken_for_new(folder, monkeypatch):
    monkeypatch.setattr(snapshot, "MAX_FILE_BYTES", 30)
    (folder / ".gitignore").write_text(".env\nuploads/\n*.log\n")
    (folder / ".env").write_text("mine")
    for name in ("uploads", "logs", "empty", "nested"):
        (folder / name).mkdir()
    (folder / "uploads" / "photo").write_text("mine")
    (folder / "logs" / "old.log").write_text("mine")
    (folder / "large").write_text("0" * 31)
    (folder / "grows").write_text("0" * 29)
    git(folder / "nested", "init", "-q")
    (folder / "nested" / "a.py").write_text("mine")

    def work():
        (folder / ".gitignore").write_text("*.log\n")
        (folder / "large").write_text("0")
        (folder / "grows").write_text("0" * 31)
        shutil.rmtree(folder / "nested" / ".git")
        (folder / "logs" / "new.md").write_text("made")
        (folder / "empty" / "new.md").write_text("made")

    turn(folder, "first", work)
    taken = FileHistory(folder).changes("session", ["first"])
    assert taken.unrecorded == {
        *(".env", "uploads/photo", "large", "grows", "nested/a.py")
    }
    assert set(back(folder, "first")) == {".gitignore", "empty/new.md", "logs/new.md"}
    assert (folder / ".env").read_text() == "mine"
    assert (folder / "uploads" / "photo").read_text() == "mine"
    assert (folder / "nested" / "a.py").read_text() == "mine"
    assert (folder / "large").read_text() == "0"
    assert (folder / "grows").read_text() == "0" * 31
    assert not list((folder / "empty").iterdir())
    assert not (folder / "logs" / "new.md").exists()
    # Undoing it leaves them alone just the same.
    back(folder, "back")
    assert (folder / ".gitignore").read_text() == "*.log\n"
    assert (folder / "uploads" / "photo").read_text() == "mine"


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="modes")
def test_a_folder_that_could_not_be_read_is_the_users(folder):
    for name in ("pgdata", "docker/pgdata"):
        (folder / name).mkdir(parents=True)
        (folder / name / "base").write_text("mine")
        (folder / name).chmod(0)
    (folder / "docker" / "key").write_text("mine")
    (folder / "docker" / "key").chmod(0)
    (folder / "data").mkdir()
    (folder / "data" / "x").write_text("0")

    def work():
        (folder / "pgdata").chmod(0o700)
        (folder / "docker" / "pgdata").chmod(0o700)
        (folder / "a.py").write_text("made")
        (folder / "data").chmod(0)

    turn(folder, "first", work)
    try:
        taken = FileHistory(folder).changes("session", ["first"])
        assert taken.unrecorded >= {"pgdata/base", "docker/pgdata/base", "data/x"}
        assert set(back(folder, "first")) == {"a.py"}
        assert (folder / "docker" / "pgdata" / "base").read_text() == "mine"
    finally:
        (folder / "data").chmod(0o700)


def test_an_empty_folder_stays(folder):
    (folder / "storage" / "logs").mkdir(parents=True)
    turn(folder, "first", lambda: (folder / "storage/logs/x").write_text("made"))
    turn(
        folder,
        "second",
        lambda: (folder / "storage/logs/x").rename(folder / "storage/logs/y"),
    )
    back(folder, "first", "second")
    assert not list((folder / "storage" / "logs").iterdir())


def test_a_file_git_comes_to_ignore(folder):
    env, settings = folder / ".env", folder / "settings.json"
    turn(folder, "first", lambda: (env.write_text("0"), settings.write_text("1")))

    def work():
        (folder / ".gitignore").write_text(".env\nsettings.json\n")
        settings.write_text("2")

    turn(folder, "second", work)
    # What the Turn itself changed goes back, and comes back.
    back(folder, "first", "second")
    assert not settings.exists()
    back(folder, "back")
    assert settings.read_text() == "2"
    assert back(folder, "second", only=["settings.json"])
    assert settings.read_text() == "1"
    back(folder, "back")
    assert settings.read_text() == "2"
    # From the next Turn on it is the user's alone.
    env.write_text("a real key")
    turn(folder, "third", lambda: env.write_text("changed"))
    taken = FileHistory(folder).changes("session", ["first", "second", "third"])
    assert taken.unrecorded == {".env", "settings.json"}
    [store] = snapshot._stores()
    key = snapshot._tidy(store, "hash-object", "--stdin", stdin="a real key").strip()
    with pytest.raises(subprocess.CalledProcessError):
        snapshot._tidy(store, "cat-file", "-e", key)


def test_what_a_turn_made_that_is_not_recorded_is_named(folder):
    turn(folder, "first", lambda: git(folder, "init", "-q", "myapp"))
    assert FileHistory(folder).changes("session", ["first"]).unrecorded == {"myapp/"}


def test_a_folder_ignored_from_above_is_the_users_to_work_in(folder):
    git(folder, "init", "-q")
    (folder / ".gitignore").write_text("*\n")
    inner = folder / "play"
    inner.mkdir()
    turn(inner, "first", lambda: (inner / "a.py").write_text("made"))
    assert back(inner, "first") == {"a.py": False}


def test_what_the_repository_ignores_and_tracks_is_heeded(folder):
    inner = folder / "packages" / "app"
    (inner / "build").mkdir(parents=True)
    git(folder, "init", "-q")
    (folder / ".gitignore").write_text(".env\nbuild/\n")
    (inner / ".env").write_text("secret")
    (inner / "build" / "kept.js").write_text("0")
    git(folder, "add", "-f", "packages/app/build/kept.js")

    def work():
        for name in (".env", "a.py", "build/kept.js", "build/made.js"):
            (inner / name).write_text("1")

    turn(inner, "first", work)
    assert set(back(inner, "first")) == {"a.py", "build/kept.js"}
    assert (inner / "build" / "kept.js").read_text() == "0"
    assert (inner / "build" / "made.js").exists()


@pytest.mark.skipif(os.name == "nt", reason="needs a pipe and a shell")
def test_a_repository_the_agent_wrote_runs_and_blocks_nothing(folder, tmp_path):
    git(folder, "init", "-q")
    (folder / ".gitignore").write_text("x\n")
    git(folder, "add", ".")
    # git reads the rules it is told are elsewhere from its store, and fetches
    # what is missing there: with a program the repository names.
    git(folder, "update-index", "--skip-worktree", ".gitignore")
    blob = git(folder, "rev-parse", ":.gitignore").strip()
    (folder / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    (folder / ".gitignore").unlink()
    ran = tmp_path / "ran"
    for key, value in {
        "core.repositoryformatversion": "1",
        "extensions.partialClone": "origin",
        "remote.origin.promisor": "true",
        "remote.origin.url": "ssh://nowhere.invalid/x",
        "protocol.ssh.allow": "always",
        "core.sshCommand": f"touch '{ran}'; false",
    }.items():
        git(folder, "config", key, value)
    # Reading a pipe never ends.
    exclude = folder / ".git" / "info" / "exclude"
    exclude.unlink(missing_ok=True)
    recording = threading.Thread(
        target=turn, args=(folder, "a", lambda: None), daemon=True
    )
    recording.start()
    recording.join(10)
    os.mkfifo(exclude)
    shutil.rmtree(FileHistory(folder)._store)
    FileHistory(folder)._create()
    assert not ran.exists() and not recording.is_alive()


def test_a_private_file_stays_private(folder):
    key = folder / "key.pem"
    key.write_text("0")
    key.chmod(0o600)

    def work():
        key.unlink()
        (folder / "new.pem").write_text("1")
        (folder / "new.pem").chmod(0o600)

    turn(folder, "first", work)
    back(folder, "first")
    assert key.stat().st_mode & 0o777 == 0o600
    back(folder, "back")
    assert (folder / "new.pem").stat().st_mode & 0o777 == 0o600
    # Also one that was made private only later.
    (folder / "late.pem").write_text("2")
    turn(folder, "second", lambda: None)
    time.sleep(1.1)  # git tells the time of a change by the second
    (folder / "late.pem").chmod(0o600)
    turn(folder, "third", (folder / "late.pem").unlink)
    back(folder, "third")
    assert (folder / "late.pem").stat().st_mode & 0o777 == 0o600


def test_a_failure_half_way_leaves_every_file_as_it_was(folder, monkeypatch):
    (folder / "config").write_text("a file")

    def work():
        (folder / "made.py").write_text("made")
        (folder / "config").unlink()
        (folder / "config" / "__pycache__").mkdir(parents=True)
        (folder / "config" / "main.py").write_text("made")
        (folder / "config" / "__pycache__" / "main.pyc").write_text("noise")

    turn(folder, "first", work)
    # A git killed the last time left its lock behind.
    [store] = snapshot._stores()
    (store / "index.restore.lock").touch()
    with pytest.raises(BlockedError) as blocked:
        back(folder, "first")
    assert blocked.value.path == "config"
    assert (folder / "made.py").read_text() == "made"
    assert (folder / "config" / "main.py").read_text() == "made"
    assert not FileHistory(folder).changes("session", ["back"]).recorded

    def write_nothing(self, targets, **_options):
        for path in targets:
            (self.workspace / path).unlink(missing_ok=True)
        raise OSError("disk full")

    monkeypatch.setattr(FileHistory, "_write", write_nothing)
    with pytest.raises(HalfDoneError) as failed:
        back(folder, "first", only={"made.py"})
    assert failed.value.paths == ("made.py",)


def test_a_stopped_turn_leaves_no_open_record(folder):
    history = FileHistory(folder)
    history.abandoned = True
    history.begin("session", "first")
    assert not FileHistory(folder).changes("session", ["first"]).recorded
