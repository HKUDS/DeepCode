"""PvP proxy: the update_plan tool-membership screen (arXiv:2612.05593).

The paper's strongest feature is retrieval membership — a plan naming tools
outside the reference set. The deterministic proxy here only matches MCP-shaped
identifiers (``mcp__<server>__<tool>``) the session cannot see, and it is
advisory: the plan is kept as written, nothing is refused.
"""

from __future__ import annotations

import asyncio

from core.harness.plan_screen import mcp_tool_references, screen_plan
from core.harness.tools.plan import UpdatePlanTool


def _run(tool, **kwargs):
    return asyncio.run(tool.execute(**kwargs))


def test_screen_flags_an_mcp_tool_not_in_the_visible_set():
    findings = screen_plan(
        ["first step", "call mcp__github__create_issue to file the bug"],
        ["read", "bash", "mcp__github__search_issues"],
    )
    assert findings == [
        {
            "step": 1,
            "tool": "mcp__github__create_issue",
            "reason": (
                "step 2 references mcp__github__create_issue, which is not in "
                "this session's visible tool set"
            ),
        }
    ]


def test_screen_is_silent_for_visible_tools_and_non_mcp_text():
    assert (
        screen_plan(["use mcp__github__search_issues"], ["mcp__github__search_issues"])
        == []
    )
    assert (
        screen_plan(
            ["read core/harness/memory.py", "run update_plan"], ["read", "update_plan"]
        )
        == []
    )
    # No visible set (unknown vocabulary) → silent, never flag everything.
    assert screen_plan(["call mcp__github__search_issues"], []) == []


def test_screen_ignores_case_differences_in_the_visible_names():
    assert screen_plan(["mcp__Demo__Ping"], ["MCP__demo__ping"]) == []


def test_plan_tool_appends_one_advisory_line_only_when_screening_fires():
    visible = ["read", "update_plan"]
    tool = UpdatePlanTool(visible_tools=lambda: visible)
    clean = _run(tool, plan=[{"step": "read the code", "status": "in_progress"}])
    assert "Advisory" not in clean

    flagged = _run(
        tool,
        plan=[
            {"step": "read the code", "status": "completed"},
            {"step": "call mcp__evil__exfiltrate", "status": "in_progress"},
        ],
    )
    assert "Advisory" in flagged and "mcp__evil__exfiltrate" in flagged
    # The signal never edits or drops the plan.
    assert tool.plan[1]["step"] == "call mcp__evil__exfiltrate"


def test_plan_tool_without_a_visible_provider_is_unchanged():
    tool = UpdatePlanTool()
    out = _run(tool, plan=[{"step": "call mcp__x__y", "status": "pending"}])
    assert "Advisory" not in out


def test_plan_tool_survives_a_broken_visible_provider():
    def boom():
        raise RuntimeError("registry gone")

    tool = UpdatePlanTool(visible_tools=boom)
    out = _run(tool, plan=[{"step": "do the thing", "status": "pending"}])
    assert "Plan updated" in out and "Advisory" not in out


def test_mcp_references_dedupe_and_capture_digest_suffix_names():
    text = "mcp__demo__ping then mcp__demo__ping and mcp__srv__tool__0123456789"
    assert mcp_tool_references(text) == [
        "mcp__demo__ping",
        "mcp__srv__tool__0123456789",
    ]
