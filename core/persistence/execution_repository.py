"""Persistence mappings for turns, items, and approvals."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable

from core.domain.approval import (
    Approval,
    ApprovalCategory,
    ApprovalGrant,
    ApprovalStatus,
)
from core.domain.execution_permission import ExecutionPermissionMode
from core.domain.execution_profile import ExecutionProfile
from core.domain.execution_security import ExecutionSecurityProfile
from core.domain.item import Item, ItemKind, ItemStatus
from core.domain.runtime_coordination import ExecutionClass
from core.domain.thread import Thread
from core.domain.turn import Turn, TurnExecutor, TurnStatus
from core.persistence.serde import (
    dump_datetime,
    dump_json,
    load_datetime,
    load_json,
    load_json_list,
    load_required_datetime,
)


class TurnRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def next_ordinal(self, thread_id: str) -> int:
        row = self.connection.execute(
            "SELECT COALESCE(MAX(ordinal), 0) + 1 FROM turns WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        return int(row[0])

    def add(self, turn: Turn) -> None:
        if not self._has_coordination_columns():
            self.connection.execute(
                "INSERT INTO turns (id, thread_id, ordinal, prompt, skill_ids_json, "
                "execution_profile_json, goal_id, status, stop_reason, "
                "error_code, error_message, started_at, completed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    turn.id,
                    turn.thread_id,
                    turn.ordinal,
                    turn.prompt,
                    dump_json(list(turn.skill_ids)),
                    (
                        dump_json(turn.execution_profile.to_dict())
                        if turn.execution_profile is not None
                        else None
                    ),
                    turn.goal_id,
                    turn.status.value,
                    turn.stop_reason,
                    turn.error_code,
                    turn.error_message,
                    dump_datetime(turn.started_at),
                    dump_datetime(turn.completed_at),
                ),
            )
            return
        columns = (
            "id, thread_id, ordinal, prompt, skill_ids_json, "
            "execution_profile_json, goal_id, status, stop_reason, "
            "error_code, error_message, started_at, completed_at, enqueued_at, "
            "execution_class, home_worker_id, execution_owner_id, "
            "execution_epoch, cancel_requested_at"
        )
        values: tuple[object, ...] = (
            turn.id,
            turn.thread_id,
            turn.ordinal,
            turn.prompt,
            dump_json(list(turn.skill_ids)),
            (
                dump_json(turn.execution_profile.to_dict())
                if turn.execution_profile is not None
                else None
            ),
            turn.goal_id,
            turn.status.value,
            turn.stop_reason,
            turn.error_code,
            turn.error_message,
            dump_datetime(turn.started_at),
            dump_datetime(turn.completed_at),
            dump_datetime(turn.enqueued_at),
            turn.execution_class.value,
            turn.home_worker_id,
            turn.execution_owner_id,
            turn.execution_epoch,
            dump_datetime(turn.cancel_requested_at),
        )
        if self._has_executor_column():
            columns += ", executor"
            values += (turn.executor.value,)
        if self._has_execution_permission_column():
            columns += ", execution_permission_mode"
            values += (
                (
                    turn.execution_permission_mode.value
                    if turn.execution_permission_mode is not None
                    else None
                ),
            )
        if self._has_execution_security_profile_column():
            columns += ", execution_security_profile_json"
            values += (
                (
                    dump_json(turn.execution_security_profile.to_dict())
                    if turn.execution_security_profile is not None
                    else None
                ),
            )
        placeholders = ", ".join("?" for _ in values)
        self.connection.execute(
            f"INSERT INTO turns ({columns}) VALUES ({placeholders})",
            values,
        )

    def get(self, turn_id: str) -> Turn | None:
        row = self.connection.execute(
            "SELECT * FROM turns WHERE id = ?", (turn_id,)
        ).fetchone()
        return self._from_row(row) if row is not None else None

    def update(self, turn: Turn) -> None:
        if not self._has_coordination_columns():
            cursor = self.connection.execute(
                "UPDATE turns SET execution_profile_json = ?, status = ?, "
                "stop_reason = ?, error_code = ?, error_message = ?, "
                "started_at = ?, completed_at = ? WHERE id = ?",
                (
                    (
                        dump_json(turn.execution_profile.to_dict())
                        if turn.execution_profile is not None
                        else None
                    ),
                    turn.status.value,
                    turn.stop_reason,
                    turn.error_code,
                    turn.error_message,
                    dump_datetime(turn.started_at),
                    dump_datetime(turn.completed_at),
                    turn.id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(turn.id)
            return
        cursor = self.connection.execute(
            "UPDATE turns SET execution_profile_json = ?, status = ?, "
            "stop_reason = ?, error_code = ?, "
            "error_message = ?, started_at = ?, completed_at = ?, "
            "home_worker_id = ?, execution_owner_id = ?, execution_epoch = ?, "
            "cancel_requested_at = ? "
            "WHERE id = ? AND execution_owner_id IS ? AND execution_epoch = ?",
            (
                (
                    dump_json(turn.execution_profile.to_dict())
                    if turn.execution_profile is not None
                    else None
                ),
                turn.status.value,
                turn.stop_reason,
                turn.error_code,
                turn.error_message,
                dump_datetime(turn.started_at),
                dump_datetime(turn.completed_at),
                turn.home_worker_id,
                turn.execution_owner_id,
                turn.execution_epoch,
                dump_datetime(turn.cancel_requested_at),
                turn.id,
                turn.execution_owner_id,
                turn.execution_epoch,
            ),
        )
        if cursor.rowcount != 1:
            row = self.connection.execute(
                "SELECT 1 FROM turns WHERE id = ?",
                (turn.id,),
            ).fetchone()
            if row is None:
                raise KeyError(turn.id)
            raise TurnWriteConflictError(f"Turn execution ownership changed: {turn.id}")

    def active_for_thread(self, thread_id: str) -> Turn | None:
        row = self.connection.execute(
            "SELECT * FROM turns WHERE thread_id = ? AND status IN "
            "('queued', 'running', 'waiting_approval') "
            "ORDER BY CASE status "
            "WHEN 'running' THEN 0 WHEN 'waiting_approval' THEN 0 ELSE 1 END, "
            "ordinal LIMIT 1",
            (thread_id,),
        ).fetchone()
        return self._from_row(row) if row is not None else None

    def executing_for_thread(self, thread_id: str) -> Turn | None:
        row = self.connection.execute(
            "SELECT * FROM turns WHERE thread_id = ? "
            "AND status IN ('running', 'waiting_approval') "
            "ORDER BY ordinal LIMIT 1",
            (thread_id,),
        ).fetchone()
        return self._from_row(row) if row is not None else None

    def another_works_beside(self, thread: Thread) -> bool:
        """Whether a Turn of another Thread is at work in this one's folder."""

        row = self.connection.execute(
            "SELECT 1 FROM turns JOIN threads ON threads.id = turns.thread_id "
            "WHERE threads.id <> ? AND threads.project_id = ? "
            "AND threads.worktree_path IS ? "
            "AND turns.status IN ('running', 'waiting_approval') LIMIT 1",
            (thread.id, thread.project_id, thread.worktree_path),
        ).fetchone()
        return row is not None

    def next_queued_for_thread(self, thread_id: str) -> Turn | None:
        row = self.connection.execute(
            "SELECT * FROM turns WHERE thread_id = ? AND status = 'queued' "
            "ORDER BY ordinal LIMIT 1",
            (thread_id,),
        ).fetchone()
        return self._from_row(row) if row is not None else None

    def list_active(self) -> list[Turn]:
        rows = self.connection.execute(
            "SELECT * FROM turns WHERE status IN "
            "('queued', 'running', 'waiting_approval') ORDER BY thread_id, ordinal"
        ).fetchall()
        return [self._from_row(row) for row in rows]

    def list_for_thread(
        self,
        thread_id: str,
        *,
        limit: int | None = None,
        offset: int = 0,
        state: str = "all",
    ) -> list[Turn]:
        filters = {
            "all": "",
            "active": " AND status IN ('queued', 'running', 'waiting_approval')",
            "executing": " AND status IN ('running', 'waiting_approval')",
        }
        if state not in filters or offset < 0 or (limit is not None and limit < 1):
            raise ValueError("Invalid Turn page")
        order = (
            "CASE status WHEN 'running' THEN 0 WHEN 'waiting_approval' THEN 0 ELSE 1 END, ordinal"
            if state == "active"
            else "ordinal"
        )
        query = (
            "SELECT * FROM turns WHERE thread_id = ? AND rewound_by IS NULL"
            + filters[state]
            + " ORDER BY "
            + order
        )
        arguments = [thread_id]
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            arguments.extend((limit, offset))
        rows = self.connection.execute(query, arguments).fetchall()
        return [self._from_row(row) for row in rows]

    def set_rewound(self, thread_id: str, from_ordinal: int, rewind_id: str) -> None:
        """Take a Thread's Turns from this one on out of its conversation."""

        self.connection.execute(
            "UPDATE turns SET rewound_by = ? "
            "WHERE thread_id = ? AND ordinal >= ? AND rewound_by IS NULL",
            (rewind_id, thread_id, from_ordinal),
        )

    def drop_from_conversation(self, turn_ids: Iterable[str]) -> None:
        """For Turns the Session file no longer has."""

        self.connection.executemany(
            "UPDATE turns SET rewound_by = 'session_file' WHERE id = ?",
            [(turn_id,) for turn_id in turn_ids],
        )

    def undo_rewound(self, thread_id: str, rewind_id: str) -> None:
        self.connection.execute(
            "UPDATE turns SET rewound_by = NULL WHERE thread_id = ? AND rewound_by = ?",
            (thread_id, rewind_id),
        )

    def list_for_goal(self, thread_id: str, goal_id: str) -> list[Turn]:
        rows = self.connection.execute(
            "SELECT * FROM turns WHERE thread_id = ? AND goal_id = ? ORDER BY ordinal",
            (thread_id, goal_id),
        ).fetchall()
        return [self._from_row(row) for row in rows]

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Turn:
        coordination_available = "execution_epoch" in row.keys()
        executor_available = "executor" in row.keys()
        execution_permission_available = "execution_permission_mode" in row.keys()
        execution_security_available = "execution_security_profile_json" in row.keys()
        return Turn(
            id=row["id"],
            thread_id=row["thread_id"],
            ordinal=row["ordinal"],
            prompt=row["prompt"],
            skill_ids=tuple(load_json_list(row["skill_ids_json"])),
            execution_profile=ExecutionProfile.from_dict(
                load_json(row["execution_profile_json"])
                if row["execution_profile_json"] is not None
                else None
            ),
            execution_permission_mode=(
                ExecutionPermissionMode(row["execution_permission_mode"])
                if execution_permission_available
                and row["execution_permission_mode"] is not None
                else None
            ),
            execution_security_profile=(
                _load_execution_security_profile(row["execution_security_profile_json"])
                if execution_security_available
                and row["execution_security_profile_json"] is not None
                else None
            ),
            goal_id=row["goal_id"],
            executor=(
                TurnExecutor(row["executor"])
                if executor_available
                else TurnExecutor.AGENT
            ),
            status=TurnStatus(row["status"]),
            stop_reason=row["stop_reason"],
            error_code=row["error_code"],
            error_message=row["error_message"],
            execution_class=(
                ExecutionClass(row["execution_class"])
                if coordination_available
                else ExecutionClass.INTERACTIVE
            ),
            home_worker_id=(row["home_worker_id"] if coordination_available else None),
            execution_owner_id=(
                row["execution_owner_id"] if coordination_available else None
            ),
            execution_epoch=(
                int(row["execution_epoch"]) if coordination_available else 0
            ),
            enqueued_at=load_required_datetime(
                row["enqueued_at"] if coordination_available else "1970-01-01T00:00:00Z"
            ),
            cancel_requested_at=(
                load_datetime(row["cancel_requested_at"])
                if coordination_available
                else None
            ),
            started_at=load_datetime(row["started_at"]),
            completed_at=load_datetime(row["completed_at"]),
        )

    def _has_coordination_columns(self) -> bool:
        return any(
            row["name"] == "execution_epoch"
            for row in self.connection.execute("PRAGMA table_info(turns)")
        )

    def _has_executor_column(self) -> bool:
        return any(
            row["name"] == "executor"
            for row in self.connection.execute("PRAGMA table_info(turns)")
        )

    def _has_execution_permission_column(self) -> bool:
        return any(
            row["name"] == "execution_permission_mode"
            for row in self.connection.execute("PRAGMA table_info(turns)")
        )

    def _has_execution_security_profile_column(self) -> bool:
        return any(
            row["name"] == "execution_security_profile_json"
            for row in self.connection.execute("PRAGMA table_info(turns)")
        )


