"""Thread persistence mapping."""

from __future__ import annotations

import sqlite3

from core.domain.execution_security import ExecutionAccessPreset
from core.domain.thread import Thread, ThreadMode, ThreadStatus
from core.persistence.serde import (
    dump_datetime,
    load_datetime,
    load_required_datetime,
)


_SELECT = """
SELECT threads.*,
    EXISTS (
        SELECT 1 FROM turns
        WHERE turns.thread_id = threads.id AND turns.status = 'queued'
    ) AND NOT EXISTS (
        SELECT 1 FROM turns
        WHERE turns.thread_id = threads.id
            AND turns.status IN ('running', 'waiting_approval')
    ) AS queued,
    EXISTS (
        SELECT 1 FROM automation_runs
        WHERE automation_runs.thread_id = threads.id
            AND automation_runs.status = 'blocked'
    ) AS blocked
FROM threads
"""


class ThreadRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def add(self, thread: Thread) -> None:
        columns = (
            "id, project_id, parent_thread_id, title, mode, status, model, "
            "connection_id, workspace_path, worktree_path, reasoning_effort, "
            "created_at, updated_at, archived_at"
        )
        values: tuple[object, ...] = (
            thread.id,
            thread.project_id,
            thread.parent_thread_id,
            thread.title,
            thread.mode.value,
            thread.status.value,
            thread.model,
            thread.connection_id,
            thread.workspace_path,
            thread.worktree_path,
            thread.reasoning_effort,
            dump_datetime(thread.created_at),
            dump_datetime(thread.updated_at),
            dump_datetime(thread.archived_at),
        )
        if self._has_context_window_column():
            columns += ", context_window"
            values += (thread.context_window,)
        if self._has_access_preset_column():
            columns += ", access_preset_override"
            values += (
                thread.access_preset_override.value
                if thread.access_preset_override is not None
                else None,
            )
        if self._has_agent_preset_column():
            columns += ", agent_preset"
            values += (thread.agent_preset,)
        placeholders = ", ".join("?" for _ in values)
        self.connection.execute(
            f"INSERT INTO threads ({columns}) VALUES ({placeholders})",
            values,
        )

    def update(self, thread: Thread) -> None:
        access_assignment = (
            ", access_preset_override = ?" if self._has_access_preset_column() else ""
        )
        context_assignment = (
            ", context_window = ?" if self._has_context_window_column() else ""
        )
        preset_assignment = (
            ", agent_preset = ?" if self._has_agent_preset_column() else ""
        )
        values: tuple[object, ...] = (
            thread.project_id,
            thread.parent_thread_id,
            thread.title,
            thread.mode.value,
            thread.status.value,
            thread.model,
            thread.connection_id,
            thread.workspace_path,
            thread.worktree_path,
            thread.reasoning_effort,
            dump_datetime(thread.updated_at),
            dump_datetime(thread.archived_at),
        )
        if context_assignment:
            values += (thread.context_window,)
        if access_assignment:
            values += (
                thread.access_preset_override.value
                if thread.access_preset_override is not None
                else None,
            )
        if preset_assignment:
            values += (thread.agent_preset,)
        values += (thread.id,)
        cursor = self.connection.execute(
            "UPDATE threads SET project_id = ?, parent_thread_id = ?, title = ?, "
            "mode = ?, status = ?, model = ?, connection_id = ?, "
            "workspace_path = ?, worktree_path = ?, reasoning_effort = ?, "
            f"updated_at = ?, archived_at = ?{context_assignment}"
            f"{access_assignment}{preset_assignment} WHERE id = ?",
            values,
        )
        if cursor.rowcount != 1:
            raise KeyError(thread.id)

    def get(self, thread_id: str) -> Thread | None:
        row = self.connection.execute(
            f"{_SELECT} WHERE id = ?", (thread_id,)
        ).fetchone()
        return self._from_row(row) if row is not None else None

    def list_for_project(
        self,
        project_id: str,
        *,
        include_archived: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Thread]:
        archived_clause = "" if include_archived else "AND status <> 'archived'"
        rows = self.connection.execute(
            f"{_SELECT} WHERE project_id = ? "
            f"{archived_clause} ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        ).fetchall()
        return [self._from_row(row) for row in rows]

    def list_all(
        self,
        *,
        include_archived: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Thread]:
        archived_clause = "" if include_archived else "WHERE status <> 'archived'"
        rows = self.connection.execute(
            f"{_SELECT} {archived_clause} "
            "ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [self._from_row(row) for row in rows]

    def remove(self, thread_id: str) -> bool:
        cursor = self.connection.execute(
            "DELETE FROM threads WHERE id = ?", (thread_id,)
        )
        return cursor.rowcount == 1

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Thread:
        access_preset_available = "access_preset_override" in row.keys()
        context_window_available = "context_window" in row.keys()
        agent_preset_available = "agent_preset" in row.keys()
        return Thread(
            id=row["id"],
            project_id=row["project_id"],
            parent_thread_id=row["parent_thread_id"],
            title=row["title"],
            mode=ThreadMode(row["mode"]),
            status=ThreadStatus(row["status"]),
            model=row["model"],
            connection_id=row["connection_id"],
            reasoning_effort=row["reasoning_effort"],
            context_window=(
                row["context_window"] if context_window_available else None
            ),
            access_preset_override=(
                ExecutionAccessPreset(row["access_preset_override"])
                if access_preset_available and row["access_preset_override"] is not None
                else None
            ),
            workspace_path=row["workspace_path"],
            worktree_path=row["worktree_path"],
            agent_preset=row["agent_preset"] if agent_preset_available else None,
            created_at=load_required_datetime(row["created_at"]),
            updated_at=load_required_datetime(row["updated_at"]),
            archived_at=load_datetime(row["archived_at"]),
            queued=bool(row["queued"]),
            blocked=bool(row["blocked"]),
        )

    def _has_access_preset_column(self) -> bool:
        return any(
            row["name"] == "access_preset_override"
            for row in self.connection.execute("PRAGMA table_info(threads)")
        )

    def _has_agent_preset_column(self) -> bool:
        return any(
            row["name"] == "agent_preset"
            for row in self.connection.execute("PRAGMA table_info(threads)")
        )

    def _has_context_window_column(self) -> bool:
        return any(
            row["name"] == "context_window"
            for row in self.connection.execute("PRAGMA table_info(threads)")
        )
