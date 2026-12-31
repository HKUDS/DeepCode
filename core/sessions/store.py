"""Filesystem-backed session store (JSONL source of truth + SQLite index).

The store directory layout is::

    <root>/
      index.db          # derived SQLite index (disposable; rebuilt from JSONL)
      <session_id>/
        session.jsonl   # first line = metadata, subsequent lines = messages
                        # (and where the conversation was taken back)
        tasks.jsonl     # one line per attached SessionTask
        settings.json   # optional, per-session preferences

The JSONL files stay the single source of truth (human-readable, survive a
corrupt index). ``index.db`` is a derived cache maintained incrementally on
each mutation so list/lookup queries don't rescan every session; it is always
optional — see :mod:`core.sessions.index`. Any index failure silently falls
back to the JSONL scan.

Concurrency model: :class:`threading.RLock` covers in-process
serialisation and a per-session file lock covers other processes; before
every write we re-read the session if its files changed since it was read
(their signature: inode, mtime, size), so two processes editing the same
session don't trample each other (the hot mutation surface —
``append_message`` / ``attach_task`` — appends to JSONL files).

Durability: a write to session.jsonl or tasks.jsonl is on disk when it
returns. An append is fsynced (the JSONL is the record, so it must not be
less durable than the SQLite index derived from it); a rewrite (the header,
the task list) goes through a fsynced temporary file and an atomic replace.
A crash can at worst cut the last line short: readers skip such a line, the
next append starts a fresh one, and rewrites keep it.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from core.config import deepcode_home
from core.file_lock import FileLease, exclusive_file_lock
from core.private_storage import (
    ensure_private_directory,
    harden_private_tree,
    open_private_file,
)
from core.sessions.deletion import (
    SessionDeletionJournal,
    SessionDeletionTicket,
)
from core.sessions.index import SessionIndex
from core.sessions.models import (
    Session,
    SessionMessage,
    SessionSummary,
    SessionTask,
    _new_session_id,
    _utcnow_iso,
)
from core.sessions.search import (
    SessionSearchHit,
    search_text,
)
from core.sessions.search import (
    search_sessions as _search_sessions,
)

# Taking a run lease and writing its holder's name are two steps, and the name
# is rewritten in place. In this process both happen under this lock, as does
# every check of who holds a lease, so a check never catches this process
# half-way and takes it for another one. Module-wide because every store in
# the process shares the same lock files.
_run_lease_lock = threading.Lock()


class _RunLease(FileLease):
    """A run lease that takes its holder's name with it when released."""

    holder_file: Path | None = None

    def close(self) -> None:
        # Remove the name while still holding the lock: no later holder can
        # have written its own yet, and no check in this process sees the
        # lease held without its name.
        with _run_lease_lock:
            holder_file, self.holder_file = self.holder_file, None
            if holder_file is not None:
                try:
                    holder_file.unlink(missing_ok=True)
                except OSError:
                    pass
            super().close()


