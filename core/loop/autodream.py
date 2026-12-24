"""autodream — background consolidation of the agent's persistent memory (P3).

Over many sessions the memory under ``<workspace>/.deepcode/memory/`` drifts:
duplicate notes, stale facts, a MEMORY.md index that no longer matches the
files. autodream is a focused, off-the-critical-path agent pass that tidies
it — merge duplicates, drop the stale, keep MEMORY.md a tight index — using
the same ``memory`` tool the agent writes with.

Scope discipline (the plan's "沙箱强制写作用域"): the pass is driven by a
prompt that confines it to the memory tool, and — because the memory
directory lives inside the workspace — the P1 permission engine already
governs every write. It is a single agent turn (not a test-backed LoopTask):
memory tidiness has no test oracle, so there is nothing to backpressure on; a
before/after note-count check is the only mechanical signal we keep.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from core.agent_setup import build_agent_session
from core.events import UserInput
from core.harness.hooks.trust import ProjectHookApproval
from core.harness.memory import consolidate_pointer_index, memory_dir
from core.loop import autodream_safety as safety

_CONSOLIDATE_PROMPT = (
    "Consolidate your persistent memory. Use ONLY the `memory` tool — do not "
    "touch any other files. Steps: (1) `memory list`, then `memory read` each "
    "note; (2) merge duplicates and near-duplicates into a single note; "
    "(3) delete stale, obviously-wrong, or superseded notes; (4) rewrite "
    "`MEMORY.md` so it is a short, accurate index of the notes that remain. "
    "Keep every durable fact; only remove redundancy and staleness. Reply "
    "with a one-line summary of what you changed."
)


@dataclass
class AutodreamResult:
    ran: bool
    notes_before: int
    notes_after: int
    summary: str
    # Whether the deterministic pointer-index pass changed MEMORY.md after the
    # model pass (see core.harness.memory.consolidate_pointer_index).
    index_consolidated: bool = False
    # Safety envelope facts: the kept backup, what changed, and whether this
    # was a no-write preview.
    backup: str | None = None
    changes: dict[str, list[str]] | None = None
    preview: bool = False


def _note_count(workspace: str) -> int:
    d = memory_dir(workspace)
    if not d.is_dir():
        return 0
    return sum(1 for p in d.iterdir() if p.is_file() and p.name != safety.LOCK_NAME)


async def consolidate_memory(
    workspace: str,
    *,
    model: str | None = None,
    connection_id: str | None = None,
    reasoning_effort: str | None = None,
    max_iterations: int = 20,
    prompt_runner: Callable[[str], Awaitable[tuple[str, str]]] | None = None,
    preview: bool = False,
) -> AutodreamResult:
    """Run one memory-consolidation pass over ``workspace``.

    A no-op (``ran=False``) when there is nothing stored yet.
    """
    before = _note_count(workspace)
    if before == 0:
        return AutodreamResult(False, 0, 0, "no memory to consolidate")

    directory = memory_dir(workspace)
    lock = safety.acquire_lock(directory)
    if lock is None:
        return AutodreamResult(
            False, before, before, "another consolidation is already running"
        )
    before_snapshot = safety.snapshot(directory, keep=not preview)
    prompt = _CONSOLIDATE_PROMPT
    if preview:
        prompt = (
            "PREVIEW ONLY: do not modify any file. Read the memory and reply "
            "with the consolidation plan you would apply.\n\n" + prompt
        )
    if prompt_runner is not None:
        try:
            _stop_reason, final_text = await prompt_runner(prompt)
            summary = final_text
        except BaseException:
            safety.restore(before_snapshot, directory)
            safety.release(lock)
            raise
    else:
        # This direct pass has no Project, hence no hook approval to check:
        # it runs the user's own hooks but never the project's.
        summary = ""
        session = None
        try:
            session, _model, _engine = build_agent_session(
                workspace=workspace,
                model=model,
                connection_id=connection_id,
                reasoning_effort=reasoning_effort,
                max_iterations=max_iterations,
                project_hook_approval=ProjectHookApproval(None),
            )
            async for event in session.run_stream(UserInput(text=prompt)):
                if event.msg.type == "task_complete":
                    summary = event.msg.final_text or ""
        except BaseException:
            safety.restore(before_snapshot, directory)
            safety.release(lock)
            raise
        finally:
            if session is not None:
                await session.aclose()

    try:
        index_consolidated = False
        if not preview:
            index_consolidated = consolidate_pointer_index(workspace)
        changes = safety.diff(before_snapshot, directory)
        if preview:
            safety.restore(before_snapshot, directory)
    finally:
        safety.prune_backups(directory)
        safety.release(lock)
    first_line = summary.strip().splitlines()[:1]
    summary = first_line[0] if first_line else ""

    # Deterministic follow-up: if the model left a pointer index, de-duplicate
    # it, add pointers for orphaned topic files and enforce the caps. A prose
    # index is left exactly as the model wrote it.
    return AutodreamResult(
        ran=True,
        notes_before=before,
        notes_after=_note_count(workspace),
        summary=summary[:200],
        index_consolidated=index_consolidated,
        backup=str(before_snapshot.backup) if before_snapshot.backup else None,
        changes=changes,
        preview=preview,
    )
