"""Read-only resolved configuration projection."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from core.harness.tools.config_tool import ConfigReadTool


def _fake_config():
    return SimpleNamespace(
        agents={
            "defaults": {
                "model": "test/model",
                "temperature": 0.2,
                "api_key": "sk-secret",
            }
        },
        security={
            "access_preset": "ask",
            "permissions": {"bash": {"git *": "allow"}},
            "nested": {"auth_token": "nope", "keep": 1},
        },
        goal={"completion_verifier": "off", "max_rejections": 3},
    )


@pytest.mark.asyncio
async def test_all_sections_are_returned_and_redacted(tmp_path):
    tool = ConfigReadTool(tmp_path, loader=lambda workspace: _fake_config())

    result = await tool.execute()
    payload = json.loads(str(result))

    assert payload["workspace"] == str(tmp_path)
    assert payload["agents"]["defaults"]["model"] == "test/model"
    assert payload["agents"]["defaults"]["api_key"] == "***redacted***"
    assert payload["security"]["nested"]["auth_token"] == "***redacted***"
    assert payload["security"]["nested"]["keep"] == 1
    assert payload["goal"]["max_rejections"] == 3


@pytest.mark.asyncio
async def test_section_filter_returns_only_that_section(tmp_path):
    tool = ConfigReadTool(tmp_path, loader=lambda workspace: _fake_config())

    payload = json.loads(str(await tool.execute(section="goal")))

    assert set(payload) == {"workspace", "goal"}


@pytest.mark.asyncio
async def test_unknown_section_is_an_error(tmp_path):
    tool = ConfigReadTool(tmp_path, loader=lambda workspace: _fake_config())

    result = await tool.execute(section="providers")

    assert str(result).startswith("Error: unknown section")


@pytest.mark.asyncio
async def test_loader_failure_is_reported(tmp_path):
    def fail(workspace):
        raise ValueError("bad config")

    tool = ConfigReadTool(tmp_path, loader=fail)

    result = await tool.execute()

    assert "could not load configuration" in str(result)
    assert "bad config" in str(result)


def test_tool_is_read_only(tmp_path):
    assert ConfigReadTool(tmp_path).read_only is True
