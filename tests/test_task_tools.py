"""Task-board tools: durable tasks with status, owner and blockers."""

from __future__ import annotations

import asyncio
import json

import pytest

from core.harness.tasks import TaskStore
from core.harness.tools.tasks import (
    TaskCreateTool,
    TaskGetTool,
    TaskListTool,
    TaskUpdateTool,
)


def _tools(tmp_path):
    store = TaskStore(tmp_path)
    return (
        store,
        TaskCreateTool(store),
        TaskGetTool(store),
        TaskListTool(store),
        TaskUpdateTool(store),
    )


@pytest.mark.asyncio
async def test_create_get_list_update_and_delete(tmp_path):
    store, create, get, list_tasks, update = _tools(tmp_path)

    created = await create.execute(subject="Ship it", description="Cut a release")
    assert created == "Task #1 created: Ship it"

    fetched = json.loads(await get.execute(task_id="1"))
    assert fetched["task"]["subject"] == "Ship it"
    assert fetched["task"]["status"] == "pending"

    assert await list_tasks.execute() == "#1 [pending] Ship it"

    updated = await update.execute(task_id="1", status="in_progress", owner="me")
    assert updated == "Task #1 updated: status, owner."
    assert await list_tasks.execute() == "#1 [in_progress] Ship it (me)"

    assert await update.execute(task_id="1", status="deleted") == "Task #1 deleted."
    assert await list_tasks.execute() == "No tasks."

    reloaded = TaskStore(tmp_path)
    assert await reloaded.list() == []
    assert store.path.is_file()


@pytest.mark.asyncio
async def test_tasks_persist_across_store_instances(tmp_path):
    _, create, _, _, update = _tools(tmp_path)
    await create.execute(subject="Persist", description="Keep me")
    await update.execute(task_id="1", status="completed")

    reloaded = TaskStore(tmp_path)
    tasks = await reloaded.list()
    assert [(task.id, task.subject, task.status) for task in tasks] == [
        ("1", "Persist", "completed")
    ]


@pytest.mark.asyncio
async def test_blockers_are_hidden_once_completed(tmp_path):
    _, create, _, list_tasks, update = _tools(tmp_path)
    await create.execute(subject="First", description="Do this first")
    await create.execute(subject="Second", description="Depends on first")
    await update.execute(task_id="2", add_blocked_by=["1"])

    assert await list_tasks.execute() == (
        "#1 [pending] First\n#2 [pending] Second [blocked by #1]"
    )

    await update.execute(task_id="1", status="completed")
    assert await list_tasks.execute() == ("#1 [completed] First\n#2 [pending] Second")


@pytest.mark.asyncio
async def test_unknown_task_and_status_are_reported(tmp_path):
    _, create, get, _, update = _tools(tmp_path)

    assert await get.execute(task_id="99") == "Task #99 not found."
    assert await update.execute(task_id="99", status="completed") == (
        "Task #99 not found."
    )

    await create.execute(subject="One", description="One")
    assert await update.execute(task_id="1", status="bogus") == (
        "Error: invalid task status: 'bogus'"
    )


@pytest.mark.asyncio
async def test_deleting_a_task_removes_it_from_dependencies(tmp_path):
    _, create, _, _, update = _tools(tmp_path)
    await create.execute(subject="First", description="One")
    await create.execute(subject="Second", description="Two")
    await update.execute(task_id="2", add_blocked_by=["1"])
    await update.execute(task_id="1", status="deleted")

    store = TaskStore(tmp_path)
    second = await store.get("2")
    assert second is not None
    assert second.blocked_by == []


@pytest.mark.asyncio
async def test_concurrent_creates_get_unique_ids(tmp_path):
    _, create, _, list_tasks, _ = _tools(tmp_path)
    await asyncio.gather(
        *(
            create.execute(subject=f"Task {index}", description="work")
            for index in range(10)
        )
    )

    tasks = (await list_tasks.execute()).splitlines()
    assert len(tasks) == 10
    assert len({line.split()[0] for line in tasks}) == 10


@pytest.mark.asyncio
async def test_a_corrupt_board_starts_empty(tmp_path):
    path = tmp_path / ".deepcode" / "tasks.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")

    _, create, _, list_tasks, _ = _tools(tmp_path)
    assert await list_tasks.execute() == "No tasks."
    assert await create.execute(subject="Recovered", description="work") == (
        "Task #1 created: Recovered"
    )


@pytest.mark.asyncio
async def test_metadata_merge_and_delete(tmp_path):
    store, create, get, _, update = _tools(tmp_path)
    await create.execute(subject="Meta", description="work", metadata={"a": 1, "b": 2})
    await update.execute(task_id="1", metadata={"b": None, "c": 3})

    task = await store.get("1")
    assert task is not None
    assert task.metadata == {"a": 1, "c": 3}
    assert json.loads(await get.execute(task_id="1"))["task"]["metadata"] == {
        "a": 1,
        "c": 3,
    }
