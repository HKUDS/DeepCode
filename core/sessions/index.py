"""SQLite index over the JSONL session store (P2, L2).

The JSONL files under ``<root>/<session_id>/`` remain the single source of
truth (human-readable, ``tail -f``-able, survive a corrupt index). This is a
*derived* index that answers the store's list/lookup queries without the
O(N) full-session reads they used to need:

* ``list_sessions`` re-read every session's metadata header and line-counted
  two files per session;
* ``find_session_by_task`` / ``list_attached_tasks`` fully *loaded* every
  session just to scan its task ids — the worst offender as sessions pile up.

Those become single indexed SQL queries. The index is maintained
incrementally on each store mutation and can be rebuilt from disk at any time
(``rebuild``), so it is always disposable: delete ``index.db`` and it heals.

Reliability stance: the index is
an *optimisation*, never a correctness dependency. Every store method that
uses it falls back to the JSONL scan if SQLite is unavailable or errors, and
reconciles itself against canonical file signatures so a long-lived process
observes sessions and task/message updates written by another CLI or Desktop
process.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from core.private_storage import (
    ensure_private_directory,
    ensure_private_file,
    open_private_file,
)
from core.sessions.search import SessionSearchHit, search_text

if TYPE_CHECKING:
    from core.sessions.models import Session, SessionSummary, SessionTask

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id    TEXT PRIMARY KEY,
    title         TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL DEFAULT '',
    updated_at    TEXT NOT NULL DEFAULT '',
    message_count INTEGER NOT NULL DEFAULT 0,
    task_count    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at);
CREATE TABLE IF NOT EXISTS session_search_state (
    session_id TEXT PRIMARY KEY,
    signature TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session_tasks (
    task_id    TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    task_kind  TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_tasks_session ON session_tasks(session_id);
"""

_FTS_SCHEMA = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS session_search USING fts5("
    "session_id UNINDEXED, title, body, tokenize='{tokenizer}')"
)


