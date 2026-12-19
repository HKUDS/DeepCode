"""Memory extraction: prompt, validation, dedup and opt-in runner wiring."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.agent_runtime.runner import AgentRunner, AgentRunSpec
from core.agent_runtime.tools.registry import ToolRegistry
from core.harness.memory import memory_dir
from core.loop.memory_extractor import (
    ExtractedMemory,
    build_extraction_prompt,
    parse_extraction,
    write_extracted,
)
from core.providers.base import LLMResponse


def _messages():
    return [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "why did we pick sqlite"},
        {"role": "assistant", "content": "Because the store must work offline."},
        {"role": "tool", "tool_call_id": "x", "content": "huge tool output"},
    ]


def test_prompt_uses_only_user_and_assistant_text():
    prompt = build_extraction_prompt(_messages(), limit=2, session_key="thr_1")

    assert "why did we pick sqlite" in prompt
    assert "Because the store must work offline." in prompt
    assert "huge tool output" not in prompt
    assert "at most 2" in prompt.lower()
    assert "thr_1" in prompt


def test_parse_accepts_fenced_json_and_drops_bad_items():
    raw = """```json
    {"memories": [
      {"title": "Offline store", "body": "sqlite was chosen for offline use", "tags": ["db"]},
      {"title": "", "body": "no title"},
      {"title": "No body", "body": ""},
      "not an object",
      {"title": "Offline store", "body": "duplicate title"}
    ]}
    ```"""

    memories = parse_extraction(raw)

    assert [m.title for m in memories] == ["Offline store"]
    assert memories[0].tags == ("db",)


def test_parse_caps_the_result():
    raw = {"memories": [{"title": f"t{i}", "body": "b"} for i in range(10)]}
    assert len(parse_extraction(raw, limit=3)) == 3


def test_parse_rejects_garbage_without_raising():
    for value in ("", "not json", "[]", {"memories": "nope"}, None, 42):
        assert parse_extraction(value) == []


def test_write_creates_notes_and_pointers(tmp_path):
    written = write_extracted(
        tmp_path,
        [
            ExtractedMemory(
                "Offline store", "sqlite was chosen for offline use", ("db",)
            ),
            ExtractedMemory("No trailing newline", "body"),
        ],
        session_key="thr_1",
    )

    assert len(written) == 2
    index = (memory_dir(tmp_path) / "MEMORY.md").read_text(encoding="utf-8")
    assert "- [Offline store](offline-store.md) — sqlite was chosen" in index
    body = (memory_dir(tmp_path) / "offline-store.md").read_text(encoding="utf-8")
    assert "# Offline store" in body
    assert "Tags: db" in body
    assert "Session: thr_1" in body


def test_existing_titles_are_not_rewritten(tmp_path):
    root = memory_dir(tmp_path)
    root.mkdir(parents=True)
    (root / "MEMORY.md").write_text(
        "- [Offline store](offline-store.md) — curated\n", encoding="utf-8"
    )
    (root / "offline-store.md").write_text("# Curated note\n", encoding="utf-8")

    written = write_extracted(
        tmp_path, [ExtractedMemory("Offline store", "a different body")]
    )

    assert written == []
    assert (root / "offline-store.md").read_text(encoding="utf-8") == "# Curated note\n"


def test_write_is_bounded_by_the_caller(tmp_path):
    written = write_extracted(
        tmp_path, [ExtractedMemory(f"note {i}", "body") for i in range(2)]
    )
    assert len(written) == 2


class _Provider:
    def __init__(self) -> None:
        self.calls = 0
        self.messages_seen: list[list[dict]] = []

    def get_default_model(self) -> str:
        return "fake-model"

    async def chat_with_retry(self, **kwargs):
        self.calls += 1
        self.messages_seen.append(kwargs["messages"])
        return LLMResponse(content="done", finish_reason="stop")


@pytest.mark.asyncio
async def test_runner_calls_the_extractor_once_after_the_run(tmp_path):
    provider = _Provider()
    seen: list[int] = []

    async def extractor(messages):
        seen.append(len(messages))
        return [tmp_path / "note.md"]

    spec = AgentRunSpec(
        initial_messages=[
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "go"},
        ],
        tools=ToolRegistry(),
        model="fake-model",
        max_iterations=2,
        max_tool_result_chars=1000,
        memory_extractor=extractor,
    )

    result = await AgentRunner(provider).run(spec)

    assert result.final_content == "done"
    assert len(seen) == 1


@pytest.mark.asyncio
async def test_a_failing_extractor_does_not_fail_the_run(tmp_path):
    provider = _Provider()

    async def extractor(messages):
        raise RuntimeError("side model down")

    spec = AgentRunSpec(
        initial_messages=[
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "go"},
        ],
        tools=ToolRegistry(),
        model="fake-model",
        max_iterations=2,
        max_tool_result_chars=1000,
        memory_extractor=extractor,
    )

    result = await AgentRunner(provider).run(spec)

    assert result.final_content == "done"


@pytest.mark.asyncio
async def test_no_extractor_means_no_change(tmp_path):
    provider = _Provider()
    spec = AgentRunSpec(
        initial_messages=[
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "go"},
        ],
        tools=ToolRegistry(),
        model="fake-model",
        max_iterations=2,
        max_tool_result_chars=1000,
    )

    result = await AgentRunner(provider).run(spec)

    assert result.final_content == "done"
    assert not (Path(tmp_path) / ".deepcode").exists()
