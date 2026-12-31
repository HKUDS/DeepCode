"""Session-scoped MCP lifecycle and immutable tool-catalog publication."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import mimetypes
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from loguru import logger

from core.agent_runtime.tools.base import Tool, ToolResult
from core.agent_runtime.tools.registry import ToolRegistry
from core.mcp.connection import CredentialResolver, McpConnection, OAuthProviderFactory
from core.mcp.models import (
    McpRuntimePlan,
    McpServerSource,
    McpStartupError,
    ResolvedMcpServer,
)
from core.mcp.naming import (
    IdentityCollision,
    find_identity_collisions,
    visible_tool_name,
)
from core.mcp.tool_baseline import McpServerRef, McpToolBaselines, one_line
from core.mcp.tools import (
    McpListResourcesTool,
    McpReadResourceTool,
    McpToolAdapter,
)
from core.observability.records import hide_url_secrets

# Servers whose startup timed out in this process. Every new session would
# otherwise hold its first Turn for the same timeout again, so later sessions
# defer them to first use. Required servers are never recorded.
_startup_timeouts: set[tuple[str, str, str]] = set()


def _startup_key(server: ResolvedMcpServer) -> tuple[str, str, str]:
    # An edited definition (a longer startupTimeoutSeconds, a fixed command)
    # is a new server and is waited for again.
    return (
        str(server.workspace),
        server.server_id,
        server.definition.model_dump_json(),
    )


def _failure(exc: BaseException) -> str:
    # An HTTP error quotes the address it called, which may carry a key.
    return hide_url_secrets(f"{type(exc).__name__}: {exc}", keep_path=True)


@dataclass(frozen=True, slots=True)
class McpServerRuntimeStatus:
    server_id: str
    name: str
    source: str
    state: str
    tool_count: int
    error: str | None = None


class _ActivateMcpServerTool(Tool):
    """Model-visible bridge that makes deferred servers reachable."""

    def __init__(
        self,
        runtime: McpSessionRuntime,
        *,
        name: str,
        server_ids: tuple[str, ...],
        timed_out_ids: tuple[str, ...] = (),
    ) -> None:
        self._runtime = runtime
        self._name = name
        self._server_ids = server_ids
        self._timed_out_ids = timed_out_ids

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        available = ", ".join(self._server_ids)
        description = (
            "Start one configured deferred MCP server so its tools become "
            f"available to this session. Deferred server ids: {available}."
        )
        if self._timed_out_ids:
            description += (
                " Startup timed out in an earlier session, so they were not "
                f"started for this one: {', '.join(self._timed_out_ids)}."
            )
        return description

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "server_id": {
                    "type": "string",
                    "enum": list(self._server_ids),
                    "description": "Configured MCP server id to activate.",
                }
            },
            "required": ["server_id"],
            "additionalProperties": False,
        }

    def presentation_detail(self, arguments: dict[str, Any]) -> str | None:
        value = arguments.get("server_id")
        return value if isinstance(value, str) else ""

    async def execute(self, *, server_id: str) -> ToolResult:
        activated = await self._runtime.activate_server(server_id)
        if not activated:
            return ToolResult(
                f"Error: MCP server '{server_id}' could not be activated.",
                is_error=True,
                metadata={"serverId": server_id, "activated": False},
            )
        tools = self._runtime.skill_capabilities.get(server_id, ())
        suffix = f" Available tools: {', '.join(tools)}." if tools else ""
        instructions = self._runtime.server_instruction(server_id)
        if instructions:
            suffix += f"\n\nServer instructions:\n{instructions}"
        return ToolResult(
            f"MCP server '{server_id}' activated.{suffix}",
            metadata={
                "serverId": server_id,
                "activated": True,
                "tools": list(tools),
            },
        )


class McpSessionRuntime:
    """Materialize one immutable MCP plan into a DeepCode ToolRegistry."""

    def __init__(
        self,
        plan: McpRuntimePlan,
        registry: ToolRegistry,
        *,
        credential_resolver: CredentialResolver | None = None,
        oauth_provider_factory: OAuthProviderFactory | None = None,
        status_observer: Callable[[tuple[McpServerRuntimeStatus, ...]], None]
        | None = None,
        tool_baselines: McpToolBaselines | None = None,
    ) -> None:
        self.plan = plan
        self.registry = registry
        self._credential_resolver = credential_resolver
        self._oauth_provider_factory = oauth_provider_factory
        self._status_observer = status_observer
        # Where each server's tools are compared with what it first advertised
        # (see core.mcp.tool_baseline). ``None`` leaves the comparison out.
        self._tool_baselines = tool_baselines
        self._tool_observers: set[asyncio.Task[None]] = set()
        self._connections: dict[str, McpConnection] = {}
        self._registered_tools: tuple[str, ...] = ()
        self._capabilities: dict[str, tuple[str, ...]] = {}
        self._statuses: dict[str, McpServerRuntimeStatus] = {
            server.server_id: McpServerRuntimeStatus(
                server.server_id,
                server.name,
                server.source.value,
                "configured",
                0,
            )
            for server in plan.servers
        }
        self._lock = asyncio.Lock()
        self._started = False
        self._closed = False
        # Provider-binding bookkeeping (arXiv:2611.21577). Two servers may
        # advertise tools a model cannot tell apart; recording that here turns
        # an invisible selection hazard into a warning. It never blocks a tool:
        # the paper shows there is no client-side identity to compare, so the
        # only honest first step is to make the overlap observable.
        self._identity_entries: list[tuple[str, str, str]] = []
        self._identity_collisions: tuple[IdentityCollision, ...] = ()
        self._logged_collision_keys: set[tuple[str, str, tuple[str, ...]]] = set()
        self._resource_tools_registered = False

    @property
    def started(self) -> bool:
        return self._started

    @property
    def available_server_ids(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                server_id
                for server_id, connection in self._connections.items()
                if connection.ready
            )
        )

    @property
    def skill_capabilities(self) -> dict[str, tuple[str, ...]]:
        """Map Skill dependency names to exact model-visible tool names."""

        return dict(self._capabilities)

    @property
    def statuses(self) -> tuple[McpServerRuntimeStatus, ...]:
        return tuple(self._statuses[key] for key in sorted(self._statuses))

    def instruction_context(self) -> str | None:
        sections = []
        for server_id in sorted(self._connections):
            instruction = self._connections[server_id].instructions
            if instruction:
                sections.append(f"MCP server {server_id} instructions:\n{instruction}")
        if not sections:
            return None
        return "\n\n".join(sections)[:8_000]

    def server_instruction(self, server_id: str) -> str | None:
        """Return bounded instructions for one active server."""

        connection = self._connections.get(server_id)
        if connection is None or not connection.instructions:
            return None
        return str(connection.instructions)[:4_000]

    @staticmethod
    def _resource_field(value: Any, name: str) -> Any:
        if isinstance(value, dict):
            return value.get(name)
        return getattr(value, name, None)

    async def list_resources(
        self, server_id: str | None = None
    ) -> list[dict[str, Any]]:
        """List resources from one server, or from every connected server."""
        if server_id is not None:
            connection = self._connections.get(server_id)
            targets = [(server_id, connection)] if connection is not None else []
        else:
            targets = sorted(self._connections.items())
        results: list[dict[str, Any]] = []
        for current_id, connection in targets:
            if connection is None or not connection.ready:
                continue
            try:
                resources = await connection.list_resources()
            except Exception as exc:  # noqa: BLE001 - one server must not sink the list
                results.append(
                    {
                        "server": current_id,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
                continue
            for resource in resources:
                results.append(
                    {
                        "server": current_id,
                        "uri": str(self._resource_field(resource, "uri") or ""),
                        "name": str(self._resource_field(resource, "name") or ""),
                        "mimeType": self._resource_field(resource, "mimeType"),
                        "description": self._resource_field(resource, "description"),
                    }
                )
        return results

    async def read_resource(self, server_id: str, uri: str) -> dict[str, Any]:
        """Read one resource; text stays inline and blobs go to disk."""
        connection = self._connections.get(server_id)
        if connection is None or not connection.ready:
            return {"error": f"MCP server {server_id!r} is not connected."}
        try:
            result = await connection.read_resource(uri)
        except Exception as exc:  # noqa: BLE001 - report the server's failure
            return {"error": f"{type(exc).__name__}: {exc}"}
        contents = []
        for index, item in enumerate(getattr(result, "contents", ()) or ()):
            entry: dict[str, Any] = {
                "uri": str(self._resource_field(item, "uri") or uri)
            }
            mime_type = self._resource_field(item, "mimeType")
            if mime_type:
                entry["mimeType"] = str(mime_type)
            text = self._resource_field(item, "text")
            blob = self._resource_field(item, "blob")
            if isinstance(text, str):
                entry["text"] = text
            elif isinstance(blob, str):
                try:
                    saved = self._save_blob(server_id, uri, blob, mime_type, index)
                    entry["blobSavedTo"] = saved
                    entry["text"] = f"Binary content saved to {saved}"
                except Exception as exc:  # noqa: BLE001 - keep the read result
                    entry["text"] = f"Binary content could not be saved: {exc}"
            else:
                entry["text"] = str(item)
            contents.append(entry)
        return {"server": server_id, "uri": uri, "contents": contents}

    def _save_blob(
        self,
        server_id: str,
        uri: str,
        blob: str,
        mime_type: Any,
        index: int,
    ) -> str:
        data = base64.b64decode(blob)
        digest = hashlib.sha256(
            f"{server_id}\0{uri}\0{index}".encode("utf-8")
        ).hexdigest()[:12]
        suffix = mimetypes.guess_extension(str(mime_type or "")) or ".bin"
        directory = self.plan.workspace / ".deepcode" / "mcp-resources"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{digest}{suffix}"
        path.write_bytes(data)
        return str(path)

    def _ensure_resource_tools(self, used: set[str]) -> list[str]:
        if self._resource_tools_registered:
            return []
        list_name = visible_tool_name("deepcode_mcp", "list_resources", used=used)
        read_name = visible_tool_name("deepcode_mcp", "read_resource", used=used)
        self.registry.register(McpListResourcesTool(self, visible_name=list_name))
        self.registry.register(McpReadResourceTool(self, visible_name=read_name))
        self._resource_tools_registered = True
        return [list_name, read_name]

    async def ensure_started(self) -> None:
        async with self._lock:
            if self._closed:
                raise RuntimeError("MCP runtime is closed")
            if self._started:
                return
            if not self.plan.servers:
                self._started = True
                return
            timed_out_ids = {
                server.server_id
                for server in self.plan.servers
                if _startup_key(server) in _startup_timeouts
            }
            deferred_ids = timed_out_ids | {
                server.server_id
                for server in self.plan.servers
                if server.definition.defer_loading
            }
            connections = {
                server.server_id: McpConnection(
                    server,
                    credential_resolver=self._credential_resolver,
                    oauth_provider_factory=self._oauth_provider_factory,
                )
                for server in self.plan.servers
                if server.server_id not in deferred_ids
            }
            for server_id, status in tuple(self._statuses.items()):
                self._statuses[server_id] = McpServerRuntimeStatus(
                    status.server_id,
                    status.name,
                    status.source,
                    "deferred" if server_id in deferred_ids else "starting",
                    0,
                    (
                        "Startup timed out in an earlier session; "
                        "starts when first needed"
                    )
                    if server_id in timed_out_ids
                    else None,
                )
            self._publish_statuses()
            try:
                results = await asyncio.gather(
                    *(connection.start() for connection in connections.values()),
                    return_exceptions=True,
                )
            except asyncio.CancelledError:
                await asyncio.gather(
                    *(connection.close() for connection in connections.values()),
                    return_exceptions=True,
                )
                raise
            required_failures: list[str] = []
            ready: list[tuple[McpConnection, tuple[Any, ...]]] = []
            for connection, result in zip(connections.values(), results, strict=True):
                server = connection.server
                if isinstance(result, BaseException):
                    error = _failure(result)
                    if (
                        isinstance(result, TimeoutError)
                        and not server.definition.required
                    ):
                        _startup_timeouts.add(_startup_key(server))
                        error += "; new sessions start it only when first needed"
                    self._statuses[server.server_id] = McpServerRuntimeStatus(
                        server.server_id,
                        server.name,
                        server.source.value,
                        "failed",
                        0,
                        error,
                    )
                    logger.warning("MCP server '{}' failed: {}", server.name, error)
                    await connection.close()
                    if server.definition.required:
                        required_failures.append(f"{server.name}: {error}")
                    continue
                self._connections[server.server_id] = connection
                ready.append((connection, result))

            if required_failures:
                await self._close_connections()
                self._publish_statuses()
                raise McpStartupError(
                    "Required MCP server startup failed: "
                    + "; ".join(required_failures)
                )

            used = set(self.registry.tool_names)
            registered: list[str] = []
            for connection, definitions in ready:
                registered.extend(
                    self._register_server_tools(connection, definitions, used=used)
                )
                self._report_tool_changes(connection, definitions)
            # Only a server that actually has resources earns the two extra
            # tool schemas: FastMCP advertises the capability even when the
            # list is empty, and every schema is paid for on every request.
            if any(connection.resource_count > 0 for connection, _ in ready):
                registered.extend(self._ensure_resource_tools(used=used))
            if deferred_ids:
                activation_name = visible_tool_name(
                    "deepcode_runtime",
                    "activate_server",
                    used=used,
                )
                self.registry.register(
                    _ActivateMcpServerTool(
                        self,
                        name=activation_name,
                        server_ids=tuple(sorted(deferred_ids)),
                        timed_out_ids=tuple(sorted(timed_out_ids)),
                    )
                )
                registered.append(activation_name)
            self._registered_tools = tuple(registered)
            self._started = True
            self._publish_statuses()

    async def activate_server(self, server_id: str) -> bool:
        """Start one MCP server on demand and register its tools.

        Deferred servers (``deferLoading: true``, or one whose startup timed
        out earlier in this process) are skipped by :meth:`ensure_started`;
        call this to bring one up when it is actually needed. Idempotent:
        returns ``True`` immediately when the server is already ready. Returns
        ``False`` for unknown servers or when startup fails (status is set to
        ``failed``).
        """
        if not self._started:
            if self._closed:
                return False
            try:
                await self.ensure_started()
            except RuntimeError:
                if self._closed:
                    return False
                raise
        async with self._lock:
            if self._closed:
                return False
            existing = self._connections.get(server_id)
            if existing is not None and existing.ready:
                return True
            server = next(
                (s for s in self.plan.servers if s.server_id == server_id),
                None,
            )
            if server is None:
                return False
            self._statuses[server_id] = McpServerRuntimeStatus(
                server.server_id,
                server.name,
                server.source.value,
                "starting",
                0,
            )
            connection = McpConnection(
                server,
                credential_resolver=self._credential_resolver,
                oauth_provider_factory=self._oauth_provider_factory,
            )
            try:
                definitions = await connection.start()
            except asyncio.CancelledError:
                await connection.close()
                self._statuses[server_id] = McpServerRuntimeStatus(
                    server.server_id,
                    server.name,
                    server.source.value,
                    "deferred"
                    if server.definition.defer_loading
                    or _startup_key(server) in _startup_timeouts
                    else "failed",
                    0,
                )
                self._publish_statuses()
                raise
            except BaseException as exc:  # noqa: BLE001 - startup boundary
                error = _failure(exc)
                self._statuses[server_id] = McpServerRuntimeStatus(
                    server.server_id,
                    server.name,
                    server.source.value,
                    "failed",
                    0,
                    error,
                )
                logger.warning(
                    "MCP server '{}' activation failed: {}", server.name, error
                )
                await connection.close()
                self._publish_statuses()
                return False
            self._connections[server_id] = connection
            registered = self._register_server_tools(
                connection,
                definitions,
                used=set(self.registry.tool_names),
            )
            if connection.resources_supported:
                registered.extend(
                    self._ensure_resource_tools(used=set(self.registry.tool_names))
                )
            self._registered_tools = (*self._registered_tools, *registered)
            self._report_tool_changes(connection, definitions)
            self._publish_statuses()
            return True

    def _register_server_tools(
        self,
        connection: McpConnection,
        definitions: tuple[Any, ...],
        *,
        used: set[str],
    ) -> list[str]:
        """Register one ready server's tools; returns the visible names."""
        server = connection.server
        seen_raw: set[str] = set()
        exposed_count = 0
        server_tools: list[str] = []
        for definition in sorted(definitions, key=lambda item: str(item.name)):
            raw_name = str(definition.name)
            if raw_name in seen_raw:
                logger.warning(
                    "MCP server '{}' returned duplicate tool name '{}'",
                    server.name,
                    raw_name,
                )
                continue
            seen_raw.add(raw_name)
            if not server.definition.exposes(raw_name):
                continue
            name = visible_tool_name(server.server_id, raw_name, used=used)
            adapter = McpToolAdapter(
                connection,
                definition,
                visible_name=name,
            )
            self.registry.register(adapter)
            server_tools.append(name)
            exposed_count += 1
            self._identity_entries.append(
                (
                    adapter.identity.server_id,
                    adapter.identity.raw_name,
                    adapter.identity.schema_digest,
                )
            )
        self._publish_identity_collisions()
        self._warn_unmatched_filters(server, seen_raw)
        tools = tuple(server_tools)
        self._capabilities[server.server_id] = tools
        if server.policy_key is not None:
            self._capabilities[server.policy_key] = tools
            if server.plugin_id is not None and server.plugin_server_name is not None:
                self._capabilities[
                    f"{server.plugin_id}:{server.plugin_server_name}"
                ] = tools
        self._statuses[server.server_id] = McpServerRuntimeStatus(
            server.server_id,
            server.name,
            server.source.value,
            "ready",
            exposed_count,
        )
        return server_tools

    def _publish_identity_collisions(self) -> None:
        """Recompute provider-binding overlaps and warn once per new overlap.

        A collision means two different servers advertised a tool that a model
        cannot distinguish by name or by input shape (arXiv:2611.21577: metadata
        helps recognition but does not prove origin). This is deliberately a
        warning only -- there is no client-side provider identity to reject on,
        and refusing to register a legitimate duplicate tool would break
        deployments that expose the same capability twice. Downstream readers
        can inspect :attr:`identity_collisions` instead of parsing logs.
        """
        collisions = tuple(find_identity_collisions(self._identity_entries))
        self._identity_collisions = collisions
        for collision in collisions:
            if collision.key in self._logged_collision_keys:
                continue
            self._logged_collision_keys.add(collision.key)
            what = "tool name" if collision.kind == "name" else "input schema"
            logger.warning(
                "MCP provider-binding overlap: {} {!r} is advertised by {} — "
                "the metadata does not prove which provider a call reaches.",
                what,
                collision.value,
                ", ".join(collision.server_ids),
            )

    @property
    def identity_collisions(self) -> tuple[IdentityCollision, ...]:
        """Tools two providers advertise indistinguishably (advisory only)."""
        return self._identity_collisions

    async def aclose(self) -> None:
        async with self._lock:
            if self._closed:
                return
            self._closed = True
            for name in self._registered_tools:
                self.registry.unregister(name)
            self._registered_tools = ()
            self._capabilities.clear()
            self._resource_tools_registered = False
            await self._close_connections()
            for server_id, status in tuple(self._statuses.items()):
                self._statuses[server_id] = McpServerRuntimeStatus(
                    status.server_id,
                    status.name,
                    status.source,
                    "closed",
                    0,
                )
            self._publish_statuses()
            if self._tool_observers:
                # Let a comparison that is under way finish writing: a short
                # run would otherwise end before its first record is kept.
                # Last, and it needs no connection: nothing above waits on it.
                await asyncio.wait(tuple(self._tool_observers), timeout=5)

    async def _close_connections(self) -> None:
        connections = tuple(self._connections.values())
        self._connections.clear()
        if connections:
            await asyncio.gather(
                *(connection.close() for connection in connections),
                return_exceptions=True,
            )

    def _report_tool_changes(
        self, connection: McpConnection, definitions: tuple[Any, ...]
    ) -> None:
        """Compare what the server says with its baseline, off to the side.

        The tools are registered either way, and startup does not wait: the
        store is a file with a lock, read and written by a task of its own.
        The server's entry in the MCP inventory reads the same store, so a
        change is shown there until the user accepts it.
        """
        if self._tool_baselines is None:
            return
        task = asyncio.get_running_loop().create_task(
            self._observe_tools(connection.server, definitions, connection.instructions)
        )
        self._tool_observers.add(task)
        task.add_done_callback(self._tool_observers.discard)

    async def _observe_tools(
        self,
        server: ResolvedMcpServer,
        definitions: tuple[Any, ...],
        instructions: str | None,
    ) -> None:
        assert self._tool_baselines is not None
        pending = await asyncio.to_thread(
            self._tool_baselines.observe,
            McpServerRef.of(server),
            definitions,
            instructions,
        )
        fresh = (
            [change for change in pending.changes if not change.reverted]
            if pending is not None
            else []
        )
        if not fresh:
            return
        names = [
            "its instructions" if change.tool is None else one_line(change.tool, 60)
            for change in fresh[:8]
        ]
        if len(fresh) > len(names):
            names.append(f"{len(fresh) - len(names)} more")
        # Which folder is the server's project is not known here: a Session
        # may work in a subfolder or a worktree of it. The clients name it.
        place = (
            "`."
            if server.source is McpServerSource.USER
            else " --workspace DIR`, where DIR is its project's folder."
        )
        logger.warning(
            "MCP server '{}' no longer says what it said when it was first "
            "connected or last reviewed ({}). See `deepcode mcp review {}{}",
            one_line(server.name),
            ", ".join(names),
            one_line(server.name, 2_000),
            place,
        )
        if not self._closed:
            self._publish_statuses()

    @staticmethod
    def _warn_unmatched_filters(server, discovered: set[str]) -> None:
        enabled = server.definition.enabled_tools
        if enabled is None or "*" in enabled:
            return
        unmatched = sorted(set(enabled) - discovered)
        if unmatched:
            logger.warning(
                "MCP server '{}': enabledTools not found: {}",
                server.name,
                ", ".join(unmatched),
            )

    def _publish_statuses(self) -> None:
        if self._status_observer is None:
            return
        try:
            self._status_observer(self.statuses)
        except Exception:  # noqa: BLE001 - observer boundary
            logger.exception("MCP status observer failed")


__all__ = ["McpServerRuntimeStatus", "McpSessionRuntime"]
