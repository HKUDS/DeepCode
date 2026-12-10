"""Task-board tools: create, read, list and update durable tasks.

These complement ``update_plan``: the plan is one checklist for the current
turn, while the task board is a set of durable items with ids, statuses,
owners and dependency edges. The board lives in the workspace, so a resumed
session can pick the work back up.
"""

from __future__ import annotations

import json
from typing import Any

from core.agent_runtime.tools.base import Tool, tool_parameters
from core.harness.tasks import Task, TaskStore

_STATUSES = ("pending", "in_progress", "completed", "deleted")


def _task_json(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "subject": task.subject,
        "description": task.description,
        "active_form": task.active_form,
        "status": task.status,
        "owner": task.owner,
        "blocks": list(task.blocks),
        "blocked_by": list(task.blocked_by),
        "metadata": dict(task.metadata),
    }


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "subject": {
                "type": "string",
                "description": "A brief title for the task.",
            },
            "description": {
                "type": "string",
                "description": "What needs to be done.",
            },
            "active_form": {
                "type": "string",
                "description": (
                    "Present-continuous form shown while in progress, e.g. "
                    '"Running tests".'
                ),
            },
            "metadata": {
                "type": "object",
                "description": "Arbitrary metadata to attach to the task.",
            },
        },
        "required": ["subject", "description"],
    }
)
class TaskCreateTool(Tool):
    """Create a durable task on the workspace board."""

    def __init__(self, store: TaskStore) -> None:
        self._store = store

    @property
    def name(self) -> str:
        return "task_create"

    @property
    def description(self) -> str:
        return (
            "Create a task on the workspace task board. Use it for multi-step "
            "work that should survive compaction or a resumed session; the "
            "board records an id, status, owner and dependency edges. Returns "
            "the new task id."
        )

    async def execute(self, **kwargs: Any) -> Any:
        subject = str(kwargs.get("subject") or "").strip()
        description = str(kwargs.get("description") or "").strip()
        if not subject:
            return "Error: subject is required."
        if not description:
            return "Error: description is required."
        metadata = kwargs.get("metadata")
        task = await self._store.create(
            subject=subject,
            description=description,
            active_form=str(kwargs.get("active_form") or ""),
            metadata=metadata if isinstance(metadata, dict) else None,
        )
        return f"Task #{task.id} created: {task.subject}"


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "string",
                "description": "The id of the task to retrieve.",
            },
        },
        "required": ["task_id"],
    }
)
class TaskGetTool(Tool):
    """Read one task by id."""

    def __init__(self, store: TaskStore) -> None:
        self._store = store

    @property
    def name(self) -> str:
        return "task_get"

    @property
    def description(self) -> str:
        return "Retrieve one task from the workspace task board by id."

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        task_id = str(kwargs.get("task_id") or "").strip()
        if not task_id:
            return "Error: task_id is required."
        task = await self._store.get(task_id)
        if task is None:
            return f"Task #{task_id} not found."
        return json.dumps({"task": _task_json(task)}, ensure_ascii=False)


@tool_parameters(
    {
        "type": "object",
        "properties": {},
        "required": [],
    }
)
class TaskListTool(Tool):
    """List the tasks on the workspace board."""

    def __init__(self, store: TaskStore) -> None:
        self._store = store

    @property
    def name(self) -> str:
        return "task_list"

    @property
    def description(self) -> str:
        return (
            "List tasks on the workspace board with their status, owner and "
            "unresolved blockers."
        )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        tasks = await self._store.list()
        if not tasks:
            return "No tasks."
        completed = {task.id for task in tasks if task.status == "completed"}
        lines = []
        for task in tasks:
            owner = f" ({task.owner})" if task.owner else ""
            blockers = [value for value in task.blocked_by if value not in completed]
            blocked = (
                f" [blocked by {', '.join(f'#{value}' for value in blockers)}]"
                if blockers
                else ""
            )
            lines.append(f"#{task.id} [{task.status}] {task.subject}{owner}{blocked}")
        return "\n".join(lines)


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "string",
                "description": "The id of the task to update.",
            },
            "subject": {
                "type": "string",
                "description": "New subject for the task.",
            },
            "description": {
                "type": "string",
                "description": "New description for the task.",
            },
            "active_form": {
                "type": "string",
                "description": "New present-continuous form for the task.",
            },
            "status": {
                "type": "string",
                "enum": list(_STATUSES),
                "description": (
                    "New status; 'deleted' removes the task from the board."
                ),
            },
            "owner": {
                "type": "string",
                "description": "New owner for the task.",
            },
            "add_blocks": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Task ids that this task blocks.",
            },
            "add_blocked_by": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Task ids that block this task.",
            },
            "metadata": {
                "type": "object",
                "description": (
                    "Metadata keys to merge. Set a key to null to delete it."
                ),
            },
        },
        "required": ["task_id"],
    }
)
class TaskUpdateTool(Tool):
    """Update a task's text, status, owner or dependency edges."""

    def __init__(self, store: TaskStore) -> None:
        self._store = store

    @property
    def name(self) -> str:
        return "task_update"

    @property
    def description(self) -> str:
        return (
            "Update a task on the workspace board: text, status, owner, "
            "dependency edges or metadata. status='deleted' removes it."
        )

    async def execute(self, **kwargs: Any) -> Any:
        task_id = str(kwargs.get("task_id") or "").strip()
        if not task_id:
            return "Error: task_id is required."
        changes = {
            key: kwargs[key]
            for key in (
                "subject",
                "description",
                "active_form",
                "status",
                "owner",
                "add_blocks",
                "add_blocked_by",
                "metadata",
            )
            if key in kwargs
        }
        try:
            task, updated = await self._store.update(task_id, **changes)
        except ValueError as exc:
            return f"Error: {exc}"
        if task is None:
            if "deleted" in updated:
                return f"Task #{task_id} deleted."
            return f"Task #{task_id} not found."
        if not updated:
            return f"Task #{task_id} is unchanged."
        return f"Task #{task_id} updated: {', '.join(updated)}."


__all__ = [
    "TaskCreateTool",
    "TaskGetTool",
    "TaskListTool",
    "TaskUpdateTool",
]
