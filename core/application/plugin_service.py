"""Frontend-neutral management of the local Agent Plugin registry."""

from __future__ import annotations

import shlex
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from core.application.errors import (
    ConflictError,
    InvalidArgumentError,
    PluginNotFoundError,
)
from core.mcp.keys import forget_keys, needed_keys
from core.mcp.models import McpServerSource
from core.mcp.oauth import McpOAuthCredentialStore
from core.plugins.domain import (
    PluginAlreadyRegisteredError,
    PluginComponent,
    PluginDiagnostic,
    PluginDiagnosticSeverity,
    PluginLoadResult,
    PluginRegistration,
    PluginRegistrationNotFoundError,
    PluginSnapshot,
    PluginSource,
    PluginSourceKind,
    ResolvedPlugin,
)
from core.plugins.host import LocalPluginHost
from core.plugins.mcp import load_plugin_mcp, plugin_policy_key, plugin_server_id
from core.plugins.resolver import resolve_plugin
from core.plugins.skill_provider import PluginSkillProvider
from core.plugins.store import PluginCatalog, PluginOrigin, PluginStore, StagedPlugin
from core.skills.provider import SkillListQuery


@dataclass(frozen=True, slots=True)
class PluginDiagnosticInfo:
    code: str
    severity: str
    message: str
    component: str | None
    resource: str | None


@dataclass(frozen=True, slots=True)
class PluginComponentInfo:
    kind: str
    status: str
    resource: str | None
    item_count: int | None
    diagnostics: tuple[PluginDiagnosticInfo, ...]


@dataclass(frozen=True, slots=True)
class PluginSkillInfo:
    name: str
    description: str


@dataclass(frozen=True, slots=True)
class PluginServerInfo:
    """What one MCP server of a plugin would start or connect to."""

    id: str
    name: str
    transport: str
    target: str
    needed_keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PluginInfo:
    id: str
    name: str
    display_name: str
    version: str | None
    description: str
    status: str
    enabled: bool
    source: str
    path: str
    schema: str | None
    manifest_path: str
    manifest_revision: str | None
    components: tuple[PluginComponentInfo, ...]
    diagnostics: tuple[PluginDiagnosticInfo, ...]
    error: str | None
    homepage: str | None
    prompts: tuple[str, ...]
    skills: tuple[PluginSkillInfo, ...]
    servers: tuple[PluginServerInfo, ...]
    # Where it was downloaded from; None for a folder of the person's own.
    origin: PluginOrigin | None


@dataclass(frozen=True, slots=True)
class PluginDiscovery:
    plugins: tuple[PluginInfo, ...]
    diagnostics: tuple[PluginDiagnosticInfo, ...]
    revision: str


@dataclass(frozen=True, slots=True)
class PluginPreview:
    """A downloaded plugin that is not installed yet, to be read first."""

    id: str
    # "new", "update" for another version of an installed one, or "same".
    change: str
    plugin: PluginInfo


@dataclass(frozen=True, slots=True)
class PluginCatalogEntryInfo:
    catalog_id: str
    name: str
    display_name: str
    description: str
    category: str | None
    homepage: str | None
    installed_id: str | None


@dataclass(frozen=True, slots=True)
class PluginMarket:
    catalogs: tuple[PluginCatalog, ...]
    entries: tuple[PluginCatalogEntryInfo, ...]


