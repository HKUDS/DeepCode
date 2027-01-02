"""Project use cases and filesystem trust-boundary checks."""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from core.application.errors import (
    ConflictError,
    InvalidArgumentError,
    ProjectNotFoundError,
    ProjectNotTrustedError,
)
from core.domain.automation import AutomationScheduleKind, AutomationStatus
from core.domain.common import JsonObject, utc_now
from core.domain.project import Project, TrustState
from core.domain.thread import ThreadStatus
from core.harness.hooks.trust import ProjectHookApproval, declaration_digest
from core.mcp.resolver import project_server_digests
from core.persistence.automation_repository import AutomationRepository
from core.persistence.database import Database
from core.persistence.errors import PersistenceConflictError
from core.persistence.project_repository import ProjectRepository
from core.persistence.thread_repository import ThreadRepository

logger = logging.getLogger(__name__)

# A folder with more subfolders than this is listed only in part.
DIRECTORY_LIST_LIMIT = 1000

# Project.settings key holding the digest of the project hook declarations the
# user approved (see core.harness.hooks.trust). Only this service writes it.
HOOKS_DIGEST_SETTING = "approvedHooksDigest"
# The same for its MCP servers: one digest for each server the user allowed.
MCP_SERVERS_SETTING = "approvedMcpServers"


def approved_hooks_digest(project: Project) -> str | None:
    """The stored approved project hook digest, if one was recorded."""
    value = project.settings.get(HOOKS_DIGEST_SETTING)
    return value if isinstance(value, str) and value else None


def approved_mcp_servers(project: Project) -> tuple[str, ...] | None:
    """The digests of the project's MCP servers the user allowed, if recorded."""
    value = project.settings.get(MCP_SERVERS_SETTING)
    return tuple(map(str, value)) if isinstance(value, (list, tuple)) else None


def _declared_now(path: str) -> JsonObject:
    """What trusting a folder approves: the hooks and MCP servers it declares at
    that moment, not those of a folder above it."""
    return {
        HOOKS_DIGEST_SETTING: declaration_digest(path),
        MCP_SERVERS_SETTING: list(project_server_digests(path, own_only=True)),
    }


@dataclass(frozen=True, slots=True)
class DirectoryListing:
    """The subfolders of one folder on the machine running the service."""

    path: str
    parent: str | None
    home: str
    folders: tuple[str, ...]
    truncated: bool


