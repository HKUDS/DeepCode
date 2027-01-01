"""One-shot MCP connection verification shared by every product surface."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from core.mcp.connection import CredentialResolver, McpConnection, OAuthProviderFactory
from core.mcp.keys import needed_keys, server_environment
from core.mcp.models import ResolvedMcpServer
from core.mcp.oauth import McpAuthorizationRequiredError
from core.observability.records import hide_url_secrets


# The first start of an npx, uvx or docker server downloads it.
_FIRST_START_SECONDS = 120.0


@dataclass(frozen=True, slots=True)
class McpProbeResult:
    server_id: str
    name: str
    ok: bool
    transport: str
    tool_count: int
    resource_count: int
    prompt_count: int
    elapsed_seconds: float
    error: str | None = None
    needs_login: bool = False


async def probe_mcp_server(
    server: ResolvedMcpServer,
    *,
    credential_resolver: CredentialResolver | None = None,
    oauth_provider_factory: OAuthProviderFactory | None = None,
) -> McpProbeResult:
    started = time.monotonic()
    connection = McpConnection(
        server,
        credential_resolver=credential_resolver,
        oauth_provider_factory=oauth_provider_factory,
    )
    try:
        limit = server.definition.startup_timeout_seconds
        if server.definition.type == "stdio":
            limit = max(limit, _FIRST_START_SECONDS)
        tools = await connection.start(timeout_seconds=limit)
        return McpProbeResult(
            server.server_id,
            server.name,
            True,
            server.definition.type,
            len(tools),
            connection.resource_count,
            connection.prompt_count,
            round(time.monotonic() - started, 3),
        )
    except BaseException as exc:  # noqa: BLE001 - typed probe result boundary
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            # The caller cancelled the probe (Ctrl-C under asyncio.run); that is
            # not a result of this server, so let the cancellation through.
            raise
        return McpProbeResult(
            server.server_id,
            server.name,
            False,
            server.definition.type,
            0,
            0,
            0,
            round(time.monotonic() - started, 3),
            _safe_probe_error(exc, connection),
            needs_login=isinstance(exc, McpAuthorizationRequiredError),
        )
    finally:
        await connection.close()


def _safe_probe_error(exc: BaseException, connection: McpConnection) -> str:
    server = connection.server
    # "Connection closed" alone never says why a command stopped.
    message = f"{type(exc).__name__}: {exc}\n{connection.last_words()}".strip()
    available = server_environment(server)
    for name in needed_keys(server.source, server.definition):
        value = available.get(name)
        if value:
            message = message.replace(value, "••••••")
    return hide_url_secrets(message, keep_path=True)[:1_000]


__all__ = ["McpProbeResult", "probe_mcp_server"]
