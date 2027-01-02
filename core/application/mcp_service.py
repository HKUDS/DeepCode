"""Safe MCP inventory and scoped atomic configuration mutations."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from loguru import logger
from pydantic import ValidationError

from core.application.config_store import ConfigStore, deep_merge
from core.application.errors import (
    ApplicationError,
    InvalidArgumentError,
    ProjectNotTrustedError,
)
from core.application.project_service import ProjectService, approved_mcp_servers
from core.config import home_config_path, project_config_path
from core.domain.project import TrustState
from core.mcp.keys import forget_keys, needed_keys, save_keys, stored_keys
from core.mcp.models import (
    McpServerDefinition,
    McpServerSource,
    ResolvedMcpServer,
    validate_no_literal_secrets,
    validate_server_name,
)
from core.mcp.oauth import (
    McpOAuthCredentialStore,
    McpOAuthFlowInfo,
    McpOAuthManager,
    create_mcp_oauth_provider,
)
from core.mcp.presets import McpPreset, McpPresetCatalog
from core.mcp.probe import McpProbeResult, probe_mcp_server
from core.mcp.resolver import (
    McpConfigResolver,
    resolve_plugin_servers,
    server_digest,
)
from core.mcp.tool_baseline import (
    McpServerRef,
    McpToolChange,
    default_tool_baselines,
)

_SERVER_FIELDS = frozenset(
    {
        "type",
        "command",
        "args",
        "cwd",
        "env",
        "envVars",
        "requiredEnvVars",
        "credentialEnv",
        "url",
        "auth",
        "headers",
        "envHttpHeaders",
        "envUrlParams",
        "bearerTokenEnvVar",
        "bearerTokenCredential",
        "enabled",
        "required",
        "supportsParallelToolCalls",
        "startupTimeoutSeconds",
        "toolTimeoutSeconds",
        "enabledTools",
        "disabledTools",
        "approvalMode",
        "tools",
        "description",
    }
)
# Maps of header / URL parameter / environment variable name to where its
# value comes from. A patch carries each one whole, so it replaces the stored
# map: merging it key by key would keep every entry the client removed.
_REPLACED_MAPS = ("credentialEnv", "envHttpHeaders", "envUrlParams")
# Stands for a value that is not shown. Clients show it as it is.
_LOOK_AGAIN = (
    "This MCP server is new or was changed. Look at what it runs now in the list "
    "of MCP servers, then turn it on there or by the ID it shows."
)
_HIDDEN = "••••••"
_SECRET_FLAG = re.compile(
    r"(?:token|api[-_]?key|password|passwd|secret|authorization|auth|header)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class McpServerInfo:
    id: str
    name: str
    plugin_id: str | None
    policy_key: str | None
    transport: str
    command: str | None
    args: tuple[str, ...]
    cwd: str | None
    url: str | None
    auth: str | None
    enabled: bool
    required: bool
    enabled_tools: tuple[str, ...] | None
    disabled_tools: tuple[str, ...]
    startup_timeout_seconds: float
    tool_timeout_seconds: float
    approval_mode: str
    description: str | None
    env_keys: tuple[str, ...]
    forwarded_env_keys: tuple[str, ...]
    required_env_keys: tuple[str, ...]
    missing_env_keys: tuple[str, ...]
    # Names only: the ones whose value was typed here and is kept privately.
    saved_key_names: tuple[str, ...]
    credential_env_keys: tuple[str, ...]
    credential_env: tuple[tuple[str, str], ...]
    header_keys: tuple[str, ...]
    env_http_headers: tuple[tuple[str, str], ...]
    env_url_params: tuple[tuple[str, str], ...]
    source: str
    configuration_state: str
    configuration_message: str
    auth_state: str
    runtime_state: str
    runtime_message: str
    tool_count: int
    resource_count: int
    prompt_count: int
    # What the server says differently from when it was first connected or
    # last reviewed, until the user accepts it (see core.mcp.tool_baseline).
    # The token names exactly these changes and is needed to accept them.
    tool_changes: tuple[McpToolChange, ...] = ()
    tool_changes_token: str | None = None
    # Over RPC the changes are bounded (see core.application.views): the count
    # is of all of them, and complete says whether all were sent in full.
    tool_change_count: int = 0
    tool_changes_complete: bool = True
    # A project's server that waits to be allowed and that the file switches off.
    off_in_file: bool = False


@dataclass(frozen=True, slots=True)
class McpInventory:
    servers: tuple[McpServerInfo, ...]
    user_config_path: str
    project_config_path: str | None


@dataclass(frozen=True, slots=True)
class McpPresetInfo:
    id: str
    display_name: str
    category: str
    description: str
    docs_url: str
    transport: str
    auth: str | None
    requires: str
    note: str
    required_environment: tuple[str, ...]
    missing_environment: tuple[str, ...]
    configured: bool


@dataclass(frozen=True, slots=True)
class McpPresetInventory:
    presets: tuple[McpPresetInfo, ...]
    source: str
    source_revision: str


@dataclass(frozen=True, slots=True)
class _RuntimeSnapshot:
    state: str
    message: str
    tool_count: int = 0
    resource_count: int = 0
    prompt_count: int = 0
    needs_login: bool = False


class McpService:
    """One mutation surface shared by App Server, Desktop, and CLI."""

    def __init__(
        self,
        projects: ProjectService,
        *,
        plugin_servers: Callable[[Path], tuple[ResolvedMcpServer, ...]] | None = None,
        credential_resolver: Callable[[str, str | None], str | None] | None = None,
        preset_catalog: McpPresetCatalog | None = None,
        oauth_manager: McpOAuthManager | None = None,
    ) -> None:
        self.projects = projects
        self._plugin_servers = plugin_servers
        self._credential_resolver = credential_resolver
        self._presets = preset_catalog or McpPresetCatalog()
        self._owns_oauth = oauth_manager is None
        self._oauth = oauth_manager or McpOAuthManager()
        self._runtime: dict[tuple[str, str], _RuntimeSnapshot] = {}
        self._listeners: dict[str, Callable[[], None]] = {}
        self._lock = threading.RLock()
        self._oauth_subscription = self._oauth.subscribe(self._on_oauth_change)

    def close(self) -> None:
        self._oauth.unsubscribe(self._oauth_subscription)
        if self._owns_oauth:
            self._oauth.close()
        with self._lock:
            self._listeners.clear()

    def subscribe_changes(self, listener: Callable[[], None]) -> str:
        token = uuid.uuid4().hex
        with self._lock:
            self._listeners[token] = listener
        return token

    def unsubscribe_changes(self, token: str) -> None:
        with self._lock:
            self._listeners.pop(token, None)

    def list(self, project_id: str | None = None) -> McpInventory:
        project = self.projects.read(project_id) if project_id is not None else None
        workspace = (
            Path(project.canonical_path).resolve(strict=True)
            if project is not None
            else None
        )
        project_path = project_config_path(workspace) if workspace is not None else None
        user_config = ConfigStore(home_config_path()).read()
        user_raw = _raw_servers(user_config)
        project_raw = (
            _raw_servers(ConfigStore(project_path).read())
            if project_path is not None and project_path.is_file()
            else {}
        )

        entries: list[McpServerInfo] = []
        # The servers a Session would connect, for the tool-change report.
        connected: dict[str, McpServerRef] = {}
        effective = dict(user_raw)
        sources = {name: ("user", home_config_path().parent) for name in user_raw}
        blocked: dict[str, Any] = {}
        why = "Project MCP configuration is blocked until the workspace is trusted"
        if project is not None and project.trust_state is not TrustState.TRUSTED:
            blocked = project_raw
        elif project is not None:
            # None: the next Turn adopts these (ProjectService.hook_approval).
            allowed = approved_mcp_servers(project)
            for name, raw in project_raw.items():
                if allowed is not None and server_digest(name, raw) not in allowed:
                    blocked[name] = raw
                    continue
                assert project_path is not None
                effective[name] = raw
                sources[name] = ("project", project_path.parent)
            why = (
                "New, or changed since you allowed it. Look at what it runs, then "
                "turn it on by its ID to use it: "
            )
        for name, raw in sorted(effective.items()):
            source, config_dir = sources[name]
            entries.append(
                _server_info(name, raw, source=source, config_dir=config_dir)
            )
            try:
                connected[name] = McpServerRef(
                    validate_server_name(name),  # as the runtime names it
                    source,
                    str(config_dir),
                    McpServerDefinition.model_validate(raw),
                )
            except (ValidationError, ValueError, TypeError):
                pass  # reported as invalid by the entry above
        for name, raw in sorted(blocked.items()):
            assert project is not None and project_path is not None
            info = _server_info(
                name,
                raw,
                source="project",
                config_dir=project_path.parent,
            )
            # Names this entry as it is now, so that turning it on allows what was
            # shown and nothing that came after.
            entry_id = f"project/{name}@{server_digest(name, raw)[:16]}"
            waits = project.trust_state is TrustState.TRUSTED
            entries.append(
                replace(
                    info,
                    id=entry_id,
                    # The project's own text, and what is being allowed.
                    args=tuple(map(str, raw["args"]))
                    if isinstance(raw, dict) and isinstance(raw.get("args"), list)
                    else info.args,
                    # Its switch is off, and turning it on allows it.
                    enabled=info.enabled and not waits,
                    off_in_file=not info.enabled,
                    configuration_state="blocked",
                    configuration_message=why + entry_id if waits else why,
                )
            )
        runtime_workspace = workspace or Path.cwd().resolve(strict=False)
        if self._plugin_servers is not None:
            contributions = resolve_plugin_servers(
                self._plugin_servers(runtime_workspace),
                user_config,
            )
            entries.extend(
                _resolved_server_info(server)
                for server in sorted(contributions, key=lambda item: item.name)
            )
            connected.update(
                (server.server_id, McpServerRef.of(server)) for server in contributions
            )
        pending = default_tool_baselines().pending(connected)
        entries = [
            self._with_tool_changes(
                self._decorate_status(entry, runtime_workspace),
                # A blocked project entry is not connected, and may share its
                # name with a user server.
                None
                if entry.configuration_state == "blocked"
                else pending.get(entry.id),
            )
            for entry in entries
        ]
        return McpInventory(
            servers=tuple(entries),
            user_config_path=str(home_config_path()),
            project_config_path=str(project_path) if project_path is not None else None,
        )

    def list_presets(self, project_id: str | None = None) -> McpPresetInventory:
        configured = {server.name for server in self.list(project_id).servers}
        return McpPresetInventory(
            presets=tuple(
                self._preset_info(preset, configured=preset.id in configured)
                for preset in self._presets.list()
            ),
            source=self._presets.bundle.source,
            source_revision=self._presets.bundle.source_revision,
        )

    def add_preset(
        self,
        preset_id: str,
        *,
        project_id: str | None = None,
        enabled: bool = False,
    ) -> McpInventory:
        preset = self._presets.get(preset_id)
        if any(server.name == preset.id for server in self.list(project_id).servers):
            raise InvalidArgumentError(f"MCP server is already configured: {preset.id}")
        definition = self._presets.materialize(preset_id, enabled=enabled)
        if definition.description is None:
            definition = definition.model_copy(
                update={"description": preset.description}
            )
        result = self.upsert(
            name=preset.id,
            patch=definition.model_dump(
                by_alias=True,
                exclude_none=True,
                exclude_defaults=True,
            ),
            scope="user",
            project_id=project_id,
        )
        return result

    def set_enabled(
        self,
        identifier: str,
        *,
        enabled: bool,
        project_id: str | None = None,
    ) -> McpInventory:
        """Enable or disable one configured server through its owning scope."""

        servers = self.list(project_id).servers
        matches = tuple(s for s in servers if identifier in (s.id, s.name))
        if not matches and not enabled and identifier.startswith("project/"):
            # The ID it was turned on by. Turning it off needs no look at it.
            name = identifier.removeprefix("project/").rpartition("@")[0]
            matches = tuple(
                s for s in servers if s.source == "project" and s.name == name
            )
        # A project's server that waits to be allowed may share its name with
        # one of the user's: the one meant is the one this would change.
        matches = tuple(m for m in matches if m.enabled != enabled) or matches
        matches = tuple(m for m in matches if m.id == identifier) or matches
        if not matches and identifier.startswith("project/"):
            raise InvalidArgumentError(_LOOK_AGAIN)
        if not matches:
            raise InvalidArgumentError(f"unknown MCP server: {identifier}")
        if len(matches) > 1:
            raise InvalidArgumentError(
                f"MCP server name is ambiguous; use its ID: {identifier}"
            )
        server = matches[0]
        if server.source == "plugin":
            raise InvalidArgumentError(
                "Plugin MCP servers are enabled through their Plugin policy"
            )
        try:
            clean_name = validate_server_name(server.name)
        except ValueError as exc:
            raise InvalidArgumentError(str(exc)) from exc
        if clean_name != server.name:
            raise InvalidArgumentError(f"invalid MCP server name: {server.name!r}")
        if enabled and server.configuration_state == "blocked":
            raw = _raw_servers(self._store("project", project_id).read()).get(
                server.name
            )
            digest = server_digest(server.name, raw)
            if identifier != server.id or not server.id.endswith(digest[:16]):
                raise InvalidArgumentError(_LOOK_AGAIN)
            _validate_project_definition(raw)
            self.projects.allow_mcp_server(project_id, digest=digest, instead_of=None)
            if raw.get("enabled", True) is True:
                # It only waited to be allowed: nothing to write in the file.
                self._publish_change()
                return self.list(project_id)
        try:
            return self.upsert(
                name=server.name,
                patch={"enabled": enabled},
                scope="project" if server.source == "project" else "user",
                project_id=project_id,
            )
        except PermissionError:
            if enabled or server.source != "project":
                raise
            # The file is not the user's to change: take back the permission.
            raw = _raw_servers(self._store("project", project_id).read())
            digest = server_digest(server.name, raw.get(server.name))
            self.projects.allow_mcp_server(project_id, digest=None, instead_of=digest)
            self._publish_change()
            return self.list(project_id)

    def probe(
        self,
        name: str,
        *,
        project_id: str | None = None,
    ) -> McpProbeResult:
        server, workspace = self._resolve_server(name, project_id)
        self._set_runtime(
            workspace,
            server.server_id,
            _RuntimeSnapshot("connecting", "Testing MCP handshake"),
        )
        result = asyncio.run(
            probe_mcp_server(
                server,
                credential_resolver=(
                    (
                        lambda connection_id: self._credential_resolver(
                            connection_id,
                            project_id,
                        )
                    )
                    if self._credential_resolver is not None
                    else None
                ),
                oauth_provider_factory=create_mcp_oauth_provider,
            )
        )
        self._set_runtime(
            workspace,
            server.server_id,
            _RuntimeSnapshot(
                "tested" if result.ok else "failed",
                (
                    "Connection test passed; the one-shot connection is closed"
                    if result.ok
                    else result.error or "Connection test failed"
                ),
                result.tool_count,
                result.resource_count,
                result.prompt_count,
                result.needs_login,
            ),
        )
        return result

    def set_keys(
        self,
        identifier: str,
        values: dict[str, str | None],
        *,
        project_id: str | None = None,
    ) -> McpInventory:
        """Keep API keys typed for one server; ``None`` forgets one."""

        server, workspace = self._resolve_server(identifier, project_id)
        try:
            save_keys(server, values)
        except ValueError as exc:
            raise InvalidArgumentError(str(exc)) from exc
        # What an earlier test said no longer describes this server.
        self._set_runtime(
            workspace,
            server.server_id,
            _RuntimeSnapshot("stopped", "Not connected in this process"),
        )
        return self.list(project_id)

    def oauth_start(
        self,
        name: str,
        *,
        project_id: str | None = None,
        open_browser: bool = True,
        reset_credentials: bool = False,
    ) -> McpOAuthFlowInfo:
        server, _workspace = self._resolve_server(name, project_id)
        return self._oauth.start(
            server,
            open_browser=open_browser,
            reset_credentials=reset_credentials,
        )

    def oauth_logout(
        self,
        name: str,
        *,
        project_id: str | None = None,
    ) -> bool:
        server, workspace = self._resolve_server(name, project_id)
        removed = self._oauth.logout(server)
        self._set_runtime(
            workspace,
            server.server_id,
            _RuntimeSnapshot("stopped", "OAuth credentials removed"),
        )
        return removed

    def oauth_cancel(
        self,
        name: str,
        *,
        project_id: str | None = None,
    ) -> bool:
        server, _workspace = self._resolve_server(name, project_id)
        self._oauth.cancel(server)
        return True

    def oauth_wait(self, flow_id: str, *, timeout: float = 300) -> McpOAuthFlowInfo:
        return self._oauth.wait(flow_id, timeout=timeout)

    @staticmethod
    def _with_tool_changes(info: McpServerInfo, pending) -> McpServerInfo:
        if pending is None:
            return info
        return replace(
            info,
            tool_changes=pending.changes,
            tool_changes_token=pending.token,
            tool_change_count=len(pending.changes),
        )

    def accept_tool_changes(
        self,
        name: str,
        token: str,
        *,
        project_id: str | None = None,
    ) -> McpInventory:
        """Take the changes ``token`` names as what the user has seen.

        ``token`` is the ``tool_changes_token`` of the changes the user read.
        If what would be shown now is anything else, nothing is accepted. The
        returned inventory tells: the server has no changes left when it was
        accepted, and shows what there is to read when it was not.
        """
        server, _workspace = self._resolve_server(name, project_id)
        if default_tool_baselines().accept(McpServerRef.of(server), token):
            self._publish_change()
        return self.list(project_id)

    def publish_runtime_status(self, workspace: str | Path, statuses) -> None:
        root = Path(workspace).expanduser().resolve(strict=False)
        for status in statuses:
            state = {
                "configured": "stopped",
                "starting": "connecting",
                "ready": "connected",
                "closed": "stopped",
            }.get(status.state, status.state)
            self._set_runtime(
                root,
                status.server_id,
                _RuntimeSnapshot(
                    state,
                    status.error or state.replace("_", " ").title(),
                    status.tool_count,
                ),
                publish=False,
            )
        self._publish_change()

    def upsert(
        self,
        *,
        name: str,
        patch: dict[str, Any],
        scope: str,
        project_id: str | None = None,
    ) -> McpInventory:
        try:
            clean_name = validate_server_name(name)
        except ValueError as exc:
            raise InvalidArgumentError(str(exc)) from exc
        unknown = set(patch) - _SERVER_FIELDS
        if unknown:
            raise InvalidArgumentError(
                f"unsupported MCP server field(s): {', '.join(sorted(unknown))}"
            )
        if not patch:
            raise InvalidArgumentError("MCP server patch must not be empty")
        store = self._store(scope, project_id)
        previous: Any = None

        def mutate(current: dict[str, Any]) -> dict[str, Any]:
            nonlocal previous  # what this changes, not what an earlier read saw
            selected = _raw_servers(current)
            previous = selected.get(clean_name)
            existing = selected.get(clean_name, {})
            base = dict(existing) if isinstance(existing, dict) else {}
            candidate = deep_merge(base, patch)
            if isinstance(patch.get("args"), (list, tuple)):
                candidate["args"] = _restore_args(patch["args"], base.get("args"))
            if _HIDDEN in str(patch.get("url") or ""):
                raise InvalidArgumentError(
                    f"The URL holds {_HIDDEN} in place of a hidden value. "
                    "Type the whole URL."
                )
            for field in _REPLACED_MAPS:
                if field in patch:
                    candidate[field] = patch[field]
            if not base and "enabled" not in candidate:
                candidate["enabled"] = False
            if patch.get("type") == "stdio":
                for field in (
                    "url",
                    "auth",
                    "headers",
                    "envHttpHeaders",
                    "envUrlParams",
                    "bearerTokenEnvVar",
                    "bearerTokenCredential",
                ):
                    if field not in patch:
                        candidate.pop(field, None)
            elif patch.get("type") in {"sse", "streamableHttp"}:
                for field in (
                    "command",
                    "args",
                    "cwd",
                    "env",
                    "envVars",
                    "requiredEnvVars",
                    "credentialEnv",
                ):
                    if field not in patch:
                        candidate.pop(field, None)
            if scope == "project":
                _validate_project_definition(candidate)
            else:
                _validate_definition(candidate)
            selected[clean_name] = candidate
            return _replace_servers(current, selected)

        written = _raw_servers(store.mutate(mutate)).get(clean_name)
        try:
            _remove_replaced_oauth_credentials(clean_name, previous, patch)
        except Exception as credential_error:
            _restore_server_entry(store, clean_name, previous, cause=credential_error)
            raise
        if scope == "project":
            allowed = approved_mcp_servers(self.projects.read(project_id))
            before = server_digest(clean_name, previous)
            # One that waits to be allowed still does: what was not changed here
            # may be something the user has not seen.
            if previous is None or allowed is None or before in allowed:
                self.projects.allow_mcp_server(
                    project_id,
                    digest=server_digest(clean_name, written),
                    instead_of=before,
                )
        self._publish_change()
        return self.list(project_id)

    def remove(
        self,
        *,
        name: str,
        scope: str,
        project_id: str | None = None,
    ) -> McpInventory:
        try:
            clean_name = validate_server_name(name)
        except ValueError as exc:
            raise InvalidArgumentError(str(exc)) from exc
        store = self._store(scope, project_id)
        previous = _raw_servers(store.read()).get(clean_name)

        def mutate(current: dict[str, Any]) -> dict[str, Any]:
            selected = _raw_servers(current)
            if clean_name not in selected:
                raise InvalidArgumentError(
                    f"MCP server is not defined in the {scope} config: {clean_name}"
                )
            selected.pop(clean_name)
            return _replace_servers(current, selected)

        store.mutate(mutate)
        try:
            _remove_oauth_credentials(clean_name, previous)
            forget_keys(McpServerSource(scope), clean_name)
        except Exception as credential_error:
            _restore_server_entry(store, clean_name, previous, cause=credential_error)
            raise
        if scope == "project":
            self.projects.allow_mcp_server(
                project_id,
                digest=None,
                instead_of=server_digest(clean_name, previous),
            )
        self._publish_change()
        return self.list(project_id)

    def _resolve_server(
        self,
        identifier: str,
        project_id: str | None,
    ) -> tuple[ResolvedMcpServer, Path]:
        project = self.projects.read(project_id) if project_id is not None else None
        workspace = (
            Path(project.canonical_path).resolve(strict=True)
            if project is not None
            else Path.cwd().resolve(strict=False)
        )
        plugin_servers = self._plugin_servers(workspace) if self._plugin_servers else ()
        plan = McpConfigResolver().resolve(
            workspace,
            project_trusted=(
                project is not None and project.trust_state is TrustState.TRUSTED
            ),
            project_servers=(
                approved_mcp_servers(project) if project is not None else None
            ),
            plugin_servers=plugin_servers,
            include_disabled=True,
        )
        matches = tuple(
            server
            for server in plan.servers
            if server.server_id == identifier or server.name == identifier
        )
        if not matches:
            for info in self.list(project_id).servers:
                if (
                    identifier in (info.id, info.name)
                    and info.configuration_state == "blocked"
                ):
                    raise InvalidArgumentError(info.configuration_message)
            raise InvalidArgumentError(f"unknown MCP server: {identifier}")
        if len(matches) > 1:
            raise InvalidArgumentError(
                f"MCP server name is ambiguous; use its ID: {identifier}"
            )
        return matches[0], workspace

    def _decorate_status(self, info: McpServerInfo, workspace: Path) -> McpServerInfo:
        with self._lock:
            snapshot = self._runtime.get((str(workspace), info.id))
        auth_state = "not_required"
        if info.auth == "oauth" and info.url:
            auth_state = self._oauth.status_for(info.id, info.name, info.url)
            if (
                info.source == McpServerSource.PLUGIN
                and auth_state == "login_required"
                and not (snapshot is not None and snapshot.needs_login)
            ):
                # Nothing is known until the server itself asks for a sign-in.
                auth_state = "not_required"
        if snapshot is None:
            snapshot = _RuntimeSnapshot("stopped", "Not connected in this process")
        return replace(
            info,
            auth_state=auth_state,
            runtime_state=snapshot.state,
            runtime_message=snapshot.message,
            tool_count=snapshot.tool_count,
            resource_count=snapshot.resource_count,
            prompt_count=snapshot.prompt_count,
        )

    def _preset_info(self, preset: McpPreset, *, configured: bool) -> McpPresetInfo:
        required = preset.required_environment
        return McpPresetInfo(
            preset.id,
            preset.display_name,
            preset.category,
            preset.description,
            preset.docs_url,
            preset.server.type,
            preset.server.auth,
            preset.requires,
            preset.note,
            required,
            tuple(name for name in required if not os.environ.get(name)),
            configured,
        )

    def _set_runtime(
        self,
        workspace: Path,
        server_id: str,
        status: _RuntimeSnapshot,
        *,
        publish: bool = True,
    ) -> None:
        with self._lock:
            self._runtime[(str(workspace.resolve(strict=False)), server_id)] = status
        if publish:
            self._publish_change()

    def _on_oauth_change(self, _flow: McpOAuthFlowInfo) -> None:
        self._publish_change()

    def _publish_change(self) -> None:
        with self._lock:
            listeners = tuple(self._listeners.values())
        for listener in listeners:
            try:
                listener()
            except Exception:  # noqa: BLE001 - event listener boundary
                logger.exception("MCP change listener failed")

    def _store(self, scope: str, project_id: str | None) -> ConfigStore:
        if scope == "user":
            return ConfigStore(home_config_path())
        if scope != "project":
            raise InvalidArgumentError("MCP config scope must be user or project")
        if project_id is None:
            raise InvalidArgumentError("projectId is required for project MCP config")
        project = self.projects.read(project_id)
        if project.trust_state is not TrustState.TRUSTED:
            raise ProjectNotTrustedError(
                "project must be trusted before its MCP config can be changed"
            )
        workspace = Path(project.canonical_path).resolve(strict=True)
        # Where `list` reads the project's servers from (see SettingsService).
        return ConfigStore(project_config_path(workspace))


def _raw_servers(config: dict[str, Any]) -> dict[str, Any]:
    servers = config.get("mcpServers", config.get("mcp_servers", {}))
    return dict(servers) if isinstance(servers, dict) else {}


def _replace_servers(
    current: dict[str, Any], servers: dict[str, Any]
) -> dict[str, Any]:
    updated = {key: value for key, value in current.items() if key != "mcp_servers"}
    if servers:
        updated["mcpServers"] = servers
    else:
        updated.pop("mcpServers", None)
    return updated


def _validate_definition(raw: dict[str, Any]) -> McpServerDefinition:
    try:
        definition = McpServerDefinition.model_validate(raw)
        validate_no_literal_secrets(definition)
        return definition
    except (ValidationError, ValueError, TypeError) as exc:
        raise InvalidArgumentError(
            f"invalid MCP server configuration: {_problem(exc)}"
        ) from exc


def _validate_project_definition(raw: dict[str, Any]) -> None:
    definition = _validate_definition(raw)
    if definition.credential_env or definition.bearer_token_credential:
        raise InvalidArgumentError(
            "Project MCP servers cannot request stored provider credentials; "
            "configure the server at user scope"
        )


def _problem(exc: Exception) -> str:
    """What is wrong, without the values pydantic repeats or its web links."""

    if not isinstance(exc, ValidationError):
        return str(exc)
    return "; ".join(
        ": ".join(
            filter(
                None,
                (
                    ".".join(str(part) for part in error["loc"]),
                    error["msg"].removeprefix("Value error, "),
                ),
            )
        )
        for error in exc.errors()[:3]
    )


def _remove_replaced_oauth_credentials(
    name: str,
    previous: Any,
    patch: dict[str, Any],
) -> None:
    if not isinstance(previous, dict) or previous.get("auth") != "oauth":
        return
    previous_url = previous.get("url")
    if not isinstance(previous_url, str) or not previous_url:
        return
    next_auth = patch.get("auth", previous.get("auth"))
    next_url = patch.get("url", previous_url)
    if next_auth != "oauth" or next_url != previous_url:
        McpOAuthCredentialStore.delete_endpoint(name, previous_url)


def _remove_oauth_credentials(name: str, previous: Any) -> None:
    if not isinstance(previous, dict) or previous.get("auth") != "oauth":
        return
    previous_url = previous.get("url")
    if isinstance(previous_url, str) and previous_url:
        McpOAuthCredentialStore.delete_endpoint(name, previous_url)


def _restore_server_entry(
    store: ConfigStore,
    name: str,
    previous: Any,
    *,
    cause: BaseException,
) -> None:
    """Roll back the settings half of a paired write whose credential half failed.

    A paired write (config entry + OAuth credentials) must land together or
    not at all: if the credential cleanup fails after the settings mutation,
    restore the exact ``previous`` entry (or drop it when the server was just
    created) so the pair keeps its old version. If the restore itself fails,
    raise an error that names both halves' state, never a silent half-pair.
    """

    def restore(current: dict[str, Any]) -> dict[str, Any]:
        selected = _raw_servers(current)
        if previous is None:
            selected.pop(name, None)
        else:
            selected[name] = previous
        return _replace_servers(current, selected)

    try:
        store.mutate(restore)
    except Exception as rollback_error:
        raise ApplicationError(
            "Paired MCP write ended half-applied: the settings entry and its "
            f"OAuth credentials may disagree for {name!r}. Credential cleanup "
            f"failed with {cause!r} and the settings rollback also failed with "
            f"{rollback_error!r}. Inspect the MCP config and stored credentials "
            "before retrying.",
            details={
                "server": name,
                "credential_error": repr(cause),
                "rollback_error": repr(rollback_error),
            },
        ) from rollback_error


def _server_info(
    name: str,
    raw: Any,
    *,
    source: str,
    config_dir: Path,
    validate_literals: bool = True,
) -> McpServerInfo:
    if not isinstance(raw, dict):
        return _invalid_server_info(name, {}, source, "Server entry must be an object")
    try:
        server = McpServerDefinition.model_validate(raw)
        if validate_literals:
            validate_no_literal_secrets(server)
    except (ValidationError, ValueError, TypeError) as exc:
        return _invalid_server_info(name, raw, source, _problem(exc))
    return _validated_server_info(
        name,
        server,
        server_id=name,
        source=source,
        config_dir=config_dir,
    )


def _resolved_server_info(server: ResolvedMcpServer) -> McpServerInfo:
    return _validated_server_info(
        server.name,
        server.definition,
        server_id=server.server_id,
        plugin_id=server.plugin_id,
        policy_key=server.policy_key,
        source=server.source.value,
        config_dir=server.config_dir,
    )


def _validated_server_info(
    name: str,
    server: McpServerDefinition,
    *,
    server_id: str,
    plugin_id: str | None = None,
    policy_key: str | None = None,
    source: str,
    config_dir: Path,
) -> McpServerInfo:
    origin = McpServerSource(source)
    needed = needed_keys(origin, server)
    saved = stored_keys(origin, server_id, server)
    missing = tuple(
        sorted(name for name in needed if not (saved.get(name) or os.environ.get(name)))
    )
    state, message = _configuration_state(
        server, config_dir=config_dir, missing=missing
    )
    return McpServerInfo(
        id=server_id,
        name=name,
        plugin_id=plugin_id,
        policy_key=policy_key,
        transport=server.type,
        command=server.command,
        args=tuple(_redact_args(list(server.args))),
        cwd=server.cwd,
        url=server.url,
        auth=server.auth,
        enabled=server.enabled,
        required=server.required,
        enabled_tools=server.enabled_tools,
        disabled_tools=server.disabled_tools,
        startup_timeout_seconds=server.startup_timeout_seconds,
        tool_timeout_seconds=server.tool_timeout_seconds,
        approval_mode=server.approval_mode.value,
        description=server.description,
        env_keys=tuple(sorted(server.env)),
        forwarded_env_keys=tuple(sorted(server.env_vars)),
        required_env_keys=tuple(sorted(needed)),
        missing_env_keys=missing,
        saved_key_names=tuple(sorted(needed & saved.keys())),
        credential_env_keys=tuple(sorted(server.credential_env)),
        credential_env=tuple(
            sorted(
                (name, reference.credential_ref)
                for name, reference in server.credential_env.items()
            )
        ),
        header_keys=tuple(
            sorted(
                {
                    *server.headers,
                    *server.env_http_headers,
                    *(
                        ["Authorization"]
                        if server.bearer_token_env_var or server.bearer_token_credential
                        else []
                    ),
                }
            )
        ),
        env_http_headers=tuple(sorted(server.env_http_headers.items())),
        env_url_params=tuple(sorted(server.env_url_params.items())),
        source=source,
        configuration_state=state,
        configuration_message=message,
        auth_state="not_required",
        runtime_state="stopped",
        runtime_message="Not connected in this process",
        tool_count=0,
        resource_count=0,
        prompt_count=0,
    )


def _invalid_server_info(
    name: str,
    raw: dict[str, Any],
    source: str,
    error: str,
) -> McpServerInfo:
    args = raw.get("args") if isinstance(raw.get("args"), list) else []
    return McpServerInfo(
        id=name,
        name=name,
        plugin_id=None,
        policy_key=None,
        transport=str(raw.get("type") or "invalid"),
        command=raw.get("command") if isinstance(raw.get("command"), str) else None,
        args=tuple(_redact_args([str(item) for item in args])),
        cwd=raw.get("cwd") if isinstance(raw.get("cwd"), str) else None,
        url=raw.get("url") if isinstance(raw.get("url"), str) else None,
        auth=raw.get("auth") if raw.get("auth") == "oauth" else None,
        enabled=raw.get("enabled", True) is not False,
        required=raw.get("required", False) is True,
        enabled_tools=None,
        disabled_tools=(),
        startup_timeout_seconds=0,
        tool_timeout_seconds=0,
        approval_mode="auto",
        description=None,
        env_keys=tuple(sorted(raw.get("env", {})))
        if isinstance(raw.get("env"), dict)
        else (),
        forwarded_env_keys=(),
        required_env_keys=(),
        missing_env_keys=(),
        saved_key_names=(),
        credential_env_keys=(),
        credential_env=(),
        header_keys=tuple(sorted(raw.get("headers", {})))
        if isinstance(raw.get("headers"), dict)
        else (),
        env_http_headers=(),
        env_url_params=(),
        source=source,
        configuration_state="invalid",
        configuration_message=error[:1_000],
        auth_state="not_required",
        runtime_state="stopped",
        runtime_message="Configuration is invalid",
        tool_count=0,
        resource_count=0,
        prompt_count=0,
    )


def _configuration_state(
    server: McpServerDefinition,
    *,
    config_dir: Path,
    missing: tuple[str, ...],
) -> tuple[str, str]:
    if not server.enabled:
        return "disabled", "Server is disabled"
    if missing:
        return (
            "missing_credentials",
            "Missing environment variable(s): " + ", ".join(missing),
        )
    if server.type == "stdio":
        command = server.command or ""
        if "/" in command or "\\" in command:
            candidate = Path(command).expanduser()
            if not candidate.is_absolute():
                candidate = config_dir / candidate
            if not candidate.is_file():
                return "invalid", "Configured command path does not exist"
        elif shutil.which(command) is None:
            return "invalid", "Configured command is not on PATH"
    else:
        parsed = urlparse(server.url or "")
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return "invalid", "Configured URL is not a valid http(s) endpoint"
    return "configured", "Configuration is ready; connection is checked on use"


def _redact_args(arguments: list[str]) -> list[str]:
    redacted: list[str] = []
    hide_next = False
    for argument in arguments:
        if hide_next:
            redacted.append(_HIDDEN)
            hide_next = False
            continue
        if "=" in argument:
            flag, _value = argument.split("=", 1)
            redacted.append(
                f"{flag}={_HIDDEN}" if _SECRET_FLAG.search(flag) else argument
            )
            continue
        redacted.append(argument)
        hide_next = argument.startswith("-") and bool(_SECRET_FLAG.search(argument))
    return redacted


def _hidden_places(arguments: Sequence[Any]) -> dict[tuple[str, str], list[int]]:
    """Where hidden values stand, by the flag before each and its own text."""

    texts = [str(argument) for argument in arguments]
    places: dict[tuple[str, str], list[int]] = {}
    for index, text in enumerate(texts):
        if _HIDDEN in text:
            flag = texts[index - 1] if index and text == _HIDDEN else ""
            places.setdefault((flag, text), []).append(index)
    return places


def _restore_args(arguments: Sequence[Any], stored: Any) -> list[Any]:
    """Arguments to save: a value still hidden is the stored one, never the mask."""

    before = [str(item) for item in stored] if isinstance(stored, list) else []
    known = _hidden_places(_redact_args(before))
    restored = list(arguments)
    for place, indexes in _hidden_places(arguments).items():
        values = [before[index] for index in known.get(place, [])]
        # With one of several gone, which one stayed cannot be told.
        if len(values) != len(indexes) or any(_HIDDEN in value for value in values):
            raise InvalidArgumentError(
                f"The hidden value of {place[0] or place[1]} cannot be kept here. "
                "Type it again."
            )
        for index, value in zip(indexes, values, strict=True):
            restored[index] = value
    return restored


__all__ = ["McpInventory", "McpServerInfo", "McpService"]
