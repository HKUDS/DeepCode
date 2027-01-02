"""Explicit Git worktree lifecycle owned by durable Threads."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unicodedata
from contextlib import nullcontext
from dataclasses import dataclass, replace
from pathlib import Path

from core.application.errors import (
    ApplicationError,
    ConflictError,
    GitUnavailableError,
    InvalidArgumentError,
    ProjectNotFoundError,
    ProjectNotTrustedError,
    ThreadNotFoundError,
)
from core.application.event_service import EventBroker
from core.application.git_service import GitService
from core.application.session_deletion_service import SESSION_IN_USE_MESSAGE
from core.application.views import thread_view
from core.domain.common import utc_now
from core.domain.project import Project, TrustState
from core.domain.thread import Thread
from core.persistence.database import Database
from core.persistence.event_repository import EventRepository
from core.persistence.execution_repository import TurnRepository
from core.persistence.project_repository import ProjectRepository
from core.persistence.thread_repository import ThreadRepository
from core.safe_git import safe_git_options
from core.sessions import SessionStore


MANIFEST_VERSION = 1

# What `git worktree remove` exits with when it refused before deleting anything.
_GIT_REFUSED = 128
# A folder with many files takes long; shorter than the 330s its request may take.
_REMOVE_TIMEOUT = 300


@dataclass(frozen=True, slots=True)
class WorktreeResult:
    thread: Thread
    path: str
    branch: str
    disposition: str
    dirty: bool


class WorktreeService:
    def __init__(
        self,
        database: Database,
        broker: EventBroker,
        git: GitService,
        sessions: SessionStore,
    ) -> None:
        self.database = database
        self.broker = broker
        self.git = git
        self.sessions = sessions

    def create(self, thread_id: str) -> WorktreeResult:
        activity = self.sessions.acquire_activity_lease(thread_id)
        if activity is None:
            raise ThreadNotFoundError(f"thread not found: {thread_id}")
        with activity, self._parent_activity(thread_id):
            return self._create(thread_id)

    def _parent_activity(self, thread_id: str):
        """Keeps the worktree a fork is copied from in place meanwhile."""
        session = self.sessions.get_session(thread_id)
        parent = (session.metadata or {}).get("branched_from") if session else None
        lease = self.sessions.acquire_activity_lease(str(parent)) if parent else None
        return lease or nullcontext()

    def _create(self, thread_id: str) -> WorktreeResult:
        thread, project = self._load(thread_id)
        base = self._repository(project)
        source = self._source(thread, base)
        head = self._git(
            source, "rev-parse", "--verify", "--quiet", "HEAD", check=False
        ).stdout.strip()
        if not head:
            raise ConflictError(
                "This repository has no commit yet. Make a first commit, then try again."
            )
        branch = f"deepcode/{thread_id}"
        worktrees_root = base.parent / f".{base.name}.deepcode-worktrees"
        expected_path = (worktrees_root / thread_id).resolve(strict=False)
        path = (
            Path(thread.worktree_path).resolve(strict=False)
            if thread.worktree_path is not None
            else expected_path
        )
        if path != expected_path:
            raise ConflictError("stored worktree path is outside the managed location")
        registrations = self._registered_worktrees(base)
        registered_path = self._spelled(path)
        registered = registered_path in registrations
        registered_branch = registrations.get(registered_path)
        manifest = self._manifest_path(base, thread_id)

        if path.is_dir() and (path / ".git").exists():
            self._require_manifest(manifest, thread, base, path, branch)
            if registered_branch != f"refs/heads/{branch}":
                raise ConflictError(
                    "worktree path is not registered to this Thread branch",
                    details={"path": str(path), "branch": registered_branch},
                )
            actual_branch = self._branch_at(path)
            if actual_branch != branch:
                raise ConflictError(
                    "worktree branch does not match its owning Thread",
                    details={"expected": branch, "actual": actual_branch},
                )
            updated = self._set_worktree(thread_id, project, path, require_idle=False)
            return WorktreeResult(
                updated, str(path), branch, "reclaimed", self._dirty(path)
            )

        with self.database.read() as connection:
            self._require_idle(connection, thread_id)
        if path.exists():
            raise ConflictError(
                "worktree path already exists and is not owned by this Thread",
                details={"path": str(path)},
            )
        if manifest.exists():
            self._require_manifest(manifest, thread, base, path, branch)

        if registered:
            if registered_branch != f"refs/heads/{branch}":
                raise ConflictError(
                    "managed worktree registration belongs to another branch",
                    details={"path": str(path), "branch": registered_branch},
                )
            self._git(base, "worktree", "prune", "--expire", "now")

        worktrees_root.mkdir(parents=True, exist_ok=True)
        branch_tip = self._git(
            base,
            "rev-parse",
            "--verify",
            "--quiet",
            f"refs/heads/{branch}",
            check=False,
        ).stdout.strip()
        if branch_tip:
            self._git(base, "worktree", "add", str(path), branch)
        else:
            self._git(base, "worktree", "add", "-b", branch, str(path), head)
        try:
            # A worktree that was lost had its own state, and so has a branch
            # with commits of its own: the source's changes are not for them.
            if thread.worktree_path is None and branch_tip in ("", head):
                self._copy_uncommitted(source, path)
            self._write_manifest(manifest, thread, base, path, branch)
            # Checking out and copying took a while: a Turn may have started.
            updated = self._set_worktree(thread_id, project, path)
        except (OSError, ApplicationError) as exc:
            self._git(base, "worktree", "remove", "--force", str(path), check=False)
            if not branch_tip:
                self._git(base, "branch", "-D", branch, check=False)
            manifest.unlink(missing_ok=True)
            if isinstance(exc, ApplicationError):
                raise
            raise ConflictError(f"worktree could not be set up: {exc}") from exc
        return WorktreeResult(updated, str(path), branch, "created", self._dirty(path))

    def remove(
        self,
        thread_id: str,
        *,
        disposition: str,
        force: bool = False,
        delete_branch: bool = False,
    ) -> WorktreeResult:
        if disposition not in {"keep", "clean"}:
            raise ConflictError("disposition must be keep or clean")
        if disposition == "keep":
            return self.remove_leased(thread_id, disposition=disposition)
        # Nothing that holds the Session (a terminal, the CLI, a test run) works
        # in the folder now, and none of them starts in it until this is over.
        lease = self.sessions.acquire_deletion_lease(thread_id)
        if lease is None:
            raise ConflictError(
                "worktree is in use",
                user_message=SESSION_IN_USE_MESSAGE,
                details={"threadId": thread_id},
            )
        with lease:
            return self.remove_leased(
                thread_id,
                disposition=disposition,
                force=force,
                delete_branch=delete_branch,
            )

    def remove_leased(
        self,
        thread_id: str,
        *,
        disposition: str,
        force: bool = False,
        delete_branch: bool = False,
    ) -> WorktreeResult:
        """``remove`` for a caller that holds the Session's deletion lease."""
        thread, project = self._load(thread_id)
        if thread.worktree_path is None:
            raise ConflictError("thread does not own a worktree")
        path = Path(thread.worktree_path).resolve(strict=False)
        root = Path(project.canonical_path)
        if disposition == "clean" and (
            not (root / ".git").exists()
            or (
                path.exists()
                and self._spelled(path) not in self._registered_worktrees(root)
            )
        ):
            return self._remove_without_repository(thread, project, path, force=force)
        base = self._repository(project)
        expected_path = (
            base.parent / f".{base.name}.deepcode-worktrees" / thread_id
        ).resolve(strict=False)
        if path != expected_path:
            raise ConflictError("stored worktree path is outside the managed location")
        expected_branch = f"deepcode/{thread_id}"
        manifest = self._manifest_path(base, thread_id)
        if not path.exists():
            if disposition == "keep":
                raise ConflictError("owned worktree no longer exists")
            updated = self._set_worktree(thread_id, project, None)
            self._git(base, "worktree", "prune", "--expire", "now")
            self._remove_manifest_if_owned(
                manifest, thread, base, path, expected_branch
            )
            if delete_branch:
                delete_flag = "-D" if force else "-d"
                self._git(base, "branch", delete_flag, expected_branch)
            return WorktreeResult(
                updated,
                str(path),
                expected_branch,
                "cleaned",
                False,
            )
        if not (path / ".git").exists():
            raise ConflictError("owned worktree path is not a Git worktree")
        self._require_manifest(manifest, thread, base, path, expected_branch)
        branch = self._branch_at(path)
        if branch != expected_branch:
            raise ConflictError(
                "worktree branch does not match its owning Thread",
                details={"expected": expected_branch, "actual": branch},
            )
        dirty = self._dirty(path)
        if disposition == "keep":
            return WorktreeResult(thread, str(path), branch, "kept", dirty)
        if dirty and not force:
            raise ConflictError(
                "worktree has uncommitted changes; force must be explicit",
                details={"path": str(path), "dirty": True},
            )
        arguments = ["worktree", "remove"]
        if force:
            arguments.append("--force")
        arguments.append(str(path))
        # The Session leaves the folder first: a Turn sent while Git deletes it
        # runs in the project folder.
        updated = self._set_worktree(thread_id, project, None)
        try:
            self._git(base, *arguments, timeout=_REMOVE_TIMEOUT)
        except GitUnavailableError as exc:
            if exc.details.get("exitCode") == _GIT_REFUSED:
                self._set_worktree(thread_id, project, path, require_idle=False)
                raise
            raise GitUnavailableError(
                str(exc),
                user_message=(
                    "This Session works in the project folder again, but its own "
                    "folder could not be deleted completely. Delete what is left "
                    f"of it yourself: {path}"
                ),
                details={**exc.details, "path": str(path)},
            ) from exc
        manifest.unlink(missing_ok=True)
        if delete_branch:
            delete_flag = "-D" if force else "-d"
            self._git(base, "branch", delete_flag, branch)
        return WorktreeResult(updated, str(path), branch, "cleaned", dirty)

    def _remove_without_repository(
        self, thread: Thread, project: Project, path: Path, *, force: bool
    ) -> WorktreeResult:
        """Take a Session out of a worktree whose repository was moved or deleted.

        Its files go only with ``force``, for Git cannot tell any more what in
        them is not committed, and only where the manifest shows that they are
        this Session's.
        """
        branch = f"deepcode/{thread.id}"
        exists = path.exists()
        if exists and not force:
            raise InvalidArgumentError(
                f"repository of the worktree is gone: {project.canonical_path}",
                user_message=(
                    "The Git repository of this Session's own folder was moved or "
                    "deleted, so DeepCode cannot tell what in the folder was not "
                    f"committed. Put it back first: {project.canonical_path}"
                ),
            )
        updated = self._set_worktree(thread.id, project, None)
        base = Path(project.canonical_path)
        manifest = self._manifest_path(base, thread.id)
        try:
            self._require_manifest(manifest, thread, base, path, branch)
        except ConflictError:
            pass
        else:
            shutil.rmtree(path, ignore_errors=True)
            manifest.unlink(missing_ok=True)
        return WorktreeResult(updated, str(path), branch, "cleaned", exists)

    def _source(self, thread: Thread, base: Path) -> Path:
        """The folder whose state a new worktree starts from.

        A fork nothing was said in yet still tells its parent's story, so it
        starts from the parent's own worktree where the parent has one.
        """
        session = self.sessions.get_session(thread.id)
        metadata = (session.metadata or {}) if session is not None else {}
        if session is not None and metadata.get("branched_at_message") == len(
            session.messages
        ):
            with self.database.read() as connection:
                parent = ThreadRepository(connection).get(
                    str(metadata.get("branched_from"))
                )
            if (
                parent is not None
                and parent.project_id == thread.project_id
                and parent.worktree_path is not None
                and (Path(parent.worktree_path) / ".git").exists()
            ):
                return Path(parent.worktree_path)
        return base

    def _copy_uncommitted(self, source: Path, target: Path) -> None:
        """Bring over what is changed or new in ``source`` but not committed.

        Ignored files stay behind, and so do repositories nested in it.
        """
        names = self.git.uncommitted_paths(source)
        for name in names:
            stale = target / name
            if stale.is_symlink() or stale.is_file():
                stale.unlink()
        for name in names:
            origin, copy = source / name, target / name
            if origin.is_symlink() or origin.is_file():
                if copy.is_dir():  # emptied above: this folder became a file
                    shutil.rmtree(copy)
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(origin, copy, follow_symlinks=False)

    @staticmethod
    def _manifest_path(base: Path, thread_id: str) -> Path:
        return (
            base.parent
            / f".{base.name}.deepcode-worktrees"
            / ".deepcode-manifests"
            / f"{thread_id}.json"
        )

    @staticmethod
    def _manifest_payload(
        thread: Thread, base: Path, path: Path, branch: str
    ) -> dict[str, object]:
        return {
            "version": MANIFEST_VERSION,
            "threadId": thread.id,
            "projectId": thread.project_id,
            "repositoryRoot": str(base.resolve(strict=False)),
            "worktreePath": str(path.resolve(strict=False)),
            "branch": branch,
        }

    @classmethod
    def _require_manifest(
        cls,
        manifest: Path,
        thread: Thread,
        base: Path,
        path: Path,
        branch: str,
    ) -> None:
        try:
            payload = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ConflictError(
                "worktree ownership manifest is missing or invalid",
                details={"manifest": str(manifest)},
            ) from exc
        if payload != cls._manifest_payload(thread, base, path, branch):
            raise ConflictError(
                "worktree ownership manifest does not match this Thread",
                details={"manifest": str(manifest)},
            )

    @classmethod
    def _write_manifest(
        cls,
        manifest: Path,
        thread: Thread,
        base: Path,
        path: Path,
        branch: str,
    ) -> None:
        manifest.parent.mkdir(parents=True, exist_ok=True)
        temporary_name: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=manifest.parent,
                prefix=".manifest-",
                delete=False,
            ) as temporary:
                temporary_name = temporary.name
                json.dump(
                    cls._manifest_payload(thread, base, path, branch),
                    temporary,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_name, manifest)
        finally:
            if temporary_name is not None and Path(temporary_name).exists():
                Path(temporary_name).unlink()

    @classmethod
    def _remove_manifest_if_owned(
        cls,
        manifest: Path,
        thread: Thread,
        base: Path,
        path: Path,
        branch: str,
    ) -> None:
        if not manifest.exists():
            return
        cls._require_manifest(manifest, thread, base, path, branch)
        manifest.unlink()

    def _set_worktree(
        self,
        thread_id: str,
        project: Project,
        path: Path | None,
        *,
        require_idle: bool = True,
    ) -> Thread:
        """Move the Session into its worktree, or (``None``) the project folder.

        The check and the change are one transaction, so that no Turn starts in
        between, and the row is read in it: the Session may have been renamed
        while Git was at work.
        """
        worktree = str(path) if path is not None else None
        with self.database.transaction() as connection:
            threads = ThreadRepository(connection)
            thread = threads.get(thread_id)
            if thread is None:
                raise ThreadNotFoundError(f"thread not found: {thread_id}")
            if require_idle:
                self._require_idle(connection, thread_id)
            updated = replace(
                thread,
                workspace_path=worktree or project.canonical_path,
                worktree_path=worktree,
                updated_at=utc_now(),
            )
            threads.update(updated)
            event = EventRepository(connection).append(
                thread_id=thread_id,
                type=(
                    "thread.worktree_removed"
                    if worktree is None
                    else "thread.worktree_created"
                ),
                payload={"thread": thread_view(updated)},
            )
        self.broker.publish(event)
        return updated

    def _repository(self, project: Project) -> Path:
        """The project folder, which has to be the root of a Git repository."""
        try:
            project_root = Path(project.canonical_path).resolve(strict=True)
        except OSError as exc:
            raise InvalidArgumentError(
                f"project folder does not exist: {project.canonical_path}"
            ) from exc
        base = self.git.repository_root(project_root)
        if base != project_root:
            raise ConflictError(
                "worktree isolation requires the opened Project to be the Git root",
                details={"projectPath": str(project_root), "gitRoot": str(base)},
            )
        return base

    def _load(self, thread_id: str) -> tuple[Thread, Project]:
        with self.database.read() as connection:
            thread = ThreadRepository(connection).get(thread_id)
            if thread is None:
                raise ThreadNotFoundError(f"thread not found: {thread_id}")
            project = ProjectRepository(connection).get(thread.project_id)
        if project is None:
            raise ProjectNotFoundError(f"project not found: {thread.project_id}")
        if project.trust_state is not TrustState.TRUSTED:
            raise ProjectNotTrustedError("project must be trusted for worktree changes")
        return thread, project

    @staticmethod
    def _require_idle(connection: sqlite3.Connection, thread_id: str) -> None:
        if TurnRepository(connection).active_for_thread(thread_id) is not None:
            raise ConflictError("cannot change worktree while a Turn is active")

    @staticmethod
    def _spelled(path: Path) -> str:
        """One spelling per folder: a Mac splits an accent from its letter in
        a path, and Git joins them again."""
        return unicodedata.normalize("NFC", str(path.resolve(strict=False)))

    @staticmethod
    def _registered_worktrees(base: Path) -> dict[str, str | None]:
        completed = WorktreeService._git(base, "worktree", "list", "--porcelain")
        registrations: dict[str, str | None] = {}
        current: str | None = None
        for line in completed.stdout.splitlines():
            if line.startswith("worktree "):
                current = WorktreeService._spelled(Path(line.removeprefix("worktree ")))
                registrations[current] = None
            elif line.startswith("branch ") and current is not None:
                registrations[current] = line.removeprefix("branch ")
        return registrations

    @staticmethod
    def _branch_at(path: Path) -> str:
        completed = WorktreeService._git(path, "branch", "--show-current")
        branch = completed.stdout.strip()
        if not branch:
            raise ConflictError(
                "worktree is detached and cannot be managed as a Thread"
            )
        return branch

    @staticmethod
    def _dirty(path: Path) -> bool:
        return bool(WorktreeService._git(path, "status", "--porcelain").stdout.strip())

    @staticmethod
    def _git(
        cwd: Path, *arguments: str, check: bool = True, timeout: float = 60
    ) -> subprocess.CompletedProcess[str]:
        try:
            completed = subprocess.run(
                ["git", *safe_git_options(cwd, writes=True), *arguments],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=timeout,
                env={**os.environ, "LC_ALL": "C"},
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GitUnavailableError(f"Git worktree command failed: {exc}") from exc
        if check and completed.returncode != 0:
            raise GitUnavailableError(
                completed.stderr.strip()
                or completed.stdout.strip()
                or f"git {arguments[0]} failed",
                details={"exitCode": completed.returncode},
            )
        return completed
