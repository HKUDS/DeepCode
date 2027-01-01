from __future__ import annotations

import contextlib
import subprocess
import shutil
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.application import DeepCodeApplication, test_service
from core.application.errors import (
    ConflictError,
    FileChangedError,
    FileNotFoundApplicationError,
    GitUnavailableError,
    TerminalNotFoundError,
    WorkspaceOutOfScopeError,
)
from core.application.file_service import MAX_READ_LIMIT
from core.application.git_service import DiffLine
from core.application.worktree_service import WorktreeService
from core.domain import TrustState
from core.domain.item import ItemKind, ItemStatus
from core.domain.turn import Turn, TurnStatus
from core.persistence.execution_repository import TurnRepository
from tests.app_server.support import PausedFactory


def _git(workspace: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ["git", *arguments],
        cwd=workspace,
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout


def _repository(path: Path) -> None:
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.name", "DeepCode Test")
    _git(path, "config", "user.email", "deepcode@example.test")
    (path / "tracked.txt").write_text("one\ntwo\n", encoding="utf-8")
    (path / "secondary.txt").write_text("secondary\n", encoding="utf-8")
    _git(path, "add", "tracked.txt", "secondary.txt")
    _git(path, "commit", "-q", "-m", "base")


def _application(tmp_path: Path, workspace: Path) -> tuple[DeepCodeApplication, str]:
    application = DeepCodeApplication.open(tmp_path / "state.sqlite3")
    project = application.projects.add(str(workspace), trust_state=TrustState.TRUSTED)
    thread = application.threads.start(project.id, title="P4 workbench")
    return application, thread.id


@pytest.mark.parametrize(
    "separator", ["\r", "\v", "\f", "\x1c", "\x85", "\u2028", "\u2029"]
)
def test_git_diff_preserves_non_lf_characters_inside_lines(
    tmp_path: Path, separator: str
) -> None:
    workspace = tmp_path / "workspace"
    _repository(workspace)
    tracked = workspace / "tracked.txt"
    tracked.write_bytes(f"before{separator}old\nkeep{separator}value\n".encode())
    _git(workspace, "add", "tracked.txt")
    _git(workspace, "commit", "-q", "-m", "line boundaries")
    tracked.write_bytes(f"before{separator}new\nkeep{separator}value\nend\n".encode())
    application, thread_id = _application(tmp_path, workspace)
    try:
        diff = application.git.diff(thread_id, path="tracked.txt")[0]
        assert (diff.additions, diff.deletions) == (2, 1)
        assert _git(workspace, "diff", "--numstat", "--", "tracked.txt").startswith(
            "2\t1\t"
        )
        assert diff.hunks[0].lines == (
            DiffLine("deletion", f"before{separator}old", 1, None),
            DiffLine("addition", f"before{separator}new", None, 1),
            DiffLine("context", f"keep{separator}value", 2, 2),
            DiffLine("addition", "end", None, 3),
        )
    finally:
        application.close()


@pytest.mark.parametrize(
    "separator", ["\r", "\v", "\f", "\x1c", "\x85", "\u2028", "\u2029"]
)
def test_untracked_git_diff_preserves_non_lf_characters_inside_lines(
    tmp_path: Path, separator: str
) -> None:
    workspace = tmp_path / "workspace"
    _repository(workspace)
    (workspace / "new.txt").write_bytes(f"alpha{separator}beta\nnext\n".encode())
    application, thread_id = _application(tmp_path, workspace)
    try:
        diff = application.git.diff(thread_id, path="new.txt")[0]
        assert (diff.additions, diff.deletions) == (2, 0)
        assert diff.hunks[0].lines == (
            DiffLine("addition", f"alpha{separator}beta", None, 1),
            DiffLine("addition", "next", None, 2),
        )
    finally:
        application.close()


@pytest.mark.parametrize(
    "content,expected",
    [
        (b"", []),
        (b"\n", [""]),
        (b"one", ["one"]),
        (b"one\n", ["one"]),
        (b"one\n\n", ["one", ""]),
        (b"one\r\n", ["one\r"]),
    ],
)
def test_untracked_git_diff_handles_final_newlines(
    tmp_path: Path, content: bytes, expected: list[str]
) -> None:
    workspace = tmp_path / "workspace"
    _repository(workspace)
    (workspace / "new.txt").write_bytes(content)
    application, thread_id = _application(tmp_path, workspace)
    try:
        diff = application.git.diff(thread_id, path="new.txt")[0]
        assert diff.additions == len(expected)
        assert [line.text for line in diff.hunks[0].lines] == expected
        assert [line.new_line for line in diff.hunks[0].lines] == list(
            range(1, len(expected) + 1)
        )
    finally:
        application.close()


def test_file_tree_read_and_optimistic_edit_stay_inside_workspace(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    (workspace / "src").mkdir()
    source = workspace / "src" / "main.py"
    source.write_text("answer = 41\n", encoding="utf-8")
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    (workspace / "escape").symlink_to(outside, target_is_directory=True)
    application, thread_id = _application(tmp_path, workspace)
    try:
        entries, truncated = application.files.list(thread_id, depth=3)
        assert truncated is False
        assert {entry.path for entry in entries} >= {"src", "src/main.py", "escape"}
        assert (
            next(entry for entry in entries if entry.path == "escape").kind == "symlink"
        )

        # By name: what tools install is left out, and links are not followed.
        (workspace / "node_modules" / "pkg").mkdir(parents=True)
        (workspace / "node_modules" / "pkg" / "main.js").write_text(
            "", encoding="utf-8"
        )
        found, _ = application.files.list(thread_id, query="MAIN")
        assert [entry.path for entry in found] == ["src/main.py"]
        assert application.files.list(thread_id, query="secret") == ([], False)

        content = application.files.read(thread_id, "src/main.py")
        assert content.content == "answer = 41\n"
        updated = application.files.write(
            thread_id,
            "src/main.py",
            "answer = 42\n",
            expected_sha256=content.sha256,
        )
        assert updated.content == "answer = 42\n"
        with pytest.raises(FileChangedError):
            application.files.write(
                thread_id,
                "src/main.py",
                "answer = 43\n",
                expected_sha256=content.sha256,
            )
        with pytest.raises(WorkspaceOutOfScopeError):
            application.files.read(thread_id, "escape/secret.txt")
        # The editor creates a file again when it was deleted meanwhile.
        (workspace / "src" / "main.py").unlink()
        with pytest.raises(FileNotFoundApplicationError):
            application.files.read(thread_id, "src/main.py")
        application.files.write(
            thread_id, "src/main.py", "answer = 44\n", expected_sha256=None
        )
    finally:
        application.close()


def test_a_large_folder_lists_its_first_names(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    names = [f"{number:03}.txt" for number in range(800)]
    for name in reversed(names):
        (workspace / name).touch()
    application, thread_id = _application(tmp_path, workspace)
    try:
        entries, truncated = application.files.list(thread_id, depth=1)
        assert truncated is True
        assert [entry.name for entry in entries] == names[:750]
    finally:
        application.close()


def test_file_read_truncates_on_a_utf8_boundary_without_hashing_partial_content(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "unicode.txt"
    source.write_bytes(b"1234567" + "中".encode() + b"tail")
    application, thread_id = _application(tmp_path, workspace)
    try:
        content = application.files.read(thread_id, "unicode.txt", max_bytes=8)
        assert content.content == "1234567"
        assert content.truncated is True
        assert content.sha256 is None

        large = workspace / "large.txt"
        large.write_bytes(b"x" * (MAX_READ_LIMIT + 1))
        large_content = application.files.read(thread_id, "large.txt")
        assert large_content.byte_size == MAX_READ_LIMIT + 1
        assert large_content.truncated is True
        assert large_content.sha256 is None
    finally:
        application.close()


def test_git_status_and_diff_include_tracked_and_untracked_files(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    application, thread_id = _application(tmp_path, workspace)
    try:
        (workspace / "tracked.txt").write_text(
            "one\nchanged\nthree\n", encoding="utf-8"
        )
        (workspace / "new.txt").write_text("new line\n", encoding="utf-8")

        status = application.git.status(thread_id)
        by_path = {entry.path: entry for entry in status.entries}
        assert status.repository_root == str(workspace)
        assert by_path["tracked.txt"].kind == "modified"
        assert by_path["new.txt"].kind == "untracked"

        diffs = {
            file_diff.path: file_diff for file_diff in application.git.diff(thread_id)
        }
        assert diffs["tracked.txt"].additions == 2
        assert diffs["tracked.txt"].deletions == 1
        assert diffs["tracked.txt"].hunks[0].lines
        assert diffs["new.txt"].status == "untracked"
        assert diffs["new.txt"].additions == 1
        assert len(diffs["tracked.txt"].revision) == 64

        stale_revision = diffs["tracked.txt"].revision
        (workspace / "tracked.txt").write_text("changed again\n", encoding="utf-8")
        with pytest.raises(FileChangedError, match="changed since it was reviewed"):
            application.git.discard(thread_id, "tracked.txt", stale_revision)
        current = application.git.diff(thread_id, path="tracked.txt")[0]
        application.git.discard(thread_id, "tracked.txt", current.revision)
        assert (workspace / "tracked.txt").read_text(encoding="utf-8") == "one\ntwo\n"
        application.git.discard(thread_id, "new.txt", diffs["new.txt"].revision)
        assert not (workspace / "new.txt").exists()
    finally:
        application.close()


def test_git_diff_handles_unborn_repositories_renames_and_deletions(
    tmp_path: Path,
) -> None:
    unborn = tmp_path / "unborn"
    unborn.mkdir()
    _git(unborn, "init", "-q")
    (unborn / "first.txt").write_text("first\n", encoding="utf-8")
    _git(unborn, "add", "first.txt")
    application, thread_id = _application(tmp_path, unborn)
    try:
        staged = application.git.diff(thread_id, scope="all")
        assert staged[0].path == "first.txt"
        assert staged[0].status == "added"
        assert staged[0].additions == 1
        application.git.discard(thread_id, "first.txt", staged[0].revision)
        assert not (unborn / "first.txt").exists()
        assert application.git.status(thread_id).entries == ()
    finally:
        application.close()

    repository = tmp_path / "repository"
    _repository(repository)
    _git(repository, "mv", "tracked.txt", "renamed.txt")
    (repository / "secondary.txt").unlink()
    application, thread_id = _application(tmp_path, repository)
    try:
        status = {
            entry.path: entry for entry in application.git.status(thread_id).entries
        }
        assert status["renamed.txt"].original_path == "tracked.txt"
        assert status["secondary.txt"].kind == "deleted"
        diffs = {entry.path: entry for entry in application.git.diff(thread_id)}
        assert diffs["renamed.txt"].original_path == "tracked.txt"
        assert diffs["renamed.txt"].status == "renamed"
        assert diffs["secondary.txt"].deletions == 1
        application.git.discard(thread_id, "renamed.txt", diffs["renamed.txt"].revision)
        assert (repository / "tracked.txt").is_file()
        assert not (repository / "renamed.txt").exists()
        restored_deletion = application.git.diff(thread_id, path="secondary.txt")[0]
        application.git.discard(thread_id, "secondary.txt", restored_deletion.revision)
        assert (repository / "secondary.txt").is_file()
    finally:
        application.close()


def test_changes_of_a_project_inside_a_repository_are_its_own_files(
    tmp_path: Path,
) -> None:
    top = tmp_path / "repository"
    _repository(top)
    web = top / "web"
    (web / "gone").mkdir(parents=True)
    (web / ".gitignore").write_text("settings.local\n", encoding="utf-8")
    for name in ("app.js", "gone/deep.txt", "inside.txt", "leaves.txt"):
        (web / name).write_text(f"web {name}\n" * 9, encoding="utf-8")
    for name in ("app.js", "comes.txt"):
        (top / name).write_text(f"top {name}\n" * 9, encoding="utf-8")
    _git(top, "add", ".")
    _git(top, "commit", "-q", "-m", "a project in a folder")

    # Each has a namesake one folder up, or a name Git could take for a pattern.
    for folder in (top, web):
        (folder / "app.js").write_text("changed\n", encoding="utf-8")
        (folder / "settings.local").write_text(f"{folder.name}\n", encoding="utf-8")
        (folder / "lead.txt").write_text(f"{folder.name}\n", encoding="utf-8")
    new = [" lead.txt", "*.js", ":(top)app.js", "caf\u00e9\nnl.txt", "lead.txt"]
    for name in new:
        (web / name).write_text(f"new {name}\n", encoding="utf-8")
    _git(top, "mv", "comes.txt", "web/came.txt")
    _git(top, "mv", "web/leaves.txt", "left.txt")
    _git(top, "mv", "web/inside.txt", "web/still inside.txt")
    shutil.rmtree(web / "gone")
    outside = {path: path.read_bytes() for path in top.iterdir() if path.is_file()} | {
        web / "settings.local": b"web\n"
    }

    application, thread_id = _application(tmp_path, web)
    try:
        diffs = {diff.path: diff for diff in application.git.diff(thread_id)}
        assert {path: diff.status for path, diff in diffs.items()} == {
            "app.js": "modified",
            "came.txt": "added",
            "gone/deep.txt": "deleted",
            "leaves.txt": "deleted",
            "still inside.txt": "renamed",
            **dict.fromkeys(new, "untracked"),
        }
        assert diffs["still inside.txt"].original_path == "inside.txt"
        assert (diffs["app.js"].additions, diffs["app.js"].deletions) == (1, 9)
        assert diffs[" lead.txt"].hunks[0].lines[0].text == "new  lead.txt"
        assert application.files.read(thread_id, " lead.txt").content == (
            "new  lead.txt\n"
        )
        for path, diff in diffs.items():
            application.git.discard(thread_id, path, diff.revision)

        assert application.git.status(thread_id).entries == ()
        assert (web / "app.js").read_text(encoding="utf-8").startswith("web")
        assert (web / "gone" / "deep.txt").is_file()
        assert (web / "inside.txt").is_file() and (web / "leaves.txt").is_file()
        assert {path: path.read_bytes() for path in outside} == outside
    finally:
        application.close()


def test_discard_deletes_nothing_that_took_a_files_place(tmp_path: Path) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    (workspace / "folder").mkdir()
    for name in ("old.txt", "folder/deep.txt"):
        (workspace / name).write_text(f"{name}\n" * 9, encoding="utf-8")
    _git(workspace, "add", ".")
    _git(workspace, "commit", "-q", "-m", "more")
    # What stands under the old name of a renamed file, in the place of a deleted
    # file, and in that of a deleted folder is in no commit.
    _git(workspace, "mv", "old.txt", "renamed.txt")
    (workspace / "old.txt").write_text("mine\n", encoding="utf-8")
    (workspace / "tracked.txt").unlink()
    (workspace / "tracked.txt").mkdir()
    (workspace / "tracked.txt" / "note.txt").write_text("mine\n", encoding="utf-8")
    shutil.rmtree(workspace / "folder")
    (workspace / "folder").write_text("mine\n", encoding="utf-8")
    # Git tells a rename that is not staged in the other column of its status.
    (workspace / "secondary.txt").rename(workspace / "moved.txt")
    _git(workspace, "add", "-N", "moved.txt")
    application, thread_id = _application(tmp_path, workspace)
    try:
        diffs = {diff.path: diff for diff in application.git.diff(thread_id)}
        assert diffs["renamed.txt"].original_path == "old.txt"
        assert diffs["moved.txt"].original_path == "secondary.txt"
        assert "secondary.txt" not in diffs
        for name in ("renamed.txt", "tracked.txt", "folder/deep.txt"):
            with pytest.raises(ConflictError, match="something else is in its place"):
                application.git.discard(thread_id, name, diffs[name].revision)
        for name in ("old.txt", "tracked.txt/note.txt", "folder"):
            assert (workspace / name).read_text(encoding="utf-8") == "mine\n"

        for name in ("moved.txt", "old.txt", "renamed.txt"):
            application.git.discard(thread_id, name, diffs[name].revision)
        assert {path.name for path in workspace.iterdir()} == {
            *(".git", "folder", "old.txt", "secondary.txt", "tracked.txt")
        }
        assert (workspace / "old.txt").read_text(encoding="utf-8") == "old.txt\n" * 9
    finally:
        application.close()


@pytest.mark.parametrize("committed", [False, True])
def test_discard_takes_nothing_reached_through_a_link(
    tmp_path: Path, committed: bool
) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    if not committed:
        _git(workspace, "update-ref", "-d", "HEAD")
    (workspace / "src" / "sub").mkdir(parents=True)
    (workspace / "src" / "main.py").write_text("only copy\n", encoding="utf-8")
    (workspace / "src" / "sub" / "gone.py").write_text("x\n", encoding="utf-8")
    _git(workspace, "add", ".")
    if committed:
        _git(workspace, "commit", "-q", "-m", "one")
    (workspace / "src").rename(workspace / "lib")
    (workspace / "lib" / "sub" / "gone.py").unlink()
    (workspace / "src").symlink_to("lib")
    application, thread_id = _application(tmp_path, workspace)
    try:
        diffs = {diff.path: diff for diff in application.git.diff(thread_id)}
        for name in ("src/main.py", "src/sub/gone.py"):
            with contextlib.suppress(ConflictError):
                application.git.discard(thread_id, name, diffs[name].revision)
        assert (workspace / "src").is_symlink()
        assert (workspace / "lib" / "main.py").read_text() == "only copy\n"

        # The link is a change of its own.
        application.git.discard(thread_id, "src", diffs["src"].revision)
        assert not (workspace / "src").is_symlink()
        assert (workspace / "lib" / "main.py").read_text() == "only copy\n"
    finally:
        application.close()


def test_a_file_taken_out_of_git_but_kept_can_be_discarded(tmp_path: Path) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    kept = workspace / "tracked.txt"
    kept.write_text("mine\n", encoding="utf-8")
    _git(workspace, "rm", "-q", "--cached", "tracked.txt")
    application, thread_id = _application(tmp_path, workspace)
    try:
        diffs = {
            diff.status: diff
            for diff in application.git.diff(thread_id, path="tracked.txt")
        }
        assert set(diffs) == {"deleted", "untracked"}
        with pytest.raises(ConflictError, match="something else is in its place"):
            application.git.discard(thread_id, "tracked.txt", diffs["deleted"].revision)
        assert kept.read_text(encoding="utf-8") == "mine\n"

        for status in ("untracked", "deleted"):
            application.git.discard(thread_id, "tracked.txt", diffs[status].revision)
        assert kept.read_text(encoding="utf-8") == "one\ntwo\n"
        assert application.git.status(thread_id).entries == ()
    finally:
        application.close()


def test_a_change_too_large_to_show_is_listed_and_still_protected(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    (workspace / "huge.csv").write_bytes(b"0123456789abcde\n" * 300_000)
    _git(workspace, "add", ".")
    _git(workspace, "commit", "-q", "-m", "data")
    large = {
        "huge.csv": b"fedcba9876543210\n" * 300_000,  # a patch over the limit
        "huge.log": b"line\n" * 1_700_000,  # a file over the limit
        "line.txt": b"x" * 300_000,
        "lock.json": b"{}\n" * 4_500,
    }
    for name, content in large.items():
        (workspace / name).write_bytes(content)
    (workspace / "tracked.txt").write_text("changed\n", encoding="utf-8")
    (workspace / "z.txt").write_text("small\n", encoding="utf-8")
    application, thread_id = _application(tmp_path, workspace)
    try:
        diffs = {diff.path: diff for diff in application.git.diff(thread_id)}
        assert {path for path, diff in diffs.items() if diff.hunks} == {
            "tracked.txt",
            "z.txt",
        }
        assert {
            name: (diffs[name].binary, diffs[name].additions) for name in large
        } == {
            "huge.csv": (True, 0),
            "huge.log": (True, 0),
            "line.txt": (False, 1),
            "lock.json": (False, 4_500),
        }
        for name in large:
            with (workspace / name).open("r+b") as handle:
                handle.write(b"!")
            with pytest.raises(FileChangedError, match="since it was reviewed"):
                application.git.discard(thread_id, name, diffs[name].revision)
            seen = application.git.diff(thread_id, path=name)[0]
            application.git.discard(thread_id, name, seen.revision)
        assert (workspace / "huge.csv").read_bytes().startswith(b"0123")

        for number in range(600):
            (workspace / f"{number}.new").write_text("new\n", encoding="utf-8")
        assert len(application.git.status(thread_id).entries) == 500
        assert len(application.git.diff(thread_id)) == 500
    finally:
        application.close()


def test_a_folder_without_git_or_without_a_commit_is_told_plainly(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application, thread_id = _application(tmp_path, workspace)
    try:
        with pytest.raises(GitUnavailableError, match="^This folder is not managed"):
            application.git.status(thread_id)
        _git(workspace, "init", "-q")
        with pytest.raises(ConflictError, match="has no commit yet"):
            application.worktrees.create(thread_id)
    finally:
        application.close()


def test_worktree_lifecycle_requires_explicit_dirty_cleanup(tmp_path: Path) -> None:
    # A Mac app writes an accent as a letter and a mark; Git joins them.
    workspace = tmp_path / unicodedata.normalize("NFD", "Café") / "repository"
    workspace.parent.mkdir()
    _repository(workspace)
    application, thread_id = _application(tmp_path, workspace)
    try:
        created = application.worktrees.create(thread_id)
        worktree_path = Path(created.path)
        assert created.disposition == "created"
        assert worktree_path.is_dir()
        assert application.threads.read(thread_id).worktree_path == str(worktree_path)

        reclaimed = application.worktrees.create(thread_id)
        assert reclaimed.disposition == "reclaimed"
        (worktree_path / "tracked.txt").write_text("thread change\n", encoding="utf-8")
        kept = application.worktrees.remove(thread_id, disposition="keep")
        assert kept.disposition == "kept"
        assert kept.dirty is True
        with pytest.raises(ConflictError, match="uncommitted changes"):
            application.worktrees.remove(thread_id, disposition="clean")

        cleaned = application.worktrees.remove(
            thread_id, disposition="clean", force=True
        )
        assert cleaned.disposition == "cleaned"
        assert not worktree_path.exists()
        restored = application.threads.read(thread_id)
        assert restored.worktree_path is None
        assert restored.workspace_path == str(workspace)
        _git(workspace, "show-ref", "--verify", f"refs/heads/{created.branch}")
    finally:
        application.close()


def test_a_session_stays_in_its_worktree_through_every_read(tmp_path: Path) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    factory = PausedFactory()
    factory.release.set()
    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3", session_factory=factory
    )
    try:
        project = application.projects.add(
            str(workspace), trust_state=TrustState.TRUSTED
        )
        thread_id = application.threads.start(project.id, title="Isolated").id
        created = application.worktrees.create(thread_id)

        application.threads.list()
        # The CLI resumes a Session in the directory it was started in.
        application.threads.resume(thread_id, workspace_path=str(elsewhere))
        thread = application.threads.read(thread_id)
        assert thread.workspace_path == thread.worktree_path == created.path
        assert thread.project_id == project.id
        assert application.workspaces.resolve(thread_id).root == Path(created.path)

        application.turns.start(thread_id, prompt="work")
        assert factory.finished.wait(5)
        assert (Path(created.path) / "completed.txt").is_file()
        assert not (workspace / "completed.txt").exists()
    finally:
        application.close()


def test_removing_a_worktree_returns_a_session_resumed_in_it_to_the_project(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    application, thread_id = _application(tmp_path, workspace)
    try:
        created = application.worktrees.create(thread_id)
        project_id = application.threads.read(thread_id).project_id
        # The CLI was started in the Session's own folder.
        application.threads.resume(thread_id, workspace_path=created.path)
        application.threads.rename(thread_id, "Renamed meanwhile")
        application.worktrees.remove(thread_id, disposition="clean")

        thread = application.threads.read(thread_id)
        assert thread.workspace_path == str(workspace)
        assert (thread.project_id, thread.title) == (project_id, "Renamed meanwhile")
        assert application.workspaces.resolve(thread_id).root == workspace
    finally:
        application.close()


def _while_git_removes(monkeypatch, action) -> None:
    """Run ``action`` in place of Git's deletion of a worktree folder."""

    git = WorktreeService._git

    def patched(cwd, *arguments, **options):
        if arguments[:2] == ("worktree", "remove"):
            action(lambda: git(cwd, *arguments, **options))
        return git(cwd, *arguments, **options)

    monkeypatch.setattr(WorktreeService, "_git", staticmethod(patched))


def test_nothing_starts_in_a_worktree_that_is_being_deleted(
    tmp_path: Path, monkeypatch
) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    factory = PausedFactory()
    factory.release.set()
    application = DeepCodeApplication.open(
        tmp_path / "state.sqlite3", session_factory=factory
    )
    try:
        project = application.projects.add(
            str(workspace), trust_state=TrustState.TRUSTED
        )
        thread_id = application.threads.start(project.id, title="Isolated").id
        application.worktrees.create(thread_id)

        def meanwhile(_remove) -> None:
            with pytest.raises(ConflictError) as refused:
                application.terminals.create(thread_id, columns=80, rows=24)
            assert "being removed" in refused.value.user_message
            application.turns.start(thread_id, prompt="work")
            assert factory.finished.wait(5)

        _while_git_removes(monkeypatch, meanwhile)
        application.worktrees.remove(thread_id, disposition="clean", force=True)

        # The Turn worked where its files last, not in the folder on its way out.
        assert (workspace / "completed.txt").is_file()
        assert application.threads.read(thread_id).workspace_path == str(workspace)
    finally:
        application.close()


def test_a_worktree_something_works_in_is_not_removed(
    tmp_path: Path, monkeypatch
) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    (workspace / "tests").mkdir()
    (workspace / "tests" / "test_ok.py").write_text("def test_ok(): pass\n")
    application, thread_id = _application(tmp_path, workspace)
    try:
        folder = Path(application.worktrees.create(thread_id).path)

        def refused(target: str = thread_id) -> None:
            with pytest.raises(ConflictError, match="in use") as error:
                application.worktrees.remove(target, disposition="clean", force=True)
            assert "terminal, the CLI, a test run" in error.value.user_message

        # A terminal and the CLI hold the Session like this.
        with application.session_store.acquire_activity_lease(thread_id):
            refused()

        now = datetime.now(timezone.utc)
        turn = Turn(
            thread_id=thread_id,
            ordinal=1,
            prompt="verify",
            status=TurnStatus.COMPLETED,
            stop_reason="completed",
            started_at=now,
            completed_at=now,
        )
        with application.database.transaction() as connection:
            TurnRepository(connection).add(turn)
        verify = test_service.run_verification

        def verification(*args, **kwargs):
            refused()
            return verify(*args, **kwargs)

        monkeypatch.setattr(test_service, "run_verification", verification)
        assert application.tests.run(thread_id, turn.id, "pytest").exit_code == 0

        # A fork that is being filled from it needs it as well.
        copy = application.worktrees._copy_uncommitted

        def copying(source, target):
            assert source == folder
            refused()
            copy(source, target)

        monkeypatch.setattr(application.worktrees, "_copy_uncommitted", copying)
        fork = application.threads.fork(thread_id)
        forked = Path(application.worktrees.create(fork.id).path)
        assert (forked / "tests" / "test_ok.py").is_file()
    finally:
        application.close()


def test_a_failing_git_leaves_the_session_in_a_folder_that_is_there(
    tmp_path: Path, monkeypatch
) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    application, thread_id = _application(tmp_path, workspace)
    try:
        folder = Path(application.worktrees.create(thread_id).path)
        (folder / "unsaved.txt").write_text("work", encoding="utf-8")

        # Git refuses before it deletes anything: the Session stays.
        _git(workspace, "worktree", "lock", str(folder))
        with pytest.raises(GitUnavailableError, match="locked"):
            application.worktrees.remove(thread_id, disposition="clean", force=True)
        thread = application.threads.read(thread_id)
        assert thread.workspace_path == thread.worktree_path == str(folder)
        assert (folder / "unsaved.txt").is_file()
        _git(workspace, "worktree", "unlock", str(folder))

        # Git gives up half way: what is left is no folder to work in.
        def fails(remove) -> None:
            remove()
            folder.mkdir()
            (folder / "stuck.txt").write_text("in the way", encoding="utf-8")
            raise GitUnavailableError(
                "failed to delete: Permission denied", details={"exitCode": 255}
            )

        _while_git_removes(monkeypatch, fails)
        with pytest.raises(GitUnavailableError) as failed:
            application.worktrees.remove(thread_id, disposition="clean", force=True)
        assert str(folder) in failed.value.user_message
        thread = application.threads.read(thread_id)
        assert (thread.workspace_path, thread.worktree_path) == (str(workspace), None)
    finally:
        application.close()


def test_a_fork_starts_with_its_parents_uncommitted_files(tmp_path: Path) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    (workspace / ".gitignore").write_text("*.log\n", encoding="utf-8")
    (workspace / "folder").mkdir()
    (workspace / "folder" / "old.txt").write_text("old\n", encoding="utf-8")
    _git(workspace, "add", ".")
    _git(workspace, "commit", "-q", "-m", "more")
    (workspace / "tracked.txt").write_text("changed\n", encoding="utf-8")
    (workspace / "secondary.txt").unlink()
    shutil.rmtree(workspace / "folder")
    (workspace / "folder").write_text("a file now\n", encoding="utf-8")
    (workspace / "new dir").mkdir()
    (workspace / "new dir" / "caf\u00e9.txt").write_text("new\n", encoding="utf-8")
    (workspace / "link").symlink_to(tmp_path)
    (workspace / "debug.log").write_text("ignored\n", encoding="utf-8")
    _repository(workspace / "nested")
    application, thread_id = _application(tmp_path, workspace)
    try:
        first = application.threads.fork(thread_id)
        copy = Path(application.worktrees.create(first.id).path)
        assert (copy / "tracked.txt").read_text(encoding="utf-8") == "changed\n"
        assert not (copy / "secondary.txt").exists()
        assert (copy / "folder").read_text(encoding="utf-8") == "a file now\n"
        assert (copy / "new dir" / "caf\u00e9.txt").is_file()
        assert (copy / "link").is_symlink()
        assert not (copy / "debug.log").exists()
        assert not (copy / "nested").exists()

        # A fork of that fork continues from what it did, committed or not.
        _git(copy, "add", "tracked.txt")
        _git(copy, "commit", "-q", "-m", "in the fork")
        (copy / "later.txt").write_text("later\n", encoding="utf-8")
        second = application.threads.fork(first.id)
        again = Path(application.worktrees.create(second.id).path)
        assert _git(again, "log", "-1", "--format=%s").strip() == "in the fork"
        assert (again / "later.txt").is_file()
        assert not (workspace / "later.txt").exists()
    finally:
        application.close()


def test_a_worktree_that_cannot_be_filled_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    (workspace / "new.txt").write_text("new\n", encoding="utf-8")
    application, thread_id = _application(tmp_path, workspace)

    def full(*_args: object, **_kwargs: object) -> None:
        raise OSError("no space left on device")

    try:
        with monkeypatch.context() as patched:
            patched.setattr(shutil, "copy2", full)
            with pytest.raises(ConflictError, match="no space left"):
                application.worktrees.create(thread_id)
        assert application.threads.read(thread_id).worktree_path is None
        assert "deepcode/" not in _git(workspace, "branch", "--list")
        created = application.worktrees.create(thread_id)
        assert (Path(created.path) / "new.txt").is_file()
    finally:
        application.close()


@pytest.mark.skipif(not Path("/bin/sh").exists(), reason="hooks are shell scripts")
def test_worktree_and_discard_run_no_repository_hooks(tmp_path: Path) -> None:
    # The agent can write .git/hooks (outside a sandbox, or with no sandbox
    # backend); DeepCode's own git calls must not run what it planted there.
    workspace = tmp_path / "repository"
    _repository(workspace)
    ran = tmp_path / "ran"
    for name in ("post-checkout", "post-index-change", "reference-transaction"):
        hook = workspace / ".git" / "hooks" / name
        hook.write_text(f'#!/bin/sh\necho {name} >> "{ran}"\n', encoding="utf-8")
        hook.chmod(0o755)
    application, thread_id = _application(tmp_path, workspace)
    try:
        (workspace / "tracked.txt").write_text("changed\n", encoding="utf-8")
        diff = application.git.diff(thread_id, path="tracked.txt")[0]
        application.git.discard(thread_id, "tracked.txt", diff.revision)
        application.worktrees.create(thread_id)
        application.worktrees.remove(thread_id, disposition="clean", force=True)
    finally:
        application.close()

    assert not ran.exists(), ran.read_text(encoding="utf-8")


@pytest.mark.skipif(
    not Path("/bin/sh").exists(), reason="the programs are shell commands"
)
def test_changes_view_runs_no_program_the_repository_names(tmp_path: Path) -> None:
    # A repository the agent started in the sandbox carries a config it wrote,
    # and so may a repository nested in the workspace. Showing, diffing and
    # discarding changes runs git outside the sandbox.
    workspace = tmp_path / "repository"
    _repository(workspace)
    ran = tmp_path / "ran"
    (workspace / ".gitattributes").write_text("* filter=x diff=x\n", encoding="utf-8")
    nested = workspace / "vendor"
    nested.mkdir()
    _git(nested, "init", "-q")
    (nested / "lib.txt").write_text("one\n", encoding="utf-8")
    (nested / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
    _git(nested, "add", ".")
    _git(
        nested, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "lib"
    )
    _git(workspace, "add", ".gitattributes", "vendor")
    _git(workspace, "commit", "-q", "-m", "attributes and a nested repository")
    for repo in (workspace, nested):
        for key, name in (
            ("core.fsmonitor", "fsmonitor"),
            ("filter.x.clean", "clean"),
            ("filter.x.smudge", "smudge"),
            ("filter.x.process", "process"),
            ("diff.x.textconv", "textconv"),
        ):
            _git(repo, "config", key, f"sh -c 'echo {name} >> \"{ran}\"; cat'")
    (workspace / "tracked.txt").write_text("changed\n", encoding="utf-8")
    (nested / "lib.txt").write_text("two\n", encoding="utf-8")
    application, thread_id = _application(tmp_path, workspace)
    try:
        application.git.status(thread_id)
        diff = application.git.diff(thread_id, path="tracked.txt")[0]
        application.git.discard(thread_id, "tracked.txt", diff.revision)
    finally:
        application.close()

    assert not ran.exists(), ran.read_text(encoding="utf-8")


def test_changes_view_refuses_a_work_tree_moved_out_of_the_workspace(
    tmp_path: Path,
) -> None:
    # A repository the agent started in the sandbox can set core.worktree:
    # git would then show, restore and discard files wherever it points.
    workspace = tmp_path / "repository"
    _repository(workspace)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "tracked.txt").write_text("someone else's\n", encoding="utf-8")
    _git(workspace, "config", "core.worktree", str(elsewhere))
    application, thread_id = _application(tmp_path, workspace)
    try:
        with pytest.raises(GitUnavailableError, match="core.worktree"):
            application.git.status(thread_id)
        with pytest.raises(GitUnavailableError, match="core.worktree"):
            application.git.discard(thread_id, "tracked.txt", "any")
    finally:
        application.close()

    assert (elsewhere / "tracked.txt").read_text(encoding="utf-8") == (
        "someone else's\n"
    )


def test_worktree_recreates_a_missing_registered_path_only_with_its_manifest(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "repository"
    _repository(workspace)
    application, thread_id = _application(tmp_path, workspace)
    try:
        created = application.worktrees.create(thread_id)
        path = Path(created.path)
        manifest = path.parent / ".deepcode-manifests" / f"{thread_id}.json"
        assert manifest.is_file()

        shutil.rmtree(path)
        recreated = application.worktrees.create(thread_id)
        assert recreated.disposition == "created"
        assert path.is_dir()

        manifest.write_text("{}", encoding="utf-8")
        with pytest.raises(ConflictError, match="manifest does not match"):
            application.worktrees.remove(thread_id, disposition="clean")
        assert path.is_dir()
    finally:
        # Repair only the test-owned manifest so application cleanup can run safely.
        if "created" in locals() and Path(created.path).exists():
            manifest.unlink(missing_ok=True)
            _git(workspace, "worktree", "remove", "--force", created.path)
        application.close()


@pytest.mark.skipif(not Path("/bin/sh").exists(), reason="requires a Unix PTY")
@pytest.mark.usefixtures("plain_shell")
def test_terminal_is_thread_owned_and_emits_output_and_exit(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application, thread_id = _application(tmp_path, workspace)
    other = application.threads.start(
        application.threads.read(thread_id).project_id,
        title="Other",
    )
    messages: list[tuple[str, dict]] = []
    exited = threading.Event()

    def listener(method: str, payload: dict) -> None:
        messages.append((method, payload))
        if method == "terminal.exit":
            exited.set()

    token = application.terminals.subscribe(listener)
    try:
        terminal = application.terminals.create(thread_id, columns=80, rows=24)
        with pytest.raises(TerminalNotFoundError):
            application.terminals.write(other.id, terminal.id, "echo forbidden\n")
        application.terminals.write(
            thread_id, terminal.id, "printf 'P4_TERMINAL_OK\\n'; exit\n"
        )
        assert exited.wait(timeout=5)
        output = "".join(
            payload["data"]
            for method, payload in messages
            if method == "terminal.output"
        )
        assert "P4_TERMINAL_OK" in output
        assert application.terminals.active_for_thread(thread_id) is False
    finally:
        application.terminals.unsubscribe(token)
        application.close()


def test_allowlisted_test_run_creates_durable_test_result_item(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    tests_dir = workspace / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_ok.py").write_text(
        "def test_ok():\n    assert 6 * 7 == 42\n", encoding="utf-8"
    )
    application, thread_id = _application(tmp_path, workspace)
    now = datetime.now(timezone.utc)
    with application.database.transaction() as connection:
        turns = TurnRepository(connection)
        turn = Turn(
            thread_id=thread_id,
            ordinal=turns.next_ordinal(thread_id),
            prompt="verify",
            status=TurnStatus.COMPLETED,
            stop_reason="completed",
            started_at=now,
            completed_at=now,
        )
        turns.add(turn)
    try:
        commands = application.tests.discover(thread_id)
        assert [command.id for command in commands] == ["pytest"]
        result = application.tests.run(thread_id, turn.id, "pytest", timeout_seconds=30)
        assert result.exit_code == 0
        assert result.item.kind is ItemKind.TEST_RESULT
        assert result.item.status is ItemStatus.COMPLETED
        snapshot = application.turns.read(turn.id)
        assert snapshot.items[-1].id == result.item.id
        assert application.events.replay(thread_id)[-1].item_id == result.item.id
    finally:
        application.close()


def test_a_second_test_run_in_the_folder_waits_for_the_first(
    tmp_path: Path, monkeypatch
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "tests").mkdir()
    (workspace / "tests" / "test_ok.py").write_text(
        "def test_ok():\n    pass\n", encoding="utf-8"
    )
    application, thread_id = _application(tmp_path, workspace)
    now = datetime.now(timezone.utc)
    with application.database.transaction() as connection:
        turn = Turn(
            thread_id=thread_id,
            ordinal=TurnRepository(connection).next_ordinal(thread_id),
            prompt="verify",
            status=TurnStatus.COMPLETED,
            stop_reason="completed",
            started_at=now,
            completed_at=now,
        )
        TurnRepository(connection).add(turn)
    original = test_service.run_verification

    def overlapping(*args, **kwargs):
        with pytest.raises(ConflictError, match="already running"):
            application.tests.run(thread_id, turn.id, "pytest")
        return original(*args, **kwargs)

    monkeypatch.setattr(test_service, "run_verification", overlapping)
    try:
        for _ in range(2):  # the folder is free again after a run
            assert application.tests.run(thread_id, turn.id, "pytest").exit_code == 0
    finally:
        application.close()


def test_test_discovery_requires_a_real_npm_script_and_bounds_failure_output(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "package.json").write_text('{"scripts": {}}', encoding="utf-8")
    tests_dir = workspace / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_noisy.py").write_text(
        "def test_noisy():\n    print('x' * 100000)\n    assert False\n",
        encoding="utf-8",
    )
    application, thread_id = _application(tmp_path, workspace)
    now = datetime.now(timezone.utc)
    with application.database.transaction() as connection:
        turns = TurnRepository(connection)
        turn = Turn(
            thread_id=thread_id,
            ordinal=turns.next_ordinal(thread_id),
            prompt="verify noisy output",
            status=TurnStatus.COMPLETED,
            stop_reason="completed",
            started_at=now,
            completed_at=now,
        )
        turns.add(turn)
    try:
        assert [command.id for command in application.tests.discover(thread_id)] == [
            "pytest"
        ]
        result = application.tests.run(thread_id, turn.id, "pytest", timeout_seconds=30)
        assert result.item.status is ItemStatus.FAILED
        assert result.output_truncated is True
        assert len(result.stdout.encode("utf-8")) <= 64 * 1024

        (workspace / "package.json").write_text(
            '{"scripts": {"test": "node --test"}}', encoding="utf-8"
        )
        assert [command.id for command in application.tests.discover(thread_id)] == [
            "pytest",
            "npm-test",
        ]
    finally:
        application.close()