class PluginService:
    def __init__(self, host: LocalPluginHost) -> None:
        self.host = host
        self.store = PluginStore(host.registry)

    def list(self) -> PluginDiscovery:
        return self._discovery(self.host.snapshot())

    def market(self, *, refresh: bool = False) -> PluginMarket:
        """Everything the catalogs offer, and what of it is installed."""

        installed = {
            (origin.catalog, origin.entry): registration.installation_id
            for registration in self.host.registry.list()
            if (origin := self.store.origin(registration.source.path)) is not None
        }
        catalogs = self.store.catalogs(refresh=refresh)
        return PluginMarket(
            catalogs,
            tuple(
                PluginCatalogEntryInfo(
                    catalog_id=catalog.id,
                    name=entry.name,
                    display_name=entry.display_name,
                    description=entry.description,
                    category=entry.category,
                    homepage=entry.homepage,
                    installed_id=installed.get((catalog.id, entry.name)),
                )
                for catalog in catalogs
                for entry in catalog.entries
            ),
        )

    def look(self, source: str) -> PluginPreview | PluginCatalog:
        """Download what an address names, without installing it."""

        with _as_application_errors():
            found = self.store.look(source)
        return self._preview(found) if isinstance(found, StagedPlugin) else found

    def look_at_entry(self, catalog_id: str, name: str) -> PluginPreview:
        with _as_application_errors():
            return self._preview(self.store.look_at_entry(catalog_id, name))

    def look_for_update(self, plugin_id: str) -> PluginPreview | None:
        """A newer version of a downloaded plugin, or None if there is none."""

        origin = self._find(plugin_id).origin
        if origin is None:
            raise InvalidArgumentError(
                "This plugin is a folder of your own; it changes when the folder does"
            )
        with _as_application_errors():
            newer = self.store.look_for_update(origin)
            return self._preview(newer) if newer is not None else None

    def install(self, preview_id: str) -> PluginDiscovery:
        with _as_application_errors():
            self.store.install(preview_id)
            return self._discovery(self.host.refresh())

    def remove_catalog(self, catalog_id: str) -> PluginMarket:
        with _as_application_errors():
            self.store.remove_catalog(catalog_id)
        return self.market()

    def add(self, path: str) -> PluginDiscovery:
        with _as_application_errors():
            plugin = resolve_plugin(path)
            self.host.registry.add(plugin)
            return self._discovery(self.host.refresh())

    def set_enabled(self, plugin_id: str, *, enabled: bool) -> PluginDiscovery:
        with _as_application_errors():
            self.host.registry.set_enabled(plugin_id, enabled)
            return self._discovery(self.host.refresh())

    def remove(self, plugin_id: str) -> PluginInfo:
        """Unregister a plugin, and delete it if DeepCode downloaded it."""

        current = self._find(plugin_id)
        with _as_application_errors():
            self.host.registry.remove(current.id)
            self.host.refresh()
            self.store.delete(Path(current.path))
            for server in current.servers:
                forget_keys(McpServerSource.PLUGIN, server.id)
                McpOAuthCredentialStore.delete_server(
                    plugin_policy_key(current.name, server.name)
                )
        return current

    def _find(self, plugin_id: str) -> PluginInfo:
        current = next(
            (
                plugin
                for plugin in self.list().plugins
                if plugin.id == plugin_id or plugin.name == plugin_id
            ),
            None,
        )
        if current is None:
            raise PluginNotFoundError(f"Plugin is not registered: {plugin_id}")
        return current

    def _preview(self, staged: StagedPlugin) -> PluginPreview:
        registration = PluginRegistration(
            f"plg_{staged.id[:24]}",
            staged.plugin.name,
            PluginSource(PluginSourceKind.LINKED_DIRECTORY, staged.plugin.root),
            enabled=False,
        )
        known = next(
            (
                self.store.origin(item.source.path)
                for item in self.host.registry.list()
                if item.name == staged.plugin.name
            ),
            None,
        )
        return PluginPreview(
            staged.id,
            "new"
            if known is None
            else "same"
            if known.tree == staged.origin.tree
            else "update",
            _plugin_info(
                PluginLoadResult(
                    registration,
                    staged.plugin,
                    diagnostics=_component_diagnostics(staged.plugin),
                ),
                staged.origin,
            ),
        )

    def _discovery(self, snapshot: PluginSnapshot) -> PluginDiscovery:
        return PluginDiscovery(
            plugins=tuple(
                _plugin_info(result, self.store.origin(result.registration.source.path))
                for result in snapshot.plugins
            ),
            diagnostics=tuple(_diagnostic_info(item) for item in snapshot.diagnostics),
            revision=snapshot.revision,
        )

    def subscribe_changes(self, listener: Callable[[PluginDiscovery], None]) -> int:
        return self.host.subscribe(lambda snapshot: listener(self._discovery(snapshot)))

    def unsubscribe_changes(self, token: int) -> None:
        self.host.unsubscribe(token)

    def close(self) -> None:
        self.host.close()


