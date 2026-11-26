"""Schema pre-check on the tool boundary: reject before execute, and say why.

The pre-check itself predates this file — ``prepare_call`` already refused a
call that failed ``validate_params`` and returned before ``execute``. What these
tests pin is the two things it did not do:

1. **Report unknown keys instead of dropping them.** ``_cast_object`` discarded
   anything the schema had not declared, so a caller that invented a field got
   a normal-looking success and repeated the same mistake. (Measured cause of a
   documented 20-turn loop sending an undeclared ``justification``.)
2. **Say that nothing ran.** A bare field list is indistinguishable from a
   partial execution to a model choosing its recovery.

The message shape is ported from the Rotifer Protocol CLI (measured
2026-11-27): error code, violated contract, one line per offending field, then
"nothing was run".
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.agent_runtime.tools.base import Tool, format_invalid_input, tool_parameters
from core.agent_runtime.tools.registry import ToolRegistry

_RUNS: list[dict[str, Any]] = []


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "limit": {"type": "integer"},
            "mode": {"type": "string", "enum": ["read", "write"]},
        },
        "required": ["path"],
    }
)
class _StrictTool(Tool):
    @property
    def name(self) -> str:
        return "strict_demo"

    @property
    def description(self) -> str:
        return "Demo tool with a closed parameter set."

    async def execute(self, **kwargs: Any) -> Any:
        _RUNS.append(kwargs)
        return "ran"


@tool_parameters(
    {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "additionalProperties": True,
    }
)
class _PassthroughTool(Tool):
    @property
    def name(self) -> str:
        return "passthrough_demo"

    @property
    def description(self) -> str:
        return "Demo tool that opts into extra keys."

    async def execute(self, **kwargs: Any) -> Any:
        _RUNS.append(kwargs)
        return "ran"


@tool_parameters({"type": "object", "properties": {}})
class _OpenTool(Tool):
    @property
    def name(self) -> str:
        return "open_demo"

    @property
    def description(self) -> str:
        return "Demo tool that declares no properties."

    async def execute(self, **kwargs: Any) -> Any:
        _RUNS.append(kwargs)
        return "ran"


def _registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(_StrictTool())
    registry.register(_PassthroughTool())
    registry.register(_OpenTool())
    return registry


def _call(name: str, params: dict[str, Any]) -> Any:
    _RUNS.clear()
    return asyncio.run(_registry().execute(name, params))


# ---- unknown keys are reported, not dropped --------------------------------


def test_unknown_key_is_named_and_nothing_runs():
    result = _call("strict_demo", {"path": "a.txt", "justification": "because"})

    assert "INVALID_INPUT" in result
    assert "justification" in result
    assert "strict_demo" in result
    assert "Nothing was run" in result
    assert _RUNS == [], "a rejected call must never reach execute()"


def test_unknown_key_message_lists_what_is_accepted():
    result = _call("strict_demo", {"path": "a.txt", "bogus": 1})

    assert "accepted: limit, mode, path" in result


def test_unknown_key_is_reported_before_the_missing_required_field():
    # The stray key is the likelier root cause, so it leads.
    result = _call("strict_demo", {"justification": "x"})
    unknown_at = result.index("justification")
    missing_at = result.index("missing required path")
    assert unknown_at < missing_at


# ---- the closed/open distinction is honoured -------------------------------


def test_additional_properties_tool_accepts_extra_keys():
    result = _call("passthrough_demo", {"path": "a.txt", "extra": 1})
    assert result == "ran"
    assert _RUNS == [{"path": "a.txt", "extra": 1}]


def test_tool_with_no_declared_properties_accepts_anything():
    result = _call("open_demo", {"anything": 1})
    assert result == "ran"


# ---- type and enum violations still reject ---------------------------------


def test_wrong_type_is_named_and_nothing_runs():
    result = _call("strict_demo", {"path": "a.txt", "limit": "ten"})
    assert "INVALID_INPUT" in result
    assert "limit" in result
    assert "integer" in result
    assert "Nothing was run" in result
    assert _RUNS == []


def test_enum_violation_names_the_allowed_values():
    # The original CLI withholds the enum it is complaining about; ours must not.
    result = _call("strict_demo", {"path": "a.txt", "mode": "append"})
    assert "mode" in result
    assert "read" in result and "write" in result
    assert _RUNS == []


def test_valid_call_still_runs():
    result = _call("strict_demo", {"path": "a.txt", "limit": 10})
    assert result == "ran"
    assert _RUNS == [{"path": "a.txt", "limit": 10}]


# ---- the message shape itself ---------------------------------------------


def test_format_keeps_the_error_prefix_downstream_keys_off():
    # runner.py, events/session.py and evidence_ledger.py all test
    # ``startswith("Error")``; changing that prefix silently demotes a
    # rejection to a success in three places.
    message = format_invalid_input("some_tool", ["boom"])
    assert message.startswith("Error")
    assert "INVALID_INPUT" in message
    assert message.rstrip().endswith("again.")


def test_format_lists_one_line_per_error():
    message = format_invalid_input("t", ["first problem", "second problem"])
    assert "  - first problem" in message
    assert "  - second problem" in message