class SessionStore:
    """Read/write JSONL sessions under a configurable root directory."""

    def __init__(
        self, root: Path | str | None = None, *, use_index: bool = True
    ) -> None:
        self.root = (
            Path(root).expanduser().resolve()
            if root
            else (deepcode_home() / "sessions").resolve()
        )
        harden_private_tree(self.root)
        self._lock = threading.RLock()
        self._cache: dict[str, Session] = {}
        self._cache_signatures: dict[str, tuple[int, ...]] = {}
        # Derived SQLite index; disposable and self-healing. Disable with
        # use_index=False to force the pure-JSONL scan (used in tests to
        # exercise the fallback path).
        self._index: SessionIndex | None = (
            SessionIndex(self.root / "index.db") if use_index else None
        )
        self._disk_signatures: dict[str, tuple[int, ...]] | None = None
        self._dirty_search: set[str] = set()
        self._deletions = SessionDeletionJournal(self.root)

    def close(self) -> None:
        """Release this store's index connection before offline file operations."""
        with self._lock:
            if self._index is not None:
                self._index.close()

    # ------------------------------------------------------------------
    # Path helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _validated_session_id(session_id: str) -> str:
        value = str(session_id).strip()
        if (
            not value
            or value in {".", ".."}
            or len(value) > 255
            or "\x00" in value
            or "/" in value
            or "\\" in value
        ):
            raise ValueError("invalid session id")
        return value

    def _session_dir(self, session_id: str) -> Path:
        return self.root / self._validated_session_id(session_id)

    def _session_jsonl(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "session.jsonl"

    def _tasks_jsonl(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "tasks.jsonl"

    def _settings_json(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "settings.json"

    def _session_lock(self, session_id: str) -> Path:
        safe_id = self._validated_session_id(session_id)
        return self.root / ".locks" / f"{safe_id}.lock"

    def _store_lock(self) -> Path:
        return self.root / ".store.lock"

    def _activity_lock(self, session_id: str) -> Path:
        safe_id = self._validated_session_id(session_id)
        return self.root / ".activity" / f"{safe_id}.lock"

    @contextmanager
    def session_guard(self, session_id: str) -> Iterator[Path | None]:
        """Lock one canonical Session for a bounded companion-data mutation.

        Session-owned stores such as the Goal ledger use this guard so their
        compare-and-swap checks share the same cross-process lock as transcript
        and metadata mutations. ``None`` means the Session no longer exists.
        """

        with self._lock, exclusive_file_lock(self._session_lock(session_id)):
            directory = self._session_dir(session_id)
            exists = self._session_jsonl(session_id).exists()
            yield (
                directory
                if exists and not self._deletions.pending(session_id)
                else None
            )

    @contextmanager
    def deletion_guard(self, session_id: str) -> Iterator[SessionDeletionGuard]:
        """Serialize one permanent deletion with every canonical mutation."""

        safe_id = self._validated_session_id(session_id)
        with self._lock, exclusive_file_lock(self._session_lock(safe_id)):
            yield SessionDeletionGuard(self, safe_id)

    def _run_lock(self, session_id: str) -> Path:
        safe_id = self._validated_session_id(session_id)
        return self.root / ".running" / f"{safe_id}.lock"

    def _run_holder(self, session_id: str) -> Path:
        # Beside the lock, not in it: on Windows a held lock keeps the locked
        # file from being read or written through any other handle.
        safe_id = self._validated_session_id(session_id)
        return self.root / ".running" / f"{safe_id}.holder"

    def acquire_run_lease(self, session_id: str, *, holder: str) -> FileLease | None:
        """Claim the exclusive right to EXECUTE a turn on this Session.

        The dsh session contract made executable: one live writer per
        session. Held only for the duration of an execution window, so two
        processes may keep the same Session open and alternate turns — what
        this refuses is simultaneous execution, the case that races the
        SQLite coordination layer. ``None`` means another process holds it;
        :meth:`run_holder` names that process for the refusal message. The
        lock dies with its process, so a crashed holder never needs
        cleaning up.
        """
        safe_id = self._validated_session_id(session_id)
        with _run_lease_lock:
            lease = _RunLease.acquire(
                self._run_lock(safe_id), shared=False, blocking=False
            )
            if lease is None:
                return None
            # Best-effort holder note for the other side's error message. We
            # hold the exclusive lock, so this write cannot race another
            # holder, and it is replaced whole, so a reader in another process
            # never sees it half written.
            path = self._run_holder(safe_id)
            temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
            try:
                descriptor = open_private_file(
                    temporary,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                )
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.write(holder[:256])
                os.replace(temporary, path)
            except OSError:
                pass
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
            # Also when the write failed: any note there is a stale one.
            lease.holder_file = path
        return lease

    def run_holder(self, session_id: str) -> str | None:
        """Name of the process running this Session; ``None`` when none is.

        Another process may be caught before it has written its name, which
        then reads empty or stale; this process's own lease always reads as
        its own holder.
        """
        safe_id = self._validated_session_id(session_id)
        with _run_lease_lock:
            probe = FileLease.acquire(
                self._run_lock(safe_id), shared=False, blocking=False
            )
            if probe is not None:
                probe.close()
                return None
            try:
                text = (
                    self._run_holder(safe_id)
                    .read_text(encoding="utf-8", errors="replace")
                    .strip()
                )
            except OSError:
                return ""
        return text[:256]

    def acquire_activity_lease(
        self, session_id: str, *, blocking: bool = True
    ) -> FileLease | None:
        """Keep a Session alive while a CLI or workspace resource owns it.

        ``None`` when there is no such Session or, without ``blocking``, while
        it or its worktree is being removed.
        """

        safe_id = self._validated_session_id(session_id)
        if self.get_session(safe_id) is None:
            return None
        lease = FileLease.acquire(
            self._activity_lock(safe_id), shared=True, blocking=blocking
        )
        if lease is None:
            return None
        if self.get_session(safe_id) is None:
            lease.close()
            return None
        return lease

    def acquire_deletion_lease(self, session_id: str) -> FileLease | None:
        """Try to exclude live CLI, terminal, and worktree Session owners."""

        safe_id = self._validated_session_id(session_id)
        return FileLease.acquire(
            self._activity_lock(safe_id),
            shared=False,
            blocking=False,
        )

    def is_deletion_pending(self, session_id: str) -> bool:
        return self._deletions.pending(self._validated_session_id(session_id))

    def is_missing(self, session_id: str) -> bool:
        """True only when the Session's transcript is known to be gone.

        ``get_session`` also returns None for a transcript that is on disk but
        could not be read or has no metadata line; that Session still exists.
        """
        path = self._session_jsonl(self._validated_session_id(session_id))
        try:
            path.stat()
        except (FileNotFoundError, NotADirectoryError):
            return True
        except OSError:
            return False
        return False

    def pending_deletions(self) -> tuple[SessionDeletionTicket, ...]:
        return self._deletions.list_pending()

    # ------------------------------------------------------------------
    # Create / read
    # ------------------------------------------------------------------

    def create_session(
        self,
        *,
        title: str = "",
        session_id: str | None = None,
        metadata: dict | None = None,
        created_at: str | None = None,
        updated_at: str | None = None,
    ) -> Session:
        """Create and persist a new empty session.

        Picks an unused ``session_id`` (8-char hex) when not given.
        Generated ids re-roll on collision; an explicit existing id raises
        ``FileExistsError`` so projection recovery can remain idempotent.
        Explicit timestamps let a committed SQLite bootstrap preserve the
        canonical Thread clock instead of creating a synthetic reconciliation.
        """
        with self._lock, exclusive_file_lock(self._store_lock()):
            sid = session_id or _new_session_id()
            attempts = 0
            while self._session_dir(sid).exists() or self._deletions.pending(sid):
                if session_id is not None:
                    raise FileExistsError(f"session already exists: {sid}")
                sid = _new_session_id()
                attempts += 1
                if attempts > 8:
                    raise RuntimeError("Could not allocate a unique session_id")

            with exclusive_file_lock(self._session_lock(sid)):
                if self._session_dir(sid).exists() or self._deletions.pending(sid):
                    if session_id is not None:
                        raise FileExistsError(f"session already exists: {sid}")
                    raise RuntimeError("session id collided while creation was locked")

                canonical_created_at = created_at or _utcnow_iso()
                session = Session(
                    session_id=sid,
                    title=title,
                    created_at=canonical_created_at,
                    updated_at=updated_at or canonical_created_at,
                    metadata=dict(metadata or {}),
                )
                temporary = self.root / f".{sid}.{uuid.uuid4().hex}.creating"
                try:
                    ensure_private_directory(temporary)
                    metadata_path = temporary / "session.jsonl"
                    descriptor = open_private_file(
                        metadata_path,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    )
                    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                        handle.write(session.metadata_line())
                        handle.write("\n")
                        handle.flush()
                        os.fsync(handle.fileno())
                    self._fsync_directory(temporary)
                    os.replace(temporary, self._session_dir(sid))
                    self._fsync_directory(self.root)
                except BaseException:
                    if temporary.exists():
                        shutil.rmtree(temporary, ignore_errors=True)
                    raise

                self._cache[sid] = session
                self._remember_signature(sid)
                self._index_session(session, search=False)
                return session

    def get_session(self, session_id: str) -> Session | None:
        """Load a session from disk (cached on subsequent calls)."""
        session_id = self._validated_session_id(session_id)
        with self._lock:
            if self._deletions.pending(session_id):
                self._cache.pop(session_id, None)
                self._cache_signatures.pop(session_id, None)
                return None
            signature = self._disk_signature(session_id)
            cached = self._cache.get(session_id)
            if (
                cached is not None
                and signature is not None
                and self._cache_signatures.get(session_id) == signature
            ):
                return cached
            session = self._load(session_id)
            if session is not None:
                self._cache[session_id] = session
                if signature is not None:
                    self._cache_signatures[session_id] = signature
            else:
                self._cache.pop(session_id, None)
                self._cache_signatures.pop(session_id, None)
            return session

    def list_sessions(
        self,
        *,
        limit: int = 50,
        order: str = "recent",
    ) -> list[SessionSummary]:
        """Return summaries for the ``limit`` most recent sessions.

        Served from the SQLite index (one query) when available, falling back
        to a full JSONL scan otherwise.
        """
        with self._lock:
            if self._index is not None and self._index.available:
                self._ensure_reconciled()
                summaries = self._index.list_summaries(limit=limit, order=order)
                if summaries is not None:
                    return summaries
            return self._list_sessions_scan(limit=limit, order=order)

    def _list_sessions_scan(self, *, limit: int, order: str) -> list[SessionSummary]:
        """The pure-JSONL listing (fallback + index-rebuild source)."""
        with self._lock:
            if not self.root.exists():
                return []
            summaries: list[SessionSummary] = []
            for entry in self.root.iterdir():
                if not entry.is_dir():
                    continue
                jsonl = entry / "session.jsonl"
                if not jsonl.exists():
                    continue
                metadata = self._read_metadata(entry.name)
                if metadata is None:
                    continue
                # Cheap line-count for messages/tasks; avoids re-parsing
                # full bodies just to populate the listing card.
                message_count = self._count_jsonl(jsonl) - 1  # minus metadata header
                task_count = self._count_jsonl(self._tasks_jsonl(entry.name))
                updated_at = max(
                    str(metadata.get("updated_at", "")),
                    self._last_message_time(jsonl),
                )
                summaries.append(
                    SessionSummary(
                        session_id=metadata["session_id"],
                        title=metadata.get("title", ""),
                        created_at=metadata.get("created_at", ""),
                        updated_at=updated_at,
                        message_count=max(0, message_count),
                        task_count=task_count,
                    )
                )
            if order == "recent":
                summaries.sort(key=lambda s: s.updated_at, reverse=True)
            elif order == "oldest":
                summaries.sort(key=lambda s: s.updated_at)
            return summaries[: max(1, limit)]

    def search_sessions(self, query: str, *, limit: int = 20) -> list[SessionSearchHit]:
        """Full-text search over session titles and transcripts."""

        return _search_sessions(self, query, limit=limit)

    # ------------------------------------------------------------------
    # Append helpers (hot path)
    # ------------------------------------------------------------------

    def append_message(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        task_id_ref: str | None = None,
        metadata: dict | None = None,
    ) -> SessionMessage | None:
        """Append a transcript message to ``<session_id>/session.jsonl``.

        Returns ``None`` when the session does not exist.
        """
        with self._lock, exclusive_file_lock(self._session_lock(session_id)):
            # No writer can change the file while the lock is held, and a
            # change made before it no longer matches the cached signature, so
            # the cached Session is reread only when someone else wrote.
            current = self.get_session(session_id)
            if current is None:
                return None
            # Copied, not changed in place: a caller holding ``current`` keeps
            # it as it was, and a failed write leaves the cache as it was.
            session = replace(current, messages=list(current.messages))
            title = session.title
            msg = session.add_message(
                role,
                content,
                task_id_ref=task_id_ref,
                metadata=metadata,
            )
            self._append_jsonl(self._session_jsonl(session_id), msg.to_dict())
            # Only a first prompt that names the session changes the header;
            # its time is read back from the newest message.
            if session.title != title:
                self._rewrite_metadata(session)
            self._cache[session_id] = session
            self._remember_signature(session_id)
            self._index_session(session, search=False)
            return msg

    def attach_task(
        self,
        session_id: str,
        task_id: str,
        *,
        task_kind: str,
        task_dir: str | os.PathLike,
        status: str = "pending",
        metadata: dict | None = None,
    ) -> SessionTask | None:
        """Record a workflow task as belonging to ``session_id``.

        Idempotent: re-attaching the same ``task_id`` updates its row
        rather than producing a duplicate.
        """
        with self._lock, exclusive_file_lock(self._session_lock(session_id)):
            self._cache.pop(session_id, None)
            self._cache_signatures.pop(session_id, None)
            session = self.get_session(session_id)
            if session is None:
                return None
            existing = next((t for t in session.tasks if t.task_id == task_id), None)
            if existing is not None:
                existing.status = status
                existing.task_dir = str(task_dir)
                existing.updated_at = _utcnow_iso()
                if metadata:
                    existing.metadata = {**(existing.metadata or {}), **metadata}
                self._rewrite_tasks(session_id, session.tasks)
                self._rewrite_metadata(session)
                self._remember_signature(session_id)
                self._index_session(session, search=False)
                return existing

            task = session.attach_task(
                task_id,
                task_kind=task_kind,
                task_dir=str(task_dir),
                status=status,
                metadata=metadata,
            )
            self._append_jsonl(self._tasks_jsonl(session_id), task.to_dict())
            self._rewrite_metadata(session)
            self._remember_signature(session_id)
            self._index_session(session, search=False)
            return task

    def update_task_status(
        self,
        session_id: str,
        task_id: str,
        status: str,
        metadata: dict | None = None,
    ) -> SessionTask | None:
        with self._lock, exclusive_file_lock(self._session_lock(session_id)):
            self._cache.pop(session_id, None)
            self._cache_signatures.pop(session_id, None)
            session = self.get_session(session_id)
            if session is None:
                return None
            task = session.update_task_status(task_id, status, metadata=metadata)
            if task is None:
                return None
            self._rewrite_tasks(session_id, session.tasks)
            self._rewrite_metadata(session)
            self._remember_signature(session_id)
            self._index_session(session, search=False)
            return task

    # ------------------------------------------------------------------
    # Branch / delete
    # ------------------------------------------------------------------

    def branch_session(
        self,
        source_session_id: str,
        *,
        from_message_index: int,
        title: str | None = None,
    ) -> Session | None:
        """Create a new session forked from the first ``N`` messages.

        Tasks are not copied — branching is for "what if I had answered
        differently here" exploration, where re-running a workflow makes
        sense as a fresh task.
        """
        with self._lock:
            source = self.get_session(source_session_id)
            if source is None:
                return None
            cutoff = max(0, min(from_message_index, len(source.messages)))
            forked = self.create_session(
                title=title or f"branch of {source.title or source.session_id}",
                metadata={
                    "branched_from": source.session_id,
                    "branched_at_message": cutoff,
                },
            )
            for msg in source.messages[:cutoff]:
                self.append_message(
                    forked.session_id,
                    msg.role,
                    msg.content,
                    task_id_ref=None,  # don't carry task refs across branches
                    metadata=msg.metadata,
                )
            return self.get_session(forked.session_id)

    def rewind_session(self, session_id: str, rewind_id: str, *, keep: int) -> bool:
        """Take the conversation back to its first ``keep`` messages.

        The file loses nothing: a line says what no longer counts, and until
        something new is said :meth:`undo_rewind` brings it back. Both are
        for a caller that holds :meth:`session_guard`.
        """
        return self._append_rewind(session_id, {"id": rewind_id, "keep": keep})

    def undo_rewind(self, session_id: str, rewind_id: str) -> bool:
        """False when it is not the latest, or something was said since."""
        return self._append_rewind(session_id, {"undo": rewind_id})

    def _append_rewind(self, session_id: str, line: dict) -> bool:
        current = self.get_session(session_id)
        if current is None:
            return False
        if "undo" in line and line["undo"] != current.rewound:
            return False
        self._append_jsonl(
            self._session_jsonl(session_id),
            {"_type": "rewind", **line, "timestamp": _utcnow_iso()},
        )
        self._cache.pop(session_id, None)
        self._cache_signatures.pop(session_id, None)
        session = self.get_session(session_id)
        if session is None:
            return False
        self._index_session(session)
        return True

    def delete_session(self, session_id: str) -> bool:
        """Remove a session directory recursively. Returns True on success."""
        with self._lock, exclusive_file_lock(self._session_lock(session_id)):
            d = self._session_dir(session_id)
            if not d.exists():
                return False
            try:
                for child in sorted(
                    d.rglob("*"), key=lambda p: len(p.parts), reverse=True
                ):
                    if child.is_file():
                        child.unlink()
                    elif child.is_dir():
                        child.rmdir()
                d.rmdir()
            except OSError:
                return False
            self._cache.pop(session_id, None)
            self._cache_signatures.pop(session_id, None)
            if self._disk_signatures is not None:
                self._disk_signatures.pop(session_id, None)
            if self._index is not None:
                self._index.remove_session(session_id)
            return True

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def get_settings(self, session_id: str) -> dict:
        path = self._settings_json(session_id)
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8")) or {}
        except (OSError, json.JSONDecodeError):
            return {}

    def update_settings(self, session_id: str, **values) -> dict:
        with self._lock, exclusive_file_lock(self._session_lock(session_id)):
            current = self.get_settings(session_id)
            current.update(values)
            ensure_private_directory(self._session_dir(session_id))
            path = self._settings_json(session_id)
            temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
            descriptor = open_private_file(
                temporary,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(current, handle, ensure_ascii=False, indent=2)
            os.replace(temporary, path)
            return current

    # ------------------------------------------------------------------
    # Lookup helpers used by the workflow layer
    # ------------------------------------------------------------------

    def find_session_by_task(self, task_id: str) -> Session | None:
        """Resolve a task to its owning session via the index (O(1) lookup),
        falling back to a linear scan when no index is available.
        """
        with self._lock:
            if self._index is not None and self._index.available:
                self._ensure_reconciled()
                sid = self._index.session_id_for_task(task_id)
                if sid is not None:
                    session = self.get_session(sid)
                    # Trust but verify: the JSONL remains source of truth.
                    if session is not None and any(
                        t.task_id == task_id for t in session.tasks
                    ):
                        return session
            for summary in self._list_sessions_scan(limit=10_000, order="recent"):
                session = self.get_session(summary.session_id)
                if session is None:
                    continue
                if any(t.task_id == task_id for t in session.tasks):
                    return session
            return None

    def list_attached_tasks(self) -> list[tuple[Session, SessionTask]]:
        """Return every (session, task) pair stored. Used at backend boot
        to rebuild the in-memory ``WorkflowTask`` cache after a restart.

        With an index, only sessions that actually own tasks are loaded (each
        once); without one, every session is scanned.
        """
        with self._lock:
            out: list[tuple[Session, SessionTask]] = []
            if self._index is not None and self._index.available:
                self._ensure_reconciled()
                links = self._index.all_task_links()
                if links is not None:
                    for sid in dict.fromkeys(link[0] for link in links):
                        session = self.get_session(sid)
                        if session is None:
                            continue
                        for task in session.tasks:
                            out.append((session, task))
                    return out
            for summary in self._list_sessions_scan(limit=10_000, order="recent"):
                session = self.get_session(summary.session_id)
                if session is None:
                    continue
                for task in session.tasks:
                    out.append((session, task))
            return out

    def rename_session(self, session_id: str, title: str) -> bool:
        """Set a session's title. Returns False when the session is missing."""
        with self._lock, exclusive_file_lock(self._session_lock(session_id)):
            self._cache.pop(session_id, None)
            self._cache_signatures.pop(session_id, None)
            session = self.get_session(session_id)
            if session is None:
                return False
            session.title = title
            session.updated_at = _utcnow_iso()
            self._rewrite_metadata(session)
            self._remember_signature(session_id)
            self._index_session(session)
            return True

    def update_metadata(self, session_id: str, updates: dict) -> bool:
        """Merge keys into a session's metadata. False when missing.

        Used for facts only known after creation (e.g. a workspace path
        derived from the freshly minted session id).
        """
        with self._lock, exclusive_file_lock(self._session_lock(session_id)):
            self._cache.pop(session_id, None)
            self._cache_signatures.pop(session_id, None)
            session = self.get_session(session_id)
            if session is None:
                return False
            session.metadata = {**(session.metadata or {}), **updates}
            session.updated_at = _utcnow_iso()
            self._rewrite_metadata(session)
            self._remember_signature(session_id)
            self._index_session(session, search=False)
            return True

    def reindex(self) -> int:
        """Force a full rebuild of the SQLite index from JSONL on disk.

        Returns the number of sessions indexed (0 if no index is active).
        Useful after bulk external changes or a manual ``index.db`` delete.
        """
        with self._lock:
            if self._index is None or not self._index.available:
                return 0
            sessions: list[Session] = []
            current = self._all_disk_signatures()
            for sid in current:
                session = self.get_session(sid)
                if session is None:
                    continue
                sessions.append(session)
            self._index.rebuild(sessions, current)
            self._disk_signatures = current
            self._dirty_search.clear()
            return len(sessions)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    # -- index maintenance (derived, disposable) -----------------------

    @staticmethod
    def _summary_of(session: Session) -> SessionSummary:
        """Build a listing summary from an in-memory session (no disk reads)."""
        return SessionSummary(
            session_id=session.session_id,
            title=session.title,
            created_at=session.created_at,
            updated_at=session.updated_at,
            message_count=len(session.messages),
            task_count=len(session.tasks),
        )

    def _index_session(self, session: Session, *, search: bool = True) -> None:
        """Push a session (and its tasks) into the index, if one is active."""
        if self._index is None or not self._index.available:
            return
        self._index.upsert_session(self._summary_of(session))
        for task in session.tasks:
            self._index.upsert_task(session.session_id, task)
        if not search:
            self._dirty_search.add(session.session_id)
        else:
            # Appends skip this: re-indexing a whole transcript on every
            # message is quadratic. The next list/search reconciles the file
            # signature and refreshes the document once.
            self._index.upsert_search(
                session.session_id,
                session.title,
                search_text(session),
                self._cache_signatures.get(session.session_id),
            )

    def _ensure_reconciled(self) -> None:
        """Scan JSONL signatures and repair the disposable index when needed.

        The first call rebuilds from canonical files. Later calls only reload
        sessions whose transcript/task signatures changed, which lets a
        long-lived Desktop process observe concurrent CLI writes.
        """
        if self._index is None or not self._index.available:
            return
        current = self._all_disk_signatures()
        previous = self._disk_signatures
        if previous is None:
            previous = self._index.reconciled_signatures()
        disk_ids = list(current)
        if previous is None or set(previous) != set(current):
            sessions: list[Session] = []
            for sid in disk_ids:
                self._cache.pop(sid, None)
                self._cache_signatures.pop(sid, None)
                session = self.get_session(sid)
                if session is None:
                    continue
                sessions.append(session)
            self._index.rebuild(sessions, current)
        else:
            for sid, signature in current.items():
                if previous.get(sid) == signature and sid not in self._dirty_search:
                    continue
                session = self.get_session(sid)
                if session is not None:
                    self._index_session(session)
        self._disk_signatures = current
        self._dirty_search.clear()

    def _disk_session_ids(self) -> list[str]:
        if not self.root.exists():
            return []
        return [
            entry.name
            for entry in self.root.iterdir()
            if entry.is_dir()
            and not entry.name.startswith(".")
            and (entry / "session.jsonl").exists()
            and not self._deletions.pending(entry.name)
        ]

    def _all_disk_signatures(self) -> dict[str, tuple[int, ...]]:
        return {
            sid: signature
            for sid in self._disk_session_ids()
            if (signature := self._disk_signature(sid)) is not None
        }

    def _disk_signature(self, session_id: str) -> tuple[int, ...] | None:
        # The inode tells a replaced file (a rewritten header or task list)
        # from the old one even where timestamps are too coarse to.
        try:
            session_stat = self._session_jsonl(session_id).stat()
        except OSError:
            return None
        try:
            task_stat = self._tasks_jsonl(session_id).stat()
            task_ino, task_mtime, task_size = (
                task_stat.st_ino,
                task_stat.st_mtime_ns,
                task_stat.st_size,
            )
        except OSError:
            task_ino = task_mtime = task_size = 0
        return (
            session_stat.st_ino,
            session_stat.st_mtime_ns,
            session_stat.st_size,
            task_ino,
            task_mtime,
            task_size,
        )

    def _remember_signature(self, session_id: str) -> None:
        signature = self._disk_signature(session_id)
        if signature is not None:
            self._cache_signatures[session_id] = signature
            if self._disk_signatures is not None:
                self._disk_signatures[session_id] = signature

    def _append_jsonl(self, path: Path, payload: dict) -> None:
        line = json.dumps(payload, ensure_ascii=False, default=str) + "\n"
        created = not path.exists()
        descriptor = open_private_file(
            path,
            os.O_APPEND | os.O_CREAT | os.O_RDWR,
        )
        with os.fdopen(descriptor, "a+b") as fh:
            # A crash mid-append can leave a last line without its newline.
            # Start a new line, or this record is glued to it and lost too.
            end = fh.seek(0, os.SEEK_END)
            if end:
                fh.seek(end - 1)
                if fh.read(1) != b"\n":
                    line = "\n" + line
            fh.write(line.encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
        if created:
            self._fsync_directory(path.parent)

    @staticmethod
    def _fsync_directory(path: Path) -> None:
        if os.name == "nt" or not path.is_dir():
            return
        descriptor: int | None = None
        try:
            descriptor = os.open(path, os.O_RDONLY)
            os.fsync(descriptor)
        except OSError:
            pass
        finally:
            if descriptor is not None:
                os.close(descriptor)

    def _read_metadata(self, session_id: str) -> dict | None:
        path = self._session_jsonl(session_id)
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as fh:
                first = fh.readline()
                if not first:
                    return None
                data = json.loads(first)
                if data.get("_type") != "metadata":
                    return None
                return data
        except (OSError, json.JSONDecodeError):
            return None

    def _rewrite_metadata(self, session: Session) -> None:
        """Rewrite the metadata header without touching the message tail.

        Strategy: read all message lines, then rewrite the whole file
        with the fresh metadata as line one. This is acceptable because
        sessions are small (~hundreds of lines max) and metadata updates
        are rare compared to message appends.
        """
        path = self._session_jsonl(session.session_id)
        ensure_private_directory(path.parent)
        message_lines: list[str] = []
        if path.exists():
            # Lines this store cannot read (one a crash cut short) are copied
            # as they are, byte for byte: a rewrite must not be what loses them.
            with path.open("r", encoding="utf-8", errors="surrogateescape") as fh:
                for raw in fh:
                    line = raw.rstrip("\n")
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                    except json.JSONDecodeError:
                        parsed = None
                    if isinstance(parsed, dict) and parsed.get("_type") == "metadata":
                        continue
                    message_lines.append(line)
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        descriptor = open_private_file(
            tmp,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        )
        with os.fdopen(
            descriptor, "w", encoding="utf-8", errors="surrogateescape"
        ) as fh:
            fh.write(session.metadata_line())
            fh.write("\n")
            for line in message_lines:
                fh.write(line)
                fh.write("\n")
            # On disk before it replaces the original, as create_session does.
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)

    def _rewrite_tasks(self, session_id: str, tasks: Iterable[SessionTask]) -> None:
        path = self._tasks_jsonl(session_id)
        ensure_private_directory(path.parent)
        rows = iter(tasks)
        lines: list[str] = []
        if path.exists():
            # ``tasks`` were read from this file, in this order: each task line
            # takes its task's new row, and a line this store cannot read (one
            # a crash cut short) is copied as it is, byte for byte.
            with path.open("r", encoding="utf-8", errors="surrogateescape") as fh:
                for raw in fh:
                    line = raw.rstrip("\n")
                    if not line.strip():
                        continue
                    try:
                        parsed = json.loads(line)
                    except json.JSONDecodeError:
                        parsed = None
                    if isinstance(parsed, dict) and parsed.get("_type") == "task":
                        task = next(rows, None)
                        if task is not None:
                            line = json.dumps(
                                task.to_dict(), ensure_ascii=False, default=str
                            )
                    lines.append(line)
        lines.extend(
            json.dumps(task.to_dict(), ensure_ascii=False, default=str) for task in rows
        )
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        descriptor = open_private_file(
            tmp,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        )
        with os.fdopen(
            descriptor, "w", encoding="utf-8", errors="surrogateescape"
        ) as fh:
            for line in lines:
                fh.write(line)
                fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)

    def _last_message_time(self, path: Path) -> str:
        """The timestamp of the file's last message line, or ``""``."""
        last = ""
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.strip():
                        last = line
        except OSError:
            return ""
        try:
            parsed = json.loads(last)
        except json.JSONDecodeError:
            return ""
        if not isinstance(parsed, dict) or parsed.get("_type") != "message":
            return ""
        return str(parsed.get("timestamp") or "")

    def _count_jsonl(self, path: Path) -> int:
        if not path.exists():
            return 0
        count = 0
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.strip():
                        count += 1
        except OSError:
            return 0
        return count

    def read_file(self, session_id: str) -> Session | None:
        """The Session as its file is now. Takes no lock, so a caller inside a
        database transaction may use it: the store's locks come before that."""

        return self._load(session_id)

    def _load(self, session_id: str) -> Session | None:
        sess_path = self._session_jsonl(session_id)
        if not sess_path.exists():
            return None
        metadata: dict | None = None
        messages: list[SessionMessage] = []
        # What each rewind took back, until something new is said.
        taken_back: list[tuple[str, list[SessionMessage]]] = []
        rewound_at = ""
        try:
            # A line a crash cut short may end inside a character; reading
            # must not fail on it, it is skipped like any unreadable line.
            with sess_path.open("r", encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    line = raw.strip()
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(parsed, dict):
                        continue
                    if parsed.get("_type") == "metadata":
                        metadata = parsed
                    elif parsed.get("_type") == "message":
                        messages.append(SessionMessage.from_dict(parsed))
                        taken_back.clear()
                    elif parsed.get("_type") == "rewind":
                        rewound_at = str(parsed.get("timestamp") or "")
                        if isinstance(keep := parsed.get("keep"), int):
                            taken_back.append((str(parsed.get("id")), messages[keep:]))
                            del messages[keep:]
                        elif taken_back and taken_back[-1][0] == parsed.get("undo"):
                            messages.extend(taken_back.pop()[1])
        except OSError:
            return None
        if metadata is None:
            return None
        updated_at = max(str(metadata.get("updated_at") or _utcnow_iso()), rewound_at)
        if messages:
            # Appending a message leaves the header alone, so the newest
            # message can be later than the header's own time.
            updated_at = max(updated_at, messages[-1].timestamp)

        tasks: list[SessionTask] = []
        tasks_path = self._tasks_jsonl(session_id)
        if tasks_path.exists():
            try:
                with tasks_path.open("r", encoding="utf-8", errors="replace") as fh:
                    for raw in fh:
                        line = raw.strip()
                        if not line:
                            continue
                        try:
                            parsed = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(parsed, dict) and parsed.get("_type") == "task":
                            tasks.append(SessionTask.from_dict(parsed))
            except OSError:
                pass

        session = Session(
            session_id=str(metadata.get("session_id") or session_id),
            title=str(metadata.get("title", "")),
            created_at=str(metadata.get("created_at") or _utcnow_iso()),
            updated_at=updated_at,
            messages=messages,
            tasks=tasks,
            metadata=dict(metadata.get("metadata") or {}),
            rewound=taken_back[-1][0] if taken_back else None,
            went_back=bool(rewound_at),
        )
        return session


class SessionDeletionGuard:
    """SessionStore-owned mutation handle valid only inside ``deletion_guard``."""

    def __init__(self, store: SessionStore, session_id: str) -> None:
        self._store = store
        self.session_id = session_id

    @property
    def directory(self) -> Path:
        return self._store._session_dir(self.session_id)

    @property
    def exists(self) -> bool:
        return (
            self._store._session_jsonl(self.session_id).is_file() and not self.pending
        )

    @property
    def pending(self) -> bool:
        return self._store._deletions.pending(self.session_id)

    @property
    def pending_ticket(self) -> SessionDeletionTicket | None:
        return self._store._deletions.read(self.session_id)

    def stage(self) -> SessionDeletionTicket:
        ticket = self._store._deletions.stage(self.session_id, self.directory)
        self._forget()
        return ticket

    def ensure_quarantined(self, ticket: SessionDeletionTicket) -> None:
        self._store._deletions.ensure_quarantined(ticket, self.directory)
        self._forget()

    def rollback(self, ticket: SessionDeletionTicket) -> None:
        self._store._deletions.rollback(ticket, self.directory)
        self._forget()
        session = self._store.get_session(self.session_id)
        if session is not None:
            self._store._index_session(session)

    def finalize(self, ticket: SessionDeletionTicket) -> bool:
        self._forget()
        return self._store._deletions.finalize(ticket)

    def _forget(self) -> None:
        self._store._cache.pop(self.session_id, None)
        self._store._cache_signatures.pop(self.session_id, None)
        if self._store._disk_signatures is not None:
            self._store._disk_signatures.pop(self.session_id, None)
        if self._store._index is not None:
            self._store._index.remove_session(self.session_id)


# ---------------------------------------------------------------------------
# Process-wide singleton
# ---------------------------------------------------------------------------

_DEFAULT_STORE: SessionStore | None = None
_DEFAULT_LOCK = threading.Lock()


def get_default_store() -> SessionStore:
    """Return (and lazily create) the shared store at the default root."""
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None:
        with _DEFAULT_LOCK:
            if _DEFAULT_STORE is None:
                env_root = os.environ.get("DEEPCODE_SESSIONS_DIR")
                _DEFAULT_STORE = SessionStore(env_root) if env_root else SessionStore()
    return _DEFAULT_STORE


__all__ = [
    "SessionStore",
    "get_default_store",
]
