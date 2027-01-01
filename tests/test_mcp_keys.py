"""Keys typed for an MCP server, and servers that ask for a sign-in."""

from __future__ import annotations

import asyncio
import json
import stat
import sys
from pathlib import Path

import pytest

from core.mcp.keys import forget_keys, save_keys, stored_keys
from core.mcp.models import McpServerDefinition, McpServerSource, ResolvedMcpServer
from core.mcp.oauth import create_mcp_oauth_provider
from core.mcp.probe import probe_mcp_server

SERVER = Path(__file__).parent / "fixtures" / "mcp_runtime_server.py"


def _server(tmp_path: Path, source=McpServerSource.USER, **definition):
    return ResolvedMcpServer(
        server_id="files",
        name="files",
        source=source,
        definition=McpServerDefinition.model_validate(definition),
        config_dir=tmp_path,
        workspace=tmp_path,
    )


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("DEEPCODE_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("FILES_KEY", raising=False)
    return tmp_path / "home"


def test_a_faulty_definition_is_reported_without_its_values() -> None:
    with pytest.raises(ValueError, match="type") as refused:
        McpServerDefinition.model_validate({"url": "https://mcp.example/?key=S3CRET"})
    assert "S3CRET" not in str(refused.value)


def test_a_typed_key_starts_the_server_it_was_typed_for(tmp_path, home) -> None:
    definition = {
        "type": "stdio",
        "command": sys.executable,
        "args": [str(SERVER)],
        "requiredEnvVars": ["FILES_KEY"],
    }
    server = _server(tmp_path, **definition)
    missing = asyncio.run(probe_mcp_server(server))
    assert not missing.ok and "FILES_KEY" in missing.error

    save_keys(server, {"FILES_KEY": " k-123 "})
    assert asyncio.run(probe_mcp_server(server)).ok
    path = home / "auth" / "mcp-keys.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 or sys.platform == "win32"

    # Neither a project's server of the same name nor a changed command gets it.
    project = _server(tmp_path, McpServerSource.PROJECT, **definition)
    with pytest.raises(ValueError, match="project"):
        save_keys(project, {"FILES_KEY": "x"})
    for other in (project, _server(tmp_path, **{**definition, "command": "other"})):
        assert stored_keys(other.source, other.server_id, other.definition) == {}

    for bad in ({"OTHER": "x"}, {"FILES_KEY": "a\nb"}, {"FILES_KEY": ""}):
        with pytest.raises(ValueError):
            save_keys(server, bad)
    forget_keys(McpServerSource.USER, "files")
    assert json.loads(path.read_text())["servers"] == {}


def test_a_plugin_server_is_signed_in_to_only_when_it_asks(tmp_path) -> None:
    async def scenario(status: str):
        async def answer(reader, writer) -> None:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\n\r\n".encode())
            await writer.drain()
            writer.close()

        listener = await asyncio.start_server(answer, "127.0.0.1", 0)
        port = listener.sockets[0].getsockname()[1]
        server = _server(
            tmp_path,
            McpServerSource.PLUGIN,
            type="streamableHttp",
            url=f"http://127.0.0.1:{port}/mcp",
            auth="oauth",
            startupTimeoutSeconds=5,
        )
        async with listener:
            return await probe_mcp_server(
                server, oauth_provider_factory=create_mcp_oauth_provider
            )

    asked = asyncio.run(scenario("401 Unauthorized"))
    assert not asked.ok and asked.needs_login and asked.elapsed_seconds < 4
    broken = asyncio.run(scenario("500 Internal Server Error"))
    assert not broken.ok and not broken.needs_login
