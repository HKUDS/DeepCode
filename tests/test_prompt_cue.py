"""The prompt cue: off unless asked for, and which Sessions carry it."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from core import agent_setup
from core.agent_runtime.prompt_cue import (
    PROMPT_CUE_ENV_VAR,
    PROMPT_CUE_SECTION,
    prompt_cue_enabled,
)
from core.agent_runtime.tools.registry import ToolRegistry
from core.application.agent_adapter import DefaultAgentSessionFactory
from core.compat.agent import AugmentedLLM
from core.events import Event, TaskComplete, UserInput
from core.providers.base import LLMResponse


class RecordingProvider:
    """Answers every request with one line and keeps what it was sent."""

    default_model = "fake-model"

    def __init__(self) -> None:
        self.requests: list[list[dict[str, Any]]] = []

    def get_default_model(self) -> str:
        return self.default_model

    async def chat_with_retry(self, **kwargs: Any) -> LLMResponse:
        self.requests.append([dict(m) for m in kwargs.get("messages") or []])
        return LLMResponse(content="done", finish_reason="stop")


def _model_and_runtime(monkeypatch) -> RecordingProvider:
    provider = RecordingProvider()
    profile = SimpleNamespace(model="fake-model")
    monkeypatch.setattr(
        agent_setup, "get_workflow_provider", lambda **_kwargs: (provider, profile)
    )
    monkeypatch.setattr(
        agent_setup,
        "get_runtime",
        lambda: SimpleNamespace(config=SimpleNamespace(security=None)),
    )
    return provider


async def _requests_of_two_turns(
    tmp_path, monkeypatch, **options: Any
) -> list[list[dict[str, Any]]]:
    provider = _model_and_runtime(monkeypatch)
    session, _model, _engine = agent_setup.build_agent_session(
        workspace=str(tmp_path), **options
    )
    await session.submit(UserInput(text="first request"))
    await session.submit(UserInput(text="second request"))
    return provider.requests


def test_the_cue_is_off_when_nothing_asks_for_it(monkeypatch):
    monkeypatch.delenv(PROMPT_CUE_ENV_VAR, raising=False)

    assert prompt_cue_enabled() is False


@pytest.mark.parametrize(
    "value",
    ["1", "true", "yes", "on", "ON", pytest.param(" Yes ", id="padded-yes")],
)
def test_each_way_of_saying_yes_switches_the_cue_on(monkeypatch, value):
    monkeypatch.setenv(PROMPT_CUE_ENV_VAR, value)

    assert prompt_cue_enabled() is True


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("", id="empty"),
        pytest.param("   ", id="blank"),
        "0",
        "false",
        "off",
        "no",
        "2",
        "maybe",
    ],
)
def test_anything_else_leaves_the_cue_off(monkeypatch, value):
    monkeypatch.setenv(PROMPT_CUE_ENV_VAR, value)

    assert prompt_cue_enabled() is False


def test_the_cue_is_the_last_section_of_the_sessions_system_prompt(
    tmp_path, monkeypatch
):
    _model_and_runtime(monkeypatch)

    with_cue, _model, _engine = agent_setup.build_agent_session(
        workspace=str(tmp_path), prompt_cue=True
    )
    without, _model, _engine = agent_setup.build_agent_session(workspace=str(tmp_path))

    assert (
        with_cue._system_prompt == f"{without._system_prompt}\n\n{PROMPT_CUE_SECTION}"
    )


@pytest.mark.asyncio
async def test_every_request_carries_the_cue_once_in_the_system_message(
    tmp_path, monkeypatch
):
    requests = await _requests_of_two_turns(tmp_path, monkeypatch, prompt_cue=True)

    assert len(requests) == 2
    for request in requests:
        assert request[0]["role"] == "system"
        assert request[0]["content"].count(PROMPT_CUE_SECTION) == 1
        # Nowhere else: the conversation itself is what it always was.
        assert "Stepwise work" not in str(request[1:])
    assert requests[0][0] == requests[1][0]


@pytest.mark.asyncio
async def test_the_cue_changes_the_system_message_and_nothing_else(
    tmp_path, monkeypatch
):
    plain = await _requests_of_two_turns(tmp_path, monkeypatch)
    switched_off = await _requests_of_two_turns(tmp_path, monkeypatch, prompt_cue=False)
    switched_on = await _requests_of_two_turns(tmp_path, monkeypatch, prompt_cue=True)

    assert switched_off == plain
    assert "Stepwise work" not in str(plain)
    without_the_section = [
        [
            {
                **request[0],
                "content": request[0]["content"].replace(
                    "\n\n" + PROMPT_CUE_SECTION, ""
                ),
            },
            *request[1:],
        ]
        for request in switched_on
    ]
    assert without_the_section == plain


@pytest.mark.parametrize(
    ("value", "expected"), [("1", True), ("0", False), (None, False)]
)
def test_the_service_passes_the_users_switch_to_every_session_it_builds(
    monkeypatch, value, expected
):
    if value is None:
        monkeypatch.delenv(PROMPT_CUE_ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(PROMPT_CUE_ENV_VAR, value)
    captured: dict[str, Any] = {}

    def build(**kwargs: Any):
        captured.update(kwargs)
        return object(), "model", object()

    monkeypatch.setattr("core.application.agent_adapter.build_agent_session", build)

    DefaultAgentSessionFactory().create(
        workspace="/workspace",
        model=None,
        approval_callback=object(),
    )

    assert captured["prompt_cue"] is expected


def test_a_sub_agent_is_built_without_the_cue(tmp_path, monkeypatch):
    from core.harness.agents.control import AgentControl, SubAgent

    monkeypatch.setenv(PROMPT_CUE_ENV_VAR, "1")
    captured: dict[str, Any] = {}

    class Session:
        async def aclose(self) -> None:
            return None

        def load_history(self, _messages) -> None:
            return None

        async def run_stream(self, _op):
            yield Event("1", TaskComplete("done", "completed"))

    def build(**kwargs: Any):
        captured.update(kwargs)
        return Session(), "model", object()

    monkeypatch.setattr("core.agent_setup.build_agent_session", build)

    asyncio.run(
        AgentControl(str(tmp_path))._run_subagent(
            SubAgent(id="x", task="task", isolate=False), str(tmp_path)
        )
    )

    assert captured["system_prompt"]
    assert "Stepwise work" not in captured["system_prompt"]
    assert not captured.get("prompt_cue", False)


def test_the_goal_reviewer_answers_in_a_fixed_form_and_gets_no_cue(
    tmp_path, monkeypatch
):
    from core.harness.agents.goal_reviewer import session_review_runner

    monkeypatch.setenv(PROMPT_CUE_ENV_VAR, "1")
    captured: dict[str, Any] = {}

    class Session:
        async def aclose(self) -> None:
            return None

        async def run_stream(self, _op):
            yield Event("1", TaskComplete("done", "completed"))

    def build(**kwargs: Any):
        captured.update(kwargs)
        return Session(), "model", object()

    review = session_review_runner(
        workspace=str(tmp_path), build_session=build, session_kwargs={}
    )

    assert asyncio.run(review("the section", "the task", lambda _tokens: None)) is None
    assert "the section" in captured["system_prompt"]
    assert "Stepwise work" not in captured["system_prompt"]
    assert not captured.get("prompt_cue", False)


def test_the_direct_memory_pass_is_built_without_the_cue(tmp_path, monkeypatch):
    from core.harness.memory import memory_dir
    from core.loop import autodream

    monkeypatch.setenv(PROMPT_CUE_ENV_VAR, "1")
    provider = _model_and_runtime(monkeypatch)
    notes = memory_dir(tmp_path)
    notes.mkdir(parents=True)
    (notes / "MEMORY.md").write_text("- a\n", encoding="utf-8")

    result = asyncio.run(autodream.consolidate_memory(str(tmp_path)))

    assert result.ran is True
    assert provider.requests
    assert "Stepwise work" not in str(provider.requests)


@pytest.mark.asyncio
async def test_the_workflow_pipeline_parses_its_answers_and_gets_no_cue(monkeypatch):
    monkeypatch.setenv(PROMPT_CUE_ENV_VAR, "1")
    provider = RecordingProvider()
    agent = SimpleNamespace(
        name="planner",
        instruction="Return the plan as YAML.",
        tool_registry=ToolRegistry(),
        server_names=[],
    )

    answer = await AugmentedLLM(agent, provider, "fake").generate_str("plan it")

    assert answer == "done"
    assert provider.requests == [
        [
            {"role": "system", "content": "Return the plan as YAML."},
            {"role": "user", "content": "plan it"},
        ]
    ]