@contextmanager
def _as_application_errors() -> Iterator[None]:
    try:
        yield
    except PluginAlreadyRegisteredError as exc:
        raise ConflictError(str(exc)) from exc
    except PluginRegistrationNotFoundError as exc:
        raise PluginNotFoundError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidArgumentError(str(exc)) from exc


def _component_diagnostics(plugin: ResolvedPlugin) -> tuple[PluginDiagnostic, ...]:
    return (
        *plugin.package.diagnostics,
        *(item for part in plugin.package.components for item in part.diagnostics),
    )


def _skills(
    plugin: ResolvedPlugin, installation_id: str
) -> tuple[tuple[PluginSkillInfo, ...], tuple[PluginDiagnosticInfo, ...]]:
    catalog = PluginSkillProvider(
        plugin, installation_id=installation_id, workspace=plugin.root
    ).list(SkillListQuery())
    return (
        tuple(
            PluginSkillInfo(record.name, record.description)
            for record in catalog.records
        ),
        tuple(
            PluginDiagnosticInfo(
                "plugin.skill_skipped",
                PluginDiagnosticSeverity.WARNING.value,
                warning.replace(f"{plugin.root}/", ""),
                "skills",
                None,
            )
            for warning in catalog.warnings
            if "skipped invalid Skill" in warning
        ),
    )


def _servers(plugin: ResolvedPlugin) -> tuple[PluginServerInfo, ...]:
    return tuple(
        PluginServerInfo(
            id=plugin_server_id(plugin.name, template.name),
            name=template.name,
            transport=template.definition.type,
            target=template.definition.url
            or shlex.join(
                (template.definition.command or "", *template.definition.args)
            ),
            needed_keys=tuple(
                sorted(needed_keys(McpServerSource.PLUGIN, template.definition))
            ),
        )
        for template in load_plugin_mcp(plugin).servers
    )


def _plugin_info(result: PluginLoadResult, origin: PluginOrigin | None) -> PluginInfo:
    registration = result.registration
    plugin = result.plugin
    metadata = plugin.package.metadata if plugin is not None else None
    skills, skipped = (
        _skills(plugin, registration.installation_id)
        if plugin is not None
        else ((), ())
    )
    return PluginInfo(
        id=registration.installation_id,
        name=metadata.name if metadata is not None else registration.name,
        display_name=(metadata.display_name if metadata is not None else None)
        or registration.name,
        version=metadata.version if metadata is not None else None,
        description=metadata.description if metadata is not None else "",
        status=result.status.value,
        enabled=registration.enabled,
        source=registration.source.kind.value if origin is None else "downloaded",
        path=str(registration.source.path),
        schema=plugin.package.schema if plugin is not None else None,
        manifest_path=str(
            plugin.manifest_path
            if plugin is not None
            else registration.source.path / "plugin.json"
        ),
        manifest_revision=(
            plugin.package.manifest_revision if plugin is not None else None
        ),
        components=(
            tuple(_component_info(component) for component in plugin.package.components)
            if plugin is not None
            else ()
        ),
        diagnostics=(
            *(_diagnostic_info(item) for item in result.diagnostics),
            *skipped,
        ),
        error=result.error,
        homepage=metadata.homepage if metadata is not None else None,
        prompts=metadata.prompts if metadata is not None else (),
        skills=skills,
        servers=_servers(plugin) if plugin is not None else (),
        origin=origin,
    )


def _component_info(component: PluginComponent) -> PluginComponentInfo:
    return PluginComponentInfo(
        kind=component.kind.value,
        status=component.status.value,
        resource=component.resource.value if component.resource is not None else None,
        item_count=component.item_count,
        diagnostics=tuple(_diagnostic_info(item) for item in component.diagnostics),
    )


def _diagnostic_info(diagnostic: PluginDiagnostic) -> PluginDiagnosticInfo:
    return PluginDiagnosticInfo(
        code=diagnostic.code,
        severity=diagnostic.severity.value,
        message=diagnostic.message,
        component=(
            diagnostic.component.value if diagnostic.component is not None else None
        ),
        resource=diagnostic.resource,
    )


__all__ = [
    "PluginComponentInfo",
    "PluginDiagnosticInfo",
    "PluginDiscovery",
    "PluginInfo",
    "PluginService",
]
