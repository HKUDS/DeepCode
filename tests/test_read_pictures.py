"""A picture read with the ``read`` tool reaches the model, and only the model."""

import base64
import json
from dataclasses import replace

import pytest
from mcp.types import CallToolResult, ImageContent, TextContent

from core.agent_runtime.helpers import estimate_message_tokens
from core.agent_runtime.pruner import ToolResultPruner
from core.agent_runtime.tools.base import ToolResult
from core.agent_runtime.tools.registry import ToolRegistry
from core.events import UserInput
from core.events.session import AgentSession, display_preview
from core.harness.tools.files import ReadTool
from core.mcp.tools import _result_text
from core.providers.anthropic import AnthropicProvider
from core.providers.base import (
    LLMProvider,
    LLMResponse,
    ToolCallRequest,
)
from core.providers.pictures import (
    PICTURE_NOT_SHOWN,
    PICTURE_SEEN_BEFORE,
    TOOL_PICTURE,
    picture_url,
)
from core.providers.openai_compat import OpenAICompatProvider
from core.providers.openai_responses import convert_messages
from core.sessions.transcript import kernel_message_to_record, session_message_to_kernel

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)
URL = "data:image/png;base64," + base64.b64encode(PNG).decode()


class Scripted(LLMProvider):
    """Reads both pictures, then answers; can refuse pictures like a real API."""

    def __init__(self, *, refuses=False):
        super().__init__()
        self.refuses, self.requests, self.accepted = refuses, [], 0

    def get_default_model(self):
        return "m"

    async def chat(self, messages, tools=None, **_):
        self.requests.append(messages)
        if self.refuses and URL in json.dumps(messages):
            return LLMResponse(
                content="Error: No endpoints found that support image input",
                finish_reason="error",
                error_status_code=404,
            )
        self.accepted += 1
        if self.accepted == 1:
            return LLMResponse(
                content=None,
                finish_reason="tool_calls",
                tool_calls=[
                    ToolCallRequest(f"c{i}", "read", {"file_path": f"{i}.png"})
                    for i in (1, 2)
                ],
            )
        return LLMResponse(content="done")


async def turn(session, text="look"):
    return [e.msg async for e in session.run_stream(UserInput(text=text))]


def session_with(provider, tmp_path, sink=None):
    for i in (1, 2):
        (tmp_path / f"{i}.png").write_bytes(PNG)
    tools = ToolRegistry()
    tools.register(ReadTool(str(tmp_path)))
    return AgentSession(
        provider,
        tools,
        model="m",
        workspace=tmp_path,
        history_sink=sink,
        context_window_tokens=100_000,
    )


@pytest.mark.asyncio
async def test_the_picture_is_sent_but_kept_out_of_everything_else(tmp_path):
    saved = []
    provider = Scripted()
    session = session_with(provider, tmp_path, saved.append)
    messages = await turn(session)
    sent = [m for m in provider.requests[-1] if m["role"] == "tool"]
    assert [m["content"][1]["image_url"]["url"] for m in sent] == [URL, URL]
    assert "base64" not in repr(messages)
    records = [kernel_message_to_record(m) for m in saved[-1]]
    tool = [r for r in records if r and r.role == "tool"]
    assert len(tool) == 2 and "base64" not in json.dumps([r.to_dict() for r in tool])
    assert all(type(r.content) is str for r in tool)
    assert all(estimate_message_tokens(m) < 200 for m in saved[-1])
    # a later turn still shows it, a resumed one holds only the text
    await turn(session, "again")
    assert URL in json.dumps(provider.requests[-1])
    resumed = session_message_to_kernel(
        replace(tool[0], content=json.loads(json.dumps(tool[0].content)))
    )
    assert provider._with_tool_pictures([resumed], attach=True) == [resumed]
    # or the model takes back what it said when it did see the picture
    assert PICTURE_SEEN_BEFORE in resumed["content"]
    assert PICTURE_NOT_SHOWN not in resumed["content"]
    printed = {"role": "tool", "name": "code", "content": PICTURE_NOT_SHOWN}
    assert kernel_message_to_record(printed).content == PICTURE_NOT_SHOWN


