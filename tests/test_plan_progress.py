# -*- coding: utf-8 -*-
"""PlanProgressNudge: stale checklist reminders."""

from types import SimpleNamespace

from core.agent_runtime.plan_progress import PlanProgressNudge


def _call(name: str = "bash"):
    return SimpleNamespace(name=name)


def _plan(status: str = "in_progress", step: str = "Patch the adapter"):
    return [
        {"step": "Read the store", "status": "completed"},
        {"step": step, "status": status},
        {"step": "Rebuild INK", "status": "pending"},
    ]


def _armed(threshold: int = 3) -> PlanProgressNudge:
    tracker = PlanProgressNudge(threshold=threshold)
    tracker.observe([_call("update_plan")], _plan())
    return tracker


def test_a_plan_from_an_earlier_turn_is_ignored_until_this_run_writes_one():
    tracker = PlanProgressNudge(threshold=1)
    assert tracker.observe([_call()], _plan()) is None


def test_no_nudge_before_threshold():
    tracker = _armed(threshold=3)
    assert tracker.observe([_call(), _call()], _plan()) is None


def test_nudges_a_stale_in_progress_step_and_resets_the_clock():
    tracker = _armed(threshold=3)
    reminder = tracker.observe([_call(), _call(), _call()], _plan())
    assert reminder is not None
    assert "Patch the adapter" in reminder
    assert "update_plan" in reminder
    # The clock restarts, so the next two calls stay quiet.
    assert tracker.observe([_call()], _plan()) is None
    assert tracker.observe([_call()], _plan()) is None


def test_explicit_plan_update_resets_everything():
    tracker = _armed(threshold=2)
    tracker.observe([_call(), _call()], _plan())
    assert tracker.observe([_call("update_plan")], _plan()) is None
    assert tracker.observe([_call()], _plan()) is None


def test_no_nudge_without_in_progress_step():
    tracker = _armed(threshold=1)
    assert tracker.observe([_call()], _plan(status="pending")) is None
    assert (
        tracker.observe([_call()], [{"step": "All done", "status": "completed"}])
        is None
    )


def test_at_most_two_nudges_per_plan_revision():
    tracker = _armed(threshold=1)
    assert tracker.observe([_call()], _plan()) is not None
    assert tracker.observe([_call()], _plan()) is not None
    assert tracker.observe([_call()], _plan()) is None