class TurnWriteConflictError(RuntimeError):
    """A stale worker attempted to mutate a Turn after its fence changed."""


def _load_execution_security_profile(raw: str) -> ExecutionSecurityProfile:
    """Decode a present snapshot or reject the row instead of failing open."""

    try:
        profile = ExecutionSecurityProfile.from_dict(load_json(raw))
    except (TypeError, ValueError) as exc:
        raise ValueError("persisted execution security profile is invalid") from exc
    if profile is None:
        raise ValueError("persisted execution security profile is invalid")
    return profile


class ItemRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def next_ordinal(self, turn_id: str) -> int:
        row = self.connection.execute(
            "SELECT COALESCE(MAX(ordinal), 0) + 1 FROM items WHERE turn_id = ?",
            (turn_id,),
        ).fetchone()
        return int(row[0])

    def add(self, item: Item) -> None:
        self.connection.execute(
            "INSERT INTO items (id, thread_id, turn_id, ordinal, kind, status, "
            "summary, payload_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item.id,
                item.thread_id,
                item.turn_id,
                item.ordinal,
                item.kind.value,
                item.status.value,
                item.summary,
                dump_json(item.payload),
                dump_datetime(item.created_at),
                dump_datetime(item.updated_at),
            ),
        )

    def get(self, item_id: str) -> Item | None:
        row = self.connection.execute(
            "SELECT * FROM items WHERE id = ?", (item_id,)
        ).fetchone()
        return self._from_row(row) if row is not None else None

    def update(self, item: Item) -> None:
        cursor = self.connection.execute(
            "UPDATE items SET status = ?, summary = ?, payload_json = ?, "
            "updated_at = ? WHERE id = ?",
            (
                item.status.value,
                item.summary,
                dump_json(item.payload),
                dump_datetime(item.updated_at),
                item.id,
            ),
        )
        if cursor.rowcount != 1:
            raise KeyError(item.id)

    def list_active_for_turn(self, turn_id: str) -> list[Item]:
        rows = self.connection.execute(
            "SELECT * FROM items WHERE turn_id = ? AND status IN "
            "('pending', 'in_progress') ORDER BY ordinal",
            (turn_id,),
        ).fetchall()
        return [self._from_row(row) for row in rows]

    def conversation_count(self, thread_id: str) -> int:
        row = self.connection.execute(
            "SELECT COUNT(*) FROM items JOIN turns ON turns.id = items.turn_id "
            "WHERE items.thread_id = ? AND turns.rewound_by IS NULL "
            "AND items.kind IN ('user_message', 'assistant_message')",
            (thread_id,),
        ).fetchone()
        return int(row[0])

    def find_user_message_by_message_id(
        self,
        thread_id: str,
        message_id: str,
    ) -> Item | None:
        row = self.connection.execute(
            "SELECT * FROM items WHERE thread_id = ? "
            "AND kind = 'user_message' "
            "AND json_extract(payload_json, '$.messageId') = ? "
            "ORDER BY created_at, id LIMIT 1",
            (thread_id, message_id),
        ).fetchone()
        return self._from_row(row) if row is not None else None

    def conversation_before(self, thread_id: str, turn_ordinal: int) -> list[Item]:
        rows = self.connection.execute(
            "SELECT items.* FROM items JOIN turns ON turns.id = items.turn_id "
            "WHERE items.thread_id = ? AND turns.ordinal < ? "
            "AND turns.rewound_by IS NULL "
            "AND items.kind IN ('user_message', 'assistant_message') "
            "AND items.status = 'completed' "
            "ORDER BY turns.ordinal, items.ordinal",
            (thread_id, turn_ordinal),
        ).fetchall()
        return [self._from_row(row) for row in rows]

    def conversation_for_thread(self, thread_id: str) -> list[Item]:
        rows = self.connection.execute(
            "SELECT items.* FROM items JOIN turns ON turns.id = items.turn_id "
            "WHERE items.thread_id = ? AND turns.rewound_by IS NULL "
            "AND items.kind IN ('user_message', 'assistant_message') "
            "AND items.status = 'completed' "
            "ORDER BY turns.ordinal, items.ordinal",
            (thread_id,),
        ).fetchall()
        return [self._from_row(row) for row in rows]

    def list_for_turn(self, turn_id: str) -> list[Item]:
        rows = self.connection.execute(
            "SELECT * FROM items WHERE turn_id = ? ORDER BY ordinal", (turn_id,)
        ).fetchall()
        return [self._from_row(row) for row in rows]

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Item:
        return Item(
            id=row["id"],
            thread_id=row["thread_id"],
            turn_id=row["turn_id"],
            ordinal=row["ordinal"],
            kind=ItemKind(row["kind"]),
            status=ItemStatus(row["status"]),
            summary=row["summary"],
            payload=load_json(row["payload_json"]),
            created_at=load_required_datetime(row["created_at"]),
            updated_at=load_required_datetime(row["updated_at"]),
        )


class ApprovalRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def add(self, approval: Approval) -> None:
        self.connection.execute(
            "INSERT INTO approvals (id, thread_id, turn_id, item_id, category, status, "
            "request_json, decision_json, requested_at, resolved_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                approval.id,
                approval.thread_id,
                approval.turn_id,
                approval.item_id,
                approval.category.value,
                approval.status.value,
                dump_json(approval.request),
                dump_json(approval.decision) if approval.decision is not None else None,
                dump_datetime(approval.requested_at),
                dump_datetime(approval.resolved_at),
            ),
        )

    def get(self, approval_id: str) -> Approval | None:
        row = self.connection.execute(
            "SELECT * FROM approvals WHERE id = ?", (approval_id,)
        ).fetchone()
        return self._from_row(row) if row is not None else None

    def update(self, approval: Approval) -> None:
        cursor = self.connection.execute(
            "UPDATE approvals SET status = ?, decision_json = ?, resolved_at = ? "
            "WHERE id = ?",
            (
                approval.status.value,
                dump_json(approval.decision) if approval.decision is not None else None,
                dump_datetime(approval.resolved_at),
                approval.id,
            ),
        )
        if cursor.rowcount != 1:
            raise KeyError(approval.id)

    def resolve_pending(self, approval: Approval) -> bool:
        """Resolve one pending approval with a compare-and-swap transition.

        ``pending`` is the approval state machine's natural compare token:
        terminal decisions are immutable, so a separate mutable version column
        would add state without strengthening the invariant.  Callers must run
        this method inside the same write transaction as the related Item,
        Turn, Thread, and event-log updates.
        """

        if approval.status is ApprovalStatus.PENDING:
            raise ValueError("resolve_pending requires a terminal approval")
        cursor = self.connection.execute(
            "UPDATE approvals SET status = ?, decision_json = ?, resolved_at = ? "
            "WHERE id = ? AND status = 'pending'",
            (
                approval.status.value,
                dump_json(approval.decision) if approval.decision is not None else None,
                dump_datetime(approval.resolved_at),
                approval.id,
            ),
        )
        return cursor.rowcount == 1

    def list_for_turn(self, turn_id: str) -> list[Approval]:
        rows = self.connection.execute(
            "SELECT * FROM approvals WHERE turn_id = ? ORDER BY requested_at, id",
            (turn_id,),
        ).fetchall()
        return [self._from_row(row) for row in rows]

    def pending_for_turn(self, turn_id: str) -> list[Approval]:
        rows = self.connection.execute(
            "SELECT * FROM approvals WHERE turn_id = ? AND status = 'pending' "
            "ORDER BY requested_at, id",
            (turn_id,),
        ).fetchall()
        return [self._from_row(row) for row in rows]

    def list_pending(self, *, limit: int = 50) -> list[Approval]:
        """Pending approvals across every Thread, oldest first."""

        rows = self.connection.execute(
            "SELECT * FROM approvals WHERE status = 'pending' "
            "ORDER BY requested_at, id LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
        return [self._from_row(row) for row in rows]

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Approval:
        return Approval(
            id=row["id"],
            thread_id=row["thread_id"],
            turn_id=row["turn_id"],
            item_id=row["item_id"],
            category=ApprovalCategory(row["category"]),
            status=ApprovalStatus(row["status"]),
            request=load_json(row["request_json"]),
            decision=load_json(row["decision_json"])
            if row["decision_json"] is not None
            else None,
            requested_at=load_required_datetime(row["requested_at"]),
            resolved_at=load_datetime(row["resolved_at"]),
        )


class ApprovalGrantRepository:
    """Persist Session grants shared by every worker for one Thread.

    A scoped grant is stored in the ``tool_name`` column as the tool name, a
    unit separator and its scope keys as JSON. The schema stays as it was,
    and a release that predates scopes reads such a row as a different tool,
    so it asks again instead of treating the grant as the whole tool.
    """

    _SCOPE_SEPARATOR = "\x1f"

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def allows(self, thread_id: str, tool_name: str) -> bool:
        """Whether a whole-tool grant exists for ``tool_name``."""

        row = self.connection.execute(
            "SELECT 1 FROM approval_grants WHERE thread_id = ? AND tool_name = ?",
            (thread_id, tool_name),
        ).fetchone()
        return row is not None

    def add_if_absent(self, grant: ApprovalGrant) -> bool:
        cursor = self.connection.execute(
            "INSERT INTO approval_grants ("
            "thread_id, tool_name, source_approval_id, granted_at"
            ") VALUES (?, ?, ?, ?) "
            "ON CONFLICT(thread_id, tool_name) DO NOTHING",
            (
                grant.thread_id,
                self._encode(grant),
                grant.source_approval_id,
                dump_datetime(grant.granted_at),
            ),
        )
        return cursor.rowcount == 1

    def list_for_thread(self, thread_id: str) -> list[ApprovalGrant]:
        rows = self.connection.execute(
            "SELECT * FROM approval_grants "
            "WHERE thread_id = ? ORDER BY granted_at, tool_name",
            (thread_id,),
        ).fetchall()
        return [self._from_row(row) for row in rows]

    @classmethod
    def _encode(cls, grant: ApprovalGrant) -> str:
        if not grant.scopes:
            return grant.tool_name
        return (
            grant.tool_name
            + cls._SCOPE_SEPARATOR
            + json.dumps(list(grant.scopes), ensure_ascii=True)
        )

    @classmethod
    def _from_row(cls, row: sqlite3.Row) -> ApprovalGrant:
        tool_name, separator, encoded = row["tool_name"].partition(cls._SCOPE_SEPARATOR)
        scopes: tuple[str, ...] = ()
        if separator:
            try:
                decoded = json.loads(encoded)
            except ValueError:
                decoded = None
            if isinstance(decoded, list) and all(
                isinstance(scope, str) and scope for scope in decoded
            ):
                scopes = tuple(decoded)
            else:
                # Unreadable scopes must not widen into a whole-tool grant.
                scopes = ("unreadable:" + encoded,)
        return ApprovalGrant(
            thread_id=row["thread_id"],
            tool_name=tool_name,
            source_approval_id=row["source_approval_id"],
            granted_at=load_required_datetime(row["granted_at"]),
            scopes=scopes,
        )