@pytest.mark.asyncio
async def test_a_model_without_vision_finishes_the_turn(tmp_path):
    provider = Scripted(refuses=True)
    session = session_with(provider, tmp_path)
    messages = await turn(session)
    assert messages[-1].final_text == "done"
    assert len(provider.requests) == 3  # the call, the refusal, without pictures
    refused, without = (json.dumps(r) for r in provider.requests[1:])
    assert "attached to this result" in refused and "cannot see" not in refused
    # the model is told the truth, or it makes up what the picture shows
    assert "attached to this result" not in without
    assert without.count(PICTURE_NOT_SHOWN) == 2
    await turn(session, "again")
    assert len(provider.requests) == 4  # never sent again

    declared = Scripted(refuses=True)
    declared.input_modalities = ("text",)
    messages = await turn(session_with(declared, tmp_path))
    assert messages[-1].final_text == "done" and len(declared.requests) == 2


def history():
    def call(i):
        return {
            "id": f"c{i}",
            "type": "function",
            "function": {"name": "read", "arguments": "{}"},
        }

    def shown(i):
        return {
            "role": "tool",
            "tool_call_id": f"c{i}",
            "name": "read",
            "content": [
                {"type": "text", "text": f"Picture {i}"},
                {"type": "image_url", "image_url": {"url": URL}},
            ],
        }

    return [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "look"},
        {"role": "assistant", "content": "", "tool_calls": [call(1), call(2)]},
        shown(1),
        shown(2),
        {"role": "user", "content": "reminder"},
    ]


def test_each_wire_carries_the_picture_as_its_api_takes_it():
    args = (None, None, 100, 0.0, None, None)
    chat = OpenAICompatProvider(api_key="k", default_model="anthropic/claude-x")
    wire = chat._build_kwargs(history(), *args)["messages"]
    assert [m["role"] for m in wire] == [
        "system",
        "user",
        "assistant",
        "tool",
        "tool",
        "user",
    ]
    assert [m["content"] for m in wire[3:5]] == ["Picture 1", "Picture 2"]
    assert [b["type"] for b in wire[5]["content"]] == [
        "text",
        "image_url",
        "image_url",
        "text",
    ]

    _, items = convert_messages(history())
    outputs = [i["output"] for i in items if "output" in i]
    assert [b["type"] for b in outputs[0]] == ["input_text", "input_image"]

    body = AnthropicProvider(api_key="k", default_model="claude-x")._build_kwargs(
        history(), *args
    )
    results = body["messages"][-1]["content"]
    assert [b["type"] for b in results] == ["tool_result", "tool_result", "text"]
    assert results[0]["content"][1]["source"]["media_type"] == "image/png"


def test_a_picture_from_an_mcp_tool_is_shown_and_not_spelled_out():
    data = base64.b64encode(PNG).decode()
    png = ImageContent(type="image", data=data, mimeType="image/png")
    content = [
        TextContent(type="text", text="Done."),
        ImageContent(type="image", data="bm90IGEgcGljdHVyZQ==", mimeType="image/png"),
        png,
        png,
    ]
    text, picture = _result_text(CallToolResult(content=content))
    assert picture == URL
    assert text.splitlines() == [
        "Done.",
        "Picture (unknown type). It cannot be shown to you.",
        f"Picture (image/png). {PICTURE_NOT_SHOWN}",
        "Picture (image/png). It cannot be shown to you.",
    ]


def test_people_do_not_read_what_the_model_is_told():
    shown = f"Picture 1.png (image/png, {len(PNG)} bytes)."
    for note in (PICTURE_NOT_SHOWN, PICTURE_SEEN_BEFORE):
        assert display_preview(f"{shown} {note}") == shown


