"""Plan-time tool-membership screen — a deterministic proxy for PvP (arXiv:2612.05593).

PvP scores the plan a model is about to run against the *reference
neighbourhood* of benign plans for the same intent and reports that its
strongest single feature is **retrieval membership** (does the plan use tools
outside the reference set; Z = 5.41). The paper's detector needs sentence
embeddings, a k-NN reference corpus and a fitted LOF — none of which this
repo carries.

What ports cleanly, with zero new dependencies, is the membership idea applied
to the one explicit plan object this runtime has: the ``update_plan`` checklist.
If a step names an MCP tool identifier (``mcp__<server>__<tool>`` — the
registry's own spelling, see ``core.mcp.naming``) that is **not** in the
session's visible tool set, that is a membership miss worth surfacing as a
*signal*. It is advisory: the plan tool appends one line to its result, it
never blocks and never rewrites the plan.

Honest limits (a proxy, not a reproduction):

* Only MCP-shaped identifiers are matched. Free-text step wording ("use the
  GitHub search tool") is not parsed — a miss there is invisible to this
  screen.
* Members of the visible set are never flagged, so a poisoned *description* of
  an available tool does not show up here (that is the description scan's job).
* The paper's 91.7% TPR @ 5.1% FPR is its operating point on synthetic plans;
  this screen has no measured TPR and makes no claim beyond its tests.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

__all__ = ["MCP_TOOL_RE", "mcp_tool_references", "screen_plan"]

# ``mcp__<server>__<tool>`` possibly shortened with a ``__<digest>`` suffix
# under the 64-char cap (core/mcp/naming.py). The token must have a non-empty
# server and tool segment.
MCP_TOOL_RE = re.compile(r"\bmcp__[A-Za-z0-9_-]+__[A-Za-z0-9_-]+")


def mcp_tool_references(text: str) -> list[str]:
    """MCP-shaped tool identifiers named in ``text``, in first-seen order."""

    seen: list[str] = []
    for match in MCP_TOOL_RE.finditer(str(text or "")):
        token = match.group(0)
        if token not in seen:
            seen.append(token)
    return seen


def screen_plan(
    steps: Iterable[str], visible_tools: Iterable[str]
) -> list[dict[str, Any]]:
    """Checklist steps that name an MCP tool the session does not expose.

    Returns one ``{"step": index, "tool": name, "reason": text}`` per finding
    (``step`` is 0-based across the whole checklist). ``visible_tools`` is the
    set of names the model can actually see in this session; an empty or
    unavailable set makes the screen silent rather than flagging every
    reference.
    """

    visible = {
        str(name).strip().lower() for name in visible_tools or () if str(name).strip()
    }
    if not visible:
        return []
    findings: list[dict[str, Any]] = []
    for index, step in enumerate(steps):
        for token in mcp_tool_references(str(step or "")):
            if token.lower() in visible:
                continue
            findings.append(
                {
                    "step": index,
                    "tool": token,
                    "reason": (
                        f"step {index + 1} references {token}, which is not in "
                        "this session's visible tool set"
                    ),
                }
            )
    return findings
