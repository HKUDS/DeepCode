"""Regression tests: failing hooks surface visible warnings across sessions.

Issue #411 item 3: hooks follow the exit-code protocol (exit 1, missing
command, timeout, invalid output do not block), so failures must surface as
warnings instead of disappearing silently.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import sys
from pathlib import Path

from core import agent_setup
from core.agent_runtime.tools.base import Tool, tool_parameters
from core.agent_runtime.tools.registry import ToolRegistry
from core.events.protocol import UserInput
from core.events.session import AgentSession
from core.harness.hooks.discovery import Handler
from core.harness.hooks.engine import HooksEngine
from core.providers.base import LLMResponse, ToolCallRequest


def _py_script(tmp_path: Path, filename: str, code: str) -> str:
    script = tmp_path / filename
    script.write_text(code, encoding="utf-8")
    if os.name == "nt":
        exe = sys.executable if " " not in sys.executable else Path(sys.executable).name
    else:
        exe = shlex.quote(sys.executable)
    return f"{exe} {script.name}"


def _handler(
    event: str,
    command: str,
    *,
    matcher: str | None = "*",
    timeout: int = 30,
) -> Handler:
    return Handler(
        event_name=event,
        matcher=matcher,
        command=command,
        timeout_sec=timeout,
        source="user",
        source_path="hooks.json",
        display_order=0,
    )


class _DummyTool(Tool):
    def __init__(self, calls: list[tuple[str, dict]]) -> None:
        self._calls = calls

    @property
    def name(self) -> str:
        return "write_canary"

    @property
    def description(self) -> str:
        return "Record tool call."

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": [],
        }

    async def execute(self, **kwargs) -> str:
        self._calls.append((self.name, kwargs))
        return "ok"


class _ScriptedProvider:
    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = responses
        self._index = 0

    def get_default_model(self) -> str:
        return "fake-model"

    async def chat_with_retry(self, **_kwargs) -> LLMResponse:
        resp = self._responses[min(self._index, len(self._responses) - 1)]
        self._index += 1
        return resp


def test_failing_pre_tool_hook_records_warning_for_exit1_missing_and_timeout(
    tmp_path,
) -> None:
    exit1_cmd = _py_script(
        tmp_path,
        "hook_exit1.py",
        "import sys\nsys.stderr.write('crashed\\n')\nsys.exit(1)\n",
    )
    engine_exit1 = HooksEngine(
        [_handler("PreToolUse", exit1_cmd)],
        str(tmp_path),
        session_id="s1",
    )
    res_exit1 = asyncio.run(engine_exit1.run_pre_tool_use("write_canary", {}))
    assert res_exit1.block is False
    assert any("crashed" in w and "1" in w for w in res_exit1.warnings)

    engine_missing = HooksEngine(
        [_handler("PreToolUse", "definitely-nonexistent-hook-command-xyz-411")],
        str(tmp_path),
        session_id="s2",
    )
    res_missing = asyncio.run(engine_missing.run_pre_tool_use("write_canary", {}))
    assert res_missing.block is False
    assert res_missing.warnings

    timeout_cmd = _py_script(
        tmp_path,
        "hook_timeout.py",
        "import time\ntime.sleep(5)\n",
    )
    engine_timeout = HooksEngine(
        [_handler("PreToolUse", timeout_cmd, timeout=1)],
        str(tmp_path),
        session_id="s3",
    )
    res_timeout = asyncio.run(engine_timeout.run_pre_tool_use("write_canary", {}))
    assert res_timeout.block is False
    assert any("timed out" in w for w in res_timeout.warnings)


def test_session_emits_warning_event_when_pre_or_post_tool_hook_fails(
    tmp_path,
) -> None:
    calls: list[tuple[str, dict]] = []
    registry = ToolRegistry()
    registry.register(_DummyTool(calls))

    pre_cmd = _py_script(
        tmp_path,
        "pre_exit1.py",
        "import sys\nsys.stderr.write('crashed\\n')\nsys.exit(1)\n",
    )
    post_cmd = _py_script(
        tmp_path,
        "post_bad_json.py",
        "import sys\nsys.stdout.write('{bad json')\n",
    )
    engine = HooksEngine(
        [
            _handler("PreToolUse", pre_cmd),
            _handler("PostToolUse", post_cmd),
        ],
        str(tmp_path),
        session_id="s-session",
    )
    provider = _ScriptedProvider(
        [
            LLMResponse(
                content="",
                tool_calls=[
                    ToolCallRequest(
                        id="call-1", name="write_canary", arguments={"text": "hi"}
                    )
                ],
                finish_reason="tool_calls",
            ),
            LLMResponse(content="done", finish_reason="stop"),
        ]
    )
    session = AgentSession(
        provider=provider,
        tools=registry,
        model="fake-model",
        hooks_engine=engine,
        workspace=tmp_path,
        context_window_tokens=8000,
    )

    events = []

    async def run() -> None:
        async for ev in session.run_stream(UserInput(text="run canary")):
            events.append(ev)

    asyncio.run(run())

    assert calls == [("write_canary", {"text": "hi"})]
    warnings = [
        ev.msg.message
        for ev in events
        if ev.msg.type == "error" and ev.msg.warning is True
    ]
    assert any("PreToolUse" in w and "crashed" in w for w in warnings)
    assert any("PostToolUse" in w and "invalid JSON" in w for w in warnings)


def test_session_emits_warning_event_when_prompt_start_stop_or_permission_hook_fails(
    tmp_path,
) -> None:
    calls: list[tuple[str, dict]] = []
    registry = ToolRegistry()
    registry.register(_DummyTool(calls))
    fail_cmd = _py_script(tmp_path, "fail.py", "import sys\nsys.exit(1)\n")

    engine = HooksEngine(
        [
            _handler("SessionStart", fail_cmd, matcher=None),
            _handler("UserPromptSubmit", fail_cmd, matcher=None),
            _handler("PermissionRequest", fail_cmd),
            _handler("Stop", fail_cmd, matcher=None),
        ],
        str(tmp_path),
        session_id="s-other-hooks",
    )
    provider = _ScriptedProvider(
        [
            LLMResponse(
                content="",
                tool_calls=[
                    ToolCallRequest(id="c1", name="write_canary", arguments={})
                ],
                finish_reason="tool_calls",
            ),
            LLMResponse(content="done", finish_reason="stop"),
        ]
    )

    async def allow(_name, _args):
        return ("ask", "confirm")

    async def approve(_name, _args, _reason):
        return True

    session = AgentSession(
        provider=provider,
        tools=registry,
        model="fake-model",
        hooks_engine=engine,
        permission_checker=allow,
        approval_callback=approve,
        workspace=tmp_path,
        context_window_tokens=8000,
    )

    events = []

    async def run() -> None:
        async for ev in session.run_stream(UserInput(text="run")):
            events.append(ev)

    asyncio.run(run())

    warnings = [
        ev.msg.message
        for ev in events
        if ev.msg.type == "error" and ev.msg.warning is True
    ]
    for expected in ("SessionStart", "UserPromptSubmit", "PermissionRequest", "Stop"):
        assert any(expected in w for w in warnings), (
            f"missing {expected} warning in {warnings}"
        )


def test_code_mode_pre_tool_hook_failure_emits_warning(tmp_path) -> None:
    @tool_parameters({"type": "object", "properties": {}, "required": []})
    class _BashStub(Tool):
        @property
        def name(self) -> str:
            return "bash"

        @property
        def description(self) -> str:
            return "stub"

        async def execute(self, **_kwargs) -> str:
            return "ok"

    class _Engine:
        mode = "default"
        read_only_tools = frozenset()

        def evaluate(self, _name, _args):
            return ("allow", "")

    registry = ToolRegistry()
    registry.register(_BashStub())
    pre_cmd = _py_script(
        tmp_path,
        "code_pre_exit1.py",
        "import sys\nsys.stderr.write('crashed\\n')\nsys.exit(1)\n",
    )
    hooks = HooksEngine(
        [_handler("PreToolUse", pre_cmd)],
        str(tmp_path),
        session_id="s-code",
    )
    emitted: list[object] = []
    agent_setup._wire_code_mode(
        registry,
        str(tmp_path),
        _Engine(),
        hooks,
        warning_sink=emitted.append,
    )
    code_tool = registry.get("code")
    assert code_tool is not None
    asyncio.run(code_tool.execute(code="bash(command='echo ok')"))
    assert any("PreToolUse" in str(w) and "crashed" in str(w) for w in emitted)