@pytest.mark.asyncio
async def test_a_long_result_is_cut_but_keeps_its_picture(tmp_path):
    class Long(ReadTool):
        async def execute(self, **_):
            return ToolResult("x" * 90_000, metadata={TOOL_PICTURE: URL})

    provider = Scripted()
    session = session_with(provider, tmp_path)
    session._tools.register(Long(str(tmp_path)))
    await turn(session)
    sent = [m["content"] for m in provider.requests[-1] if m["role"] == "tool"]
    assert [blocks[1]["image_url"]["url"] for blocks in sent] == [URL, URL]
    assert all(len(blocks[0]["text"]) < 80_000 for blocks in sent)

    long = ToolResult("x" * 9_000, metadata={TOOL_PICTURE: URL})
    [cut], count = ToolResultPruner().prune_messages(
        [{"role": "tool", "content": long}]
    )
    assert count == 1 and cut["content"].metadata == {TOOL_PICTURE: URL}


@pytest.mark.asyncio
async def test_a_damaged_picture_does_not_take_the_others_along(tmp_path, monkeypatch):
    provider = Scripted()
    session = session_with(provider, tmp_path)
    await turn(session)
    (tmp_path / "1.png").write_bytes(PNG + b"!")
    damaged, answer = picture_url("image/png", PNG + b"!"), provider.chat

    async def chat(messages, tools=None, **_):
        if damaged not in json.dumps(messages):
            return await answer(messages, tools)
        return LLMResponse(
            content="bad image", finish_reason="error", error_status_code=400
        )

    monkeypatch.setattr(provider, "chat", chat)
    provider.accepted = 0  # reads both files again
    assert (await turn(session, "again"))[-1].final_text == "done"
    assert json.dumps(provider.requests[-1]).count(URL) == 2


@pytest.mark.asyncio
async def test_the_newest_picture_is_seen_when_there_are_too_many(
    tmp_path, monkeypatch
):
    provider = Scripted()
    session = session_with(provider, tmp_path)
    await turn(session)  # shows the model two pictures
    (tmp_path / "1.png").write_bytes(PNG + b"!")
    newest, answer = picture_url("image/png", PNG + b"!"), provider.chat

    async def chat(messages, tools=None, **_):
        if json.dumps(messages).count("data:image") <= 2:
            return await answer(messages, tools)
        return LLMResponse(
            content="too many", finish_reason="error", error_status_code=413
        )

    monkeypatch.setattr(provider, "chat", chat)
    provider.accepted = 0  # reads both files again
    assert (await turn(session, "again"))[-1].final_text == "done"
    assert newest in json.dumps(provider.requests[-1])


@pytest.mark.asyncio
@pytest.mark.parametrize("status, tries", [(404, 1), (500, 4)])
async def test_a_refused_picture_never_blocks_the_session(
    tmp_path, monkeypatch, status, tries
):
    """Some local servers refuse with 500; the request without it may fail once."""
    monkeypatch.setattr(LLMProvider, "_CHAT_RETRY_DELAYS", (0, 0, 0))
    provider = Scripted(refuses=True)
    answer, hiccups = provider.chat, [429] if status == 404 else []

    async def chat(messages, tools=None, **_):
        response = await answer(messages, tools)
        if response.finish_reason == "error":
            return replace(response, content="cannot", error_status_code=status)
        if response.content == "done" and hiccups:
            return replace(
                response, finish_reason="error", error_status_code=hiccups.pop()
            )
        return response

    monkeypatch.setattr(provider, "chat", chat)
    session = session_with(provider, tmp_path)
    assert (await turn(session))[-1].final_text == "done"
    sent = [URL in json.dumps(request) for request in provider.requests]
    assert sent == [False, *[True] * tries, False, *[False] * (status == 404)]
    assert (await turn(session, "again"))[-1].final_text == "done"
    assert URL not in json.dumps(provider.requests[-1])
