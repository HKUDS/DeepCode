"""Workspace-scoped task board for work that outlives one model reply.

``update_plan`` is a single checklist replaced on every call. A task board is
different: each task has an id, a status, an owner, and dependency edges, so a
long piece of work can be split, claimed, blocked and resumed across turns.

Tasks persist in ``<workspace>/.deepcode/tasks.json``. Writes are atomic and
the file is re-read on first use, so a resumed session sees the same board.
The store never runs anything; it is a small piece of durable state, not a
job runner.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

_TASKS_SUBDIR = ".deepcode"
_TASKS_FILE = "tasks.json"
_STATUSES = ("pending", "in_progress", "completed")
_DELETED = "deleted"


@dataclass(slots=True)
class Task:
    id: str
    subject: str
    description: str
    active_form: str = ""
    status: str = "pending"
    owner: str = ""
    blocks: list[str] = field(default_factory=list)
    blocked_by: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class TaskStore:
    """Durable, workspace-scoped task board."""

    def __init__(self, workspace: str | Path) -> None:
        self._path = Path(workspace) / _TASKS_SUBDIR / _TASKS_FILE
        self._lock = asyncio.Lock()
        self._loaded = False
        self._next_id = 1
        self._tasks: dict[str, Task] = {}

    @property
    def path(self) -> Path:
        return self._path

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        tasks = raw.get("tasks")
        if isinstance(tasks, list):
            for item in tasks:
                task = self._from_dict(item)
                if task is not None:
                    self._tasks[task.id] = task
        next_id = raw.get("next_id")
        if isinstance(next_id, int) and next_id > 0:
            self._next_id = max(next_id, self._max_numeric_id() + 1)
        else:
            self._next_id = self._max_numeric_id() + 1

    def _max_numeric_id(self) -> int:
        numeric = [
            int(task_id)
            for task_id in self._tasks
            if task_id.isdigit() and int(task_id) > 0
        ]
        return max(numeric, default=0)

    @staticmethod
    def _from_dict(item: Any) -> Task | None:
        if not isinstance(item, dict):
            return None
        task_id = item.get("id")
        subject = item.get("subject")
        description = item.get("description")
        if not isinstance(task_id, str) or not task_id:
            return None
        if not isinstance(subject, str) or not isinstance(description, str):
            return None
        status = item.get("status")
        if status not in _STATUSES:
            status = "pending"
        blocks = item.get("blocks")
        blocked_by = item.get("blocked_by")
        metadata = item.get("metadata")
        return Task(
            id=task_id,
            subject=subject,
            description=description,
            active_form=str(item.get("active_form") or ""),
            status=status,
            owner=str(item.get("owner") or ""),
            blocks=[str(value) for value in blocks] if isinstance(blocks, list) else [],
            blocked_by=(
                [str(value) for value in blocked_by]
                if isinstance(blocked_by, list)
                else []
            ),
            metadata=metadata if isinstance(metadata, dict) else {},
        )

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "next_id": self._next_id,
            "tasks": [
                asdict(task)
                for task in sorted(
                    self._tasks.values(),
                    key=lambda value: (len(value.id), value.id),
                )
            ],
        }
        temporary = self._path.with_name(self._path.name + ".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temporary, self._path)

    async def create(
        self,
        *,
        subject: str,
        description: str,
        active_form: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> Task:
        async with self._lock:
            self._load()
            task_id = str(self._next_id)
            self._next_id += 1
            task = Task(
                id=task_id,
                subject=subject.strip(),
                description=description.strip(),
                active_form=active_form.strip(),
                metadata=dict(metadata or {}),
            )
            self._tasks[task_id] = task
            self._save()
            return task

    async def get(self, task_id: str) -> Task | None:
        async with self._lock:
            self._load()
            return self._tasks.get(str(task_id))

    async def list(self) -> list[Task]:
        async with self._lock:
            self._load()
            return sorted(
                self._tasks.values(),
                key=lambda value: (len(value.id), value.id),
            )

    async def update(
        self, task_id: str, **changes: Any
    ) -> tuple[Task | None, list[str]]:
        async with self._lock:
            self._load()
            task = self._tasks.get(str(task_id))
            if task is None:
                return None, []

            updated: list[str] = []
            status = changes.get("status")
            if status is not None:
                status = str(status)
                if status == _DELETED:
                    del self._tasks[task.id]
                    for other in self._tasks.values():
                        other.blocks = [
                            value for value in other.blocks if value != task.id
                        ]
                        other.blocked_by = [
                            value for value in other.blocked_by if value != task.id
                        ]
                    self._save()
                    return None, ["deleted"]
                if status not in _STATUSES:
                    raise ValueError(f"invalid task status: {status!r}")
                if task.status != status:
                    task.status = status
                    updated.append("status")

            for field_name in ("subject", "description", "active_form", "owner"):
                value = changes.get(field_name)
                if value is None:
                    continue
                text = str(value).strip()
                if getattr(task, field_name) != text:
                    setattr(task, field_name, text)
                    updated.append(field_name)

            metadata = changes.get("metadata")
            if isinstance(metadata, dict):
                for key, value in metadata.items():
                    if value is None:
                        if key in task.metadata:
                            del task.metadata[key]
                            if "metadata" not in updated:
                                updated.append("metadata")
                    elif task.metadata.get(key) != value:
                        task.metadata[key] = value
                        if "metadata" not in updated:
                            updated.append("metadata")

            for field_name, target in (
                ("add_blocks", "blocks"),
                ("add_blocked_by", "blocked_by"),
            ):
                values = changes.get(field_name)
                if not isinstance(values, list):
                    continue
                current = getattr(task, target)
                for value in values:
                    value = str(value)
                    if value and value not in current:
                        current.append(value)
                        if field_name not in updated:
                            updated.append(field_name)

            if updated:
                self._save()
            return task, updated


__all__ = ["Task", "TaskStore"]