class SessionIndex:
    """A thread-safe SQLite index of session summaries and task→session links.

    Construction never raises on a bad path/permission — it degrades to a
    disabled index (:attr:`available` is ``False``) so the store keeps working
    off JSONL alone.
    """

    def __init__(self, db_path: Path | str) -> None:
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._fts_ready = False
        self._fts_tokenizer = ""
        path = Path(db_path)
        try:
            ensure_private_directory(path.parent)
            descriptor = open_private_file(path, os.O_RDWR | os.O_CREAT)
            os.close(descriptor)
            # check_same_thread=False + our own RLock: the store touches this
            # from whatever thread services a request; we serialise ourselves.
            conn = sqlite3.connect(str(path), check_same_thread=False)
            conn.execute("PRAGMA busy_timeout = 10000")
            conn.executescript(_SCHEMA)
            conn.commit()
            self._fts_ready = self._init_fts(conn)
            ensure_private_file(path)
            self._conn = conn
        except (sqlite3.Error, OSError):
            self._conn = None
            self._fts_ready = False

    def _init_fts(self, connection: sqlite3.Connection) -> bool:
        """Create the FTS table, preferring trigram for CJK and substrings."""

        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'session_search'"
        ).fetchone()
        if exists is None:
            connection.execute("DELETE FROM session_search_state")
            connection.commit()
        for tokenizer in ("trigram", "unicode61"):
            try:
                connection.execute(_FTS_SCHEMA.format(tokenizer=tokenizer))
                connection.commit()
            except sqlite3.Error:
                continue
            row = connection.execute(
                "SELECT sql FROM sqlite_master "
                "WHERE type = 'table' AND name = 'session_search'"
            ).fetchone()
            schema = (row[0] if row else "") or ""
            lowered = schema.lower()
            if "trigram" in lowered:
                self._fts_tokenizer = "trigram"
            elif "unicode61" in lowered:
                self._fts_tokenizer = "unicode61"
            else:
                self._fts_tokenizer = tokenizer
            return True
        self._fts_tokenizer = ""
        return False

    @property
    def available(self) -> bool:
        return self._conn is not None

    # -- mutations ---------------------------------------------------------

    def upsert_session(self, summary: SessionSummary) -> None:
        with self._lock:
            if self._conn is None:
                return
            try:
                self._conn.execute(
                    "INSERT OR REPLACE INTO sessions "
                    "(session_id, title, created_at, updated_at, "
                    " message_count, task_count) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        summary.session_id,
                        summary.title,
                        summary.created_at,
                        summary.updated_at,
                        summary.message_count,
                        summary.task_count,
                    ),
                )
                self._conn.commit()
            except sqlite3.Error:
                pass

    def upsert_task(self, session_id: str, task: SessionTask) -> None:
        with self._lock:
            if self._conn is None:
                return
            try:
                self._conn.execute(
                    "INSERT OR REPLACE INTO session_tasks "
                    "(task_id, session_id, task_kind, status) VALUES (?, ?, ?, ?)",
                    (task.task_id, session_id, task.task_kind, task.status),
                )
                self._conn.commit()
            except sqlite3.Error:
                pass

    def upsert_search(
        self,
        session_id: str,
        title: str,
        body: str | None,
        signature: tuple[int, ...] | None,
    ) -> None:
        """Replace one session's search document (title + transcript text)."""

        with self._lock:
            if self._conn is None or not self._fts_ready:
                return
            try:
                self._conn.execute(
                    "DELETE FROM session_search WHERE session_id = ?", (session_id,)
                )
                if body is not None:
                    self._conn.execute(
                        "INSERT INTO session_search (session_id, title, body) "
                        "VALUES (?, ?, ?)",
                        (
                            session_id,
                            (title or "").replace("\x00", " "),
                            (body or "").replace("\x00", " "),
                        ),
                    )
                if signature is not None:
                    self._conn.execute(
                        "INSERT OR REPLACE INTO session_search_state VALUES (?, ?)",
                        (session_id, json.dumps(signature)),
                    )
                else:
                    self._conn.execute(
                        "DELETE FROM session_search_state WHERE session_id = ?",
                        (session_id,),
                    )
                self._conn.commit()
            except sqlite3.Error:
                self._conn.rollback()
                self._fts_ready = False

    def remove_session(self, session_id: str) -> None:
        with self._lock:
            if self._conn is None:
                return
            try:
                self._conn.execute(
                    "DELETE FROM session_tasks WHERE session_id = ?", (session_id,)
                )
                self._conn.execute(
                    "DELETE FROM sessions WHERE session_id = ?", (session_id,)
                )
                self._conn.execute(
                    "DELETE FROM session_search_state WHERE session_id = ?",
                    (session_id,),
                )
                if self._fts_ready:
                    self._conn.execute(
                        "DELETE FROM session_search WHERE session_id = ?",
                        (session_id,),
                    )
                self._conn.commit()
            except sqlite3.Error:
                self._conn.rollback()
                self._fts_ready = False

    def rebuild(
        self, sessions: list[Session], signatures: dict[str, tuple[int, ...]]
    ) -> None:
        """Replace the whole index from a full disk scan (the cold path)."""
        with self._lock:
            if self._conn is None:
                return
            try:
                self._conn.execute("DELETE FROM session_tasks")
                self._conn.execute("DELETE FROM session_search_state")
                self._conn.execute("DELETE FROM sessions")
                if self._fts_ready:
                    self._conn.execute("DELETE FROM session_search")
                self._conn.executemany(
                    "INSERT OR REPLACE INTO sessions "
                    "(session_id, title, created_at, updated_at, "
                    " message_count, task_count) VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        (
                            s.session_id,
                            s.title,
                            s.created_at,
                            s.updated_at,
                            len(s.messages),
                            len(s.tasks),
                        )
                        for s in sessions
                    ],
                )
                self._conn.executemany(
                    "INSERT OR REPLACE INTO session_tasks "
                    "(task_id, session_id, task_kind, status) VALUES (?, ?, ?, ?)",
                    [
                        (task.task_id, s.session_id, task.task_kind, task.status)
                        for s in sessions
                        for task in s.tasks
                    ],
                )
                if self._fts_ready:
                    self._conn.executemany(
                        "INSERT INTO session_search (session_id, title, body) "
                        "VALUES (?, ?, ?)",
                        [
                            (
                                s.session_id,
                                (s.title or "").replace("\x00", " "),
                                body.replace("\x00", " "),
                            )
                            for s in sessions
                            if (body := search_text(s)) is not None
                        ],
                    )
                    self._conn.executemany(
                        "INSERT INTO session_search_state VALUES (?, ?)",
                        (
                            (s.session_id, json.dumps(signatures[s.session_id]))
                            for s in sessions
                            if s.session_id in signatures
                        ),
                    )
                self._conn.commit()
            except sqlite3.Error:
                self._conn.rollback()
                self._fts_ready = False

    # -- queries -----------------------------------------------------------

    def session_count(self) -> int:
        with self._lock:
            if self._conn is None:
                return 0
            try:
                row = self._conn.execute("SELECT COUNT(*) FROM sessions").fetchone()
                return int(row[0]) if row else 0
            except sqlite3.Error:
                return 0

    def list_summaries(self, *, limit: int, order: str) -> list[SessionSummary] | None:
        """Return ordered summaries, or ``None`` if the index is unusable."""
        with self._lock:
            if self._conn is None:
                return None
            direction = "ASC" if order == "oldest" else "DESC"
            try:
                rows = self._conn.execute(
                    "SELECT session_id, title, created_at, updated_at, "
                    "message_count, task_count FROM sessions "
                    f"ORDER BY updated_at {direction} LIMIT ?",
                    (max(1, limit),),
                ).fetchall()
            except sqlite3.Error:
                return None
            from core.sessions.models import SessionSummary

            return [
                SessionSummary(
                    session_id=r[0],
                    title=r[1],
                    created_at=r[2],
                    updated_at=r[3],
                    message_count=r[4],
                    task_count=r[5],
                )
                for r in rows
            ]

    def session_id_for_task(self, task_id: str) -> str | None:
        with self._lock:
            if self._conn is None:
                return None
            try:
                row = self._conn.execute(
                    "SELECT session_id FROM session_tasks WHERE task_id = ?",
                    (task_id,),
                ).fetchone()
                return row[0] if row else None
            except sqlite3.Error:
                return None

    def all_task_links(self) -> list[tuple[str, str]] | None:
        """Every ``(session_id, task_id)`` pair, or ``None`` if unusable."""
        with self._lock:
            if self._conn is None:
                return None
            try:
                rows = self._conn.execute(
                    "SELECT session_id, task_id FROM session_tasks"
                ).fetchall()
                return [(r[0], r[1]) for r in rows]
            except sqlite3.Error:
                return None

    def reconciled_signatures(self) -> dict[str, tuple[int, ...]] | None:
        """Recover the file revisions committed alongside their search documents."""
        with self._lock:
            if self._conn is None or not self._fts_ready:
                return None
            try:
                rows = self._conn.execute(
                    "SELECT session_id, signature FROM session_search_state"
                )
                return {
                    sid: tuple(json.loads(signature)) for sid, signature in rows
                } or None
            except (sqlite3.Error, ValueError, TypeError):
                return None

    def unindexed_search_ids(self) -> list[str] | None:
        """Large transcripts remain searchable directly from their canonical files."""
        with self._lock:
            if self._conn is None or not self._fts_ready:
                return None
            try:
                return [
                    row[0]
                    for row in self._conn.execute(
                        "SELECT session_id FROM sessions EXCEPT SELECT session_id FROM session_search"
                    )
                ]
            except sqlite3.Error:
                return None

    def search(self, query: str, *, limit: int = 20) -> list[SessionSearchHit] | None:
        """Ranked full-text matches, or ``None`` when the FTS index cannot serve."""

        with self._lock:
            if self._conn is None or not self._fts_ready:
                return None
            match = _fts_match_expression(query, self._fts_tokenizer)
            if match is None:
                return None
            try:
                rows = self._conn.execute(
                    "SELECT f.session_id, f.title, s.updated_at, "
                    "snippet(session_search, -1, '[', ']', '…', 16) "
                    "FROM session_search f JOIN sessions s "
                    "ON s.session_id = f.session_id "
                    "WHERE session_search MATCH ? "
                    "ORDER BY bm25(session_search, 0.0, 4.0, 1.0) LIMIT ?",
                    (match, max(1, int(limit))),
                ).fetchall()
            except sqlite3.Error:
                return None
            return [
                SessionSearchHit(
                    session_id=row[0],
                    title=row[1] or "",
                    updated_at=row[2] or "",
                    snippet=" ".join((row[3] or "").split()),
                )
                for row in rows
            ]

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                finally:
                    self._conn = None


def _fts_match_expression(query: str, tokenizer: str) -> str | None:
    """Use FTS when all terms support substring matching; otherwise scan JSONL."""

    tokens = query.split()
    if (
        tokenizer != "trigram"
        or not tokens
        or "\x00" in query
        or any(len(t) < 3 for t in tokens)
    ):
        return None
    return " ".join('"' + token.replace('"', '""') + '"' for token in tokens)