class ProjectService:
    def __init__(self, database: Database) -> None:
        self.database = database
        self._listeners: dict[str, Callable[[], None]] = {}

    def subscribe_changes(self, listener: Callable[[], None]) -> str:
        """Hear about every Project added, updated or removed through here."""
        token = uuid.uuid4().hex
        self._listeners[token] = listener
        return token

    def unsubscribe_changes(self, token: str) -> None:
        self._listeners.pop(token, None)

    def publish_change(self) -> None:
        for listener in tuple(self._listeners.values()):
            try:
                listener()
            except Exception:  # noqa: BLE001 - event listener boundary
                logger.exception("Project change listener failed")

    def add(
        self,
        path: str,
        *,
        display_name: str | None = None,
        trust_state: TrustState = TrustState.UNTRUSTED,
    ) -> Project:
        canonical = self._canonical_directory(path)
        name = (display_name or canonical.name).strip()
        if not name:
            raise InvalidArgumentError("project display name must not be empty")
        now = utc_now()
        project = Project(
            canonical_path=str(canonical),
            display_name=name,
            trust_state=trust_state,
            settings=(
                _declared_now(str(canonical))
                if trust_state is TrustState.TRUSTED
                else {}
            ),
            created_at=now,
            updated_at=now,
            last_opened_at=now,
        )
        try:
            with self.database.transaction() as connection:
                repository = ProjectRepository(connection)
                existing = repository.get_by_path(project.canonical_path)
                if existing is not None:
                    opened = replace(existing, last_opened_at=now, updated_at=now)
                    repository.update(opened)
                    repository.set_hidden(existing.id, False)
                    project = opened
                else:
                    repository.add(project)
        except PersistenceConflictError as exc:
            raise InvalidArgumentError("project could not be added") from exc
        self.publish_change()
        return project

    def read(self, project_id: str) -> Project:
        with self.database.read() as connection:
            project = ProjectRepository(connection).get(project_id)
        if project is None:
            raise ProjectNotFoundError(f"project not found: {project_id}")
        return project

    def list(self, *, limit: int = 100, offset: int = 0) -> list[Project]:
        self._validate_page(limit, offset)
        with self.database.read() as connection:
            return ProjectRepository(connection).list_visible(
                limit=limit, offset=offset
            )

    def update(
        self,
        project_id: str,
        *,
        display_name: str | None = None,
        trust_state: TrustState | None = None,
        settings: JsonObject | None = None,
    ) -> Project:
        with self.database.transaction() as connection:
            repository = ProjectRepository(connection)
            current = repository.get(project_id)
            if current is None:
                raise ProjectNotFoundError(f"project not found: {project_id}")
            name = (
                current.display_name if display_name is None else display_name.strip()
            )
            if not name:
                raise InvalidArgumentError("project display name must not be empty")
            next_trust = trust_state or current.trust_state
            next_settings = dict(current.settings if settings is None else settings)
            # What the user approved is not a client setting: a settings
            # update keeps what is stored and cannot set its own.
            approved = {
                key: current.settings[key]
                for key in (HOOKS_DIGEST_SETTING, MCP_SERVERS_SETTING)
                if key in current.settings
            }
            if (
                next_trust is TrustState.TRUSTED
                and current.trust_state is not TrustState.TRUSTED
            ):
                approved = _declared_now(current.canonical_path)
            for key in (HOOKS_DIGEST_SETTING, MCP_SERVERS_SETTING):
                next_settings.pop(key, None)
            next_settings.update(approved)
            updated = replace(
                current,
                display_name=name,
                trust_state=next_trust,
                settings=next_settings,
                updated_at=utc_now(),
            )
            repository.update(updated)
        self.publish_change()
        return updated

    def approve_hooks(self, project_id: str, digest: str) -> Project:
        """Approve the project hook declarations whose digest is ``digest``.

        ``digest`` is the one the user reviewed in the hooks list. If the
        declarations changed since, approving would run hooks nobody saw, so
        the call is refused and the list has to be read again. An untrusted
        project is refused too: its hooks cannot run until it is trusted, and
        trusting it approves the hooks it declares then.
        """
        with self.database.transaction() as connection:
            repository = ProjectRepository(connection)
            current = repository.get(project_id)
            if current is None:
                raise ProjectNotFoundError(f"project not found: {project_id}")
            if current.trust_state is not TrustState.TRUSTED:
                raise ProjectNotTrustedError(
                    "project must be trusted before its hooks can be approved",
                    user_message=(
                        "This project is not trusted, so its hooks cannot "
                        "run. Trust the project first; trusting it approves "
                        "the hooks it declares at that moment."
                    ),
                    details={"projectId": project_id},
                )
            actual = declaration_digest(current.canonical_path)
            if digest != actual:
                raise ConflictError(
                    "project hook declarations changed since they were listed",
                    user_message=(
                        "This project's hooks changed since the list was "
                        "loaded. Reload the hooks list, review them, and "
                        "approve again."
                    ),
                    details={"projectId": project_id, "digest": actual},
                )
            updated = replace(
                current,
                settings={**current.settings, HOOKS_DIGEST_SETTING: actual},
                updated_at=utc_now(),
            )
            repository.update(updated)
        return updated

    def allow_mcp_server(
        self, project_id: str, *, digest: str | None, instead_of: str | None
    ) -> None:
        """Record what the user just made of one of the project's MCP servers."""
        self.hook_approval(project_id)  # adopts the others first, where it must
        with self.database.transaction() as connection:
            repository = ProjectRepository(connection)
            current = repository.get(project_id)
            if current is None:
                raise ProjectNotFoundError(f"project not found: {project_id}")
            allowed = set(approved_mcp_servers(current) or ()) - {instead_of}
            if digest is not None:
                allowed.add(digest)
            repository.update(
                replace(
                    current,
                    settings={**current.settings, MCP_SERVERS_SETTING: sorted(allowed)},
                    updated_at=utc_now(),
                )
            )

    def hook_approval(self, project_id: str) -> ProjectHookApproval:
        """The project hook and MCP server approval a Turn's agent runs under.

        A trusted Project with no stored digest adopts the hooks it declares
        now, once. Projects trusted before hook approval existed have no
        stored digest, and their hooks ran on every Turn; skipping them after
        an upgrade would break those users for no new protection, since
        nothing changed. A Project trusted since then got its digest when it
        was trusted (see :meth:`update`). Either way the recorded digest then
        stands: a later change to the declarations skips the project's hooks
        until the user approves the new ones. MCP servers are adopted likewise.
        """
        project = self.read(project_id)
        stored = approved_hooks_digest(project)
        servers = approved_mcp_servers(project)
        if (
            stored is not None and servers is not None
        ) or project.trust_state is not TrustState.TRUSTED:
            return ProjectHookApproval(stored, servers or ())
        with self.database.transaction() as connection:
            repository = ProjectRepository(connection)
            current = repository.get(project_id)
            if current is None:
                raise ProjectNotFoundError(f"project not found: {project_id}")
            stored = approved_hooks_digest(current)
            servers = approved_mcp_servers(current)
            if current.trust_state is TrustState.TRUSTED:
                if stored is None:
                    stored = declaration_digest(current.canonical_path)
                if servers is None:
                    servers = project_server_digests(current.canonical_path)
                repository.update(
                    replace(
                        current,
                        settings={
                            **current.settings,
                            HOOKS_DIGEST_SETTING: stored,
                            MCP_SERVERS_SETTING: list(servers),
                        },
                        updated_at=utc_now(),
                    )
                )
        return ProjectHookApproval(stored, servers or ())

    def remove(self, project_id: str) -> bool:
        """Take a project off the list until its folder is opened again.

        Nothing is deleted: its Sessions, trust and automations stay stored.
        Work nobody can see any more must not go on, so a project with a
        running Session or a scheduled automation is refused.
        """
        with self.database.transaction() as connection:
            repository = ProjectRepository(connection)
            if repository.get(project_id) is None:
                raise ProjectNotFoundError(f"project not found: {project_id}")
            if any(
                thread.status in (ThreadStatus.RUNNING, ThreadStatus.WAITING)
                for thread in ThreadRepository(connection).list_for_project(
                    project_id, limit=100_000
                )
            ):
                raise ConflictError(
                    "project has a running Session",
                    user_message=(
                        "A Session in this project is still at work. Stop it "
                        "first, then remove the project from the list."
                    ),
                    details={"projectId": project_id},
                )
            if any(
                automation.status is AutomationStatus.ENABLED
                and automation.schedule_kind is AutomationScheduleKind.INTERVAL
                for automation in AutomationRepository(connection).list(
                    project_id=project_id, limit=100_000
                )
            ):
                raise ConflictError(
                    "project has a scheduled automation",
                    user_message=(
                        "An automation in this project still runs on a "
                        "schedule. Pause it first, then remove the project "
                        "from the list."
                    ),
                    details={"projectId": project_id},
                )
            repository.set_hidden(project_id, True)
        self.publish_change()
        return True

    @staticmethod
    def list_directories(path: str | None = None) -> DirectoryListing:
        """List the visible subfolders of ``path`` (the home folder by default).

        This lets a client that cannot show a native folder picker, such as
        the Web client, browse the service machine for a project folder. Only
        folder names are returned, never file names or contents.
        """
        home = Path.home()
        raw = (path or "").strip()
        candidate = Path(raw).expanduser() if raw else home
        if not candidate.is_absolute():
            raise InvalidArgumentError(f"folder path must be absolute: {raw}")
        try:
            folder = candidate.resolve(strict=True)
        except OSError as exc:
            raise InvalidArgumentError(f"folder does not exist: {raw}") from exc
        if not folder.is_dir():
            raise InvalidArgumentError(f"not a folder: {raw}")
        names: list[str] = []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.name.startswith("."):
                        continue
                    try:
                        if entry.is_dir():
                            names.append(entry.name)
                    except OSError:
                        continue
        except OSError as exc:
            raise InvalidArgumentError(f"folder cannot be read: {folder}") from exc
        names.sort(key=str.casefold)
        parent = folder.parent
        return DirectoryListing(
            path=str(folder),
            parent=None if parent == folder else str(parent),
            home=str(home),
            folders=tuple(names[:DIRECTORY_LIST_LIMIT]),
            truncated=len(names) > DIRECTORY_LIST_LIMIT,
        )

    @staticmethod
    def _canonical_directory(path: str) -> Path:
        if not path.strip():
            raise InvalidArgumentError("project path must not be empty")
        candidate = Path(path).expanduser()
        try:
            canonical = candidate.resolve(strict=True)
        except OSError as exc:
            raise InvalidArgumentError(f"project path does not exist: {path}") from exc
        if not canonical.is_dir():
            raise InvalidArgumentError(f"project path is not a directory: {path}")
        return canonical

    @staticmethod
    def _validate_page(limit: int, offset: int) -> None:
        if not 1 <= limit <= 500 or offset < 0:
            raise InvalidArgumentError("invalid pagination")
