"""Safe dispatch from a local package directory to a normalized PluginPackage."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from core.plugins.domain import (
    PluginPackage,
    PluginResourceReference,
    PluginValidationError,
    ResolvedPlugin,
)
from core.plugins.formats import (
    AGENT_PLUGIN_SCHEMA,
    VENDOR_MANIFESTS,
    AgentPluginsV1Adapter,
    VendorPluginAdapter,
)
from core.plugins.formats.agent_plugins_v1 import PLUGIN_MANIFEST_RESOURCE

MAX_PLUGIN_MANIFEST_BYTES = 64 * 1024

_ADAPTERS = {
    AGENT_PLUGIN_SCHEMA: AgentPluginsV1Adapter(),
}
_VENDOR_ADAPTERS = {schema: VendorPluginAdapter(schema) for schema in VENDOR_MANIFESTS}


def resolve_plugin(path: str | Path) -> ResolvedPlugin:
    """Resolve a plugin package without activating any of its components.

    A package written for several products is read by its portable manifest
    first, then as the product it names.
    """

    try:
        root = Path(path).expanduser().resolve(strict=True)
    except OSError as exc:
        raise PluginValidationError(f"Plugin directory is unavailable: {exc}") from exc
    if not root.is_dir():
        raise PluginValidationError("Plugin source must be a directory")

    vendor = next(
        (
            schema
            for schema, item in VENDOR_MANIFESTS.items()
            if (root / item.value).is_file()
        ),
        None,
    )
    if vendor is not None and not _is_portable(root):
        manifest = VENDOR_MANIFESTS[vendor]
        raw, revision = _read_manifest(root, manifest)
        return _resolved(
            root, vendor, _VENDOR_ADAPTERS[vendor], manifest, raw, revision
        )

    raw, revision = _read_manifest(root, PLUGIN_MANIFEST_RESOURCE)
    schema = raw.get("$schema")
    if not isinstance(schema, str) or not schema:
        raise PluginValidationError(
            "plugin.json must declare a supported Agent Plugins $schema"
        )
    adapter = _ADAPTERS.get(schema)
    if adapter is None:
        raise PluginValidationError(f"Unsupported Agent Plugins schema: {schema}")
    return _resolved(root, schema, adapter, PLUGIN_MANIFEST_RESOURCE, raw, revision)


def _resolved(
    root: Path,
    schema: str,
    adapter: AgentPluginsV1Adapter | VendorPluginAdapter,
    manifest: PluginResourceReference,
    raw: dict[str, Any],
    revision: str,
) -> ResolvedPlugin:
    metadata, diagnostics = adapter.parse_metadata(raw)
    package = PluginPackage(
        schema=schema,
        metadata=metadata,
        components=adapter.discover_components(root, raw),
        manifest=manifest,
        manifest_revision=revision,
        diagnostics=diagnostics,
    )
    return ResolvedPlugin(root=root, package=package)


def _is_portable(root: Path) -> bool:
    """Whether the root plugin.json is one this version can read."""

    try:
        raw, _revision = _read_manifest(root, PLUGIN_MANIFEST_RESOURCE)
    except PluginValidationError:
        return False
    return raw.get("$schema") in _ADAPTERS


def _read_manifest(
    root: Path, manifest: PluginResourceReference
) -> tuple[dict[str, Any], str]:
    manifest_path = root / manifest.value
    try:
        resolved_manifest = manifest_path.resolve(strict=True)
        resolved_manifest.relative_to(root)
        if not resolved_manifest.is_file():
            raise ValueError("not a regular file")
        with resolved_manifest.open("rb") as stream:
            payload = stream.read(MAX_PLUGIN_MANIFEST_BYTES + 1)
    except FileNotFoundError as exc:
        raise PluginValidationError("This folder has no plugin.json") from exc
    except (OSError, ValueError) as exc:
        raise PluginValidationError(
            f"plugin.json is unavailable or outside the Plugin root: {exc}"
        ) from exc
    if len(payload) > MAX_PLUGIN_MANIFEST_BYTES:
        raise PluginValidationError(
            f"plugin.json exceeds {MAX_PLUGIN_MANIFEST_BYTES} bytes"
        )
    try:
        raw = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_object)
    except UnicodeDecodeError as exc:
        raise PluginValidationError("plugin.json must be UTF-8 text") from exc
    except json.JSONDecodeError as exc:
        raise PluginValidationError(f"Invalid plugin.json: {exc}") from exc
    if not isinstance(raw, dict):
        raise PluginValidationError("plugin.json must contain a JSON object")

    return raw, f"sha256:{hashlib.sha256(payload).hexdigest()}"


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise PluginValidationError(f"Duplicate key in plugin.json: {key}")
        value[key] = item
    return value


__all__ = ["MAX_PLUGIN_MANIFEST_BYTES", "resolve_plugin"]
