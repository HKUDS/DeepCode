"""Plugin catalogs and downloads, kept in folders DeepCode owns.

Nothing here runs a package. Git fetches files over HTTPS, and only when a
person opens a catalog, looks at a plugin, or updates one. What they looked at
is the copy that gets installed, so it cannot change in between.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

from core.file_lock import exclusive_file_lock
from core.plugins.domain import (
    PluginAlreadyRegisteredError,
    PluginError,
    PluginValidationError,
    ResolvedPlugin,
)
from core.plugins.formats import VENDOR_MANIFESTS
from core.plugins.registry import LocalPluginRegistry
from core.plugins.resolver import resolve_plugin
from core.private_storage import ensure_private_directory
from core.safe_git import safe_git_options

_GIT_TIMEOUT_SECONDS = 150
_PREVIEW_SECONDS = 3_600
_MAX_FILES = 20_000
_MAX_BYTES = 200 * 1024 * 1024
_MAX_CATALOG_BYTES = 4 * 1024 * 1024
_ALLOWED_PROTOCOLS = ("https",)
_CATALOG_FILES = (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json")
_MANIFEST_FILES = ("plugin.json", *(item.value for item in VENDOR_MANIFESTS.values()))
_COMPONENT_FIELDS = (
    *("skills", "mcpServers", "commands", "agents", "hooks", "lspServers"),
)
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
_FOLDER = re.compile(r"[A-Za-z0-9._@+-][A-Za-z0-9._@+ /-]*")
_ID = re.compile(r"[0-9a-f]{32}")


@dataclass(frozen=True, slots=True)
class PluginOrigin:
    """Where a downloaded plugin came from, so that it can be updated."""

    url: str
    path: str = ""
    ref: str | None = None
    commit: str = ""
    # Names the folder's exact content: two commits with the same tree hold
    # the same plugin.
    tree: str = ""
    catalog: str | None = None
    entry: str | None = None


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    name: str
    display_name: str
    description: str
    category: str | None
    homepage: str | None
    raw: dict[str, Any]


@dataclass(frozen=True, slots=True)
class PluginCatalog:
    id: str
    name: str
    url: str
    ref: str | None
    commit: str
    fetched_at: int
    entries: tuple[CatalogEntry, ...]
    removable: bool
    error: str | None = None


@dataclass(frozen=True, slots=True)
class StagedPlugin:
    id: str
    plugin: ResolvedPlugin
    origin: PluginOrigin


# Read from their own public repositories when the catalog is first opened.
_BUILTIN_CATALOGS = {
    "claude": (
        "Claude Code",
        "https://github.com/anthropics/claude-plugins-official.git",
    ),
    "codex": ("Codex", "https://github.com/openai/plugins.git"),
}


class PluginStore:
    """Catalogs, looked-at plugins and installed copies under one folder."""

    def __init__(self, registry: LocalPluginRegistry) -> None:
        self.registry = registry
        # Resolved like the registered paths it is compared with.
        self.root = registry.path.parent.resolve()
        self._catalogs = self.root / "catalogs"
        self._staging = self.root / "staging"
        self._installed = self.root / "installed"

    # Catalogs ---------------------------------------------------------------

    def catalogs(self, *, refresh: bool = False) -> tuple[PluginCatalog, ...]:
        """Every known catalog, fetching the ones that were never read."""

        saved = {catalog.id: catalog for catalog in self._saved_catalogs()}
        wanted = {
            catalog_id: PluginOrigin(url)
            for catalog_id, (_name, url) in _BUILTIN_CATALOGS.items()
            if refresh or catalog_id not in saved
        }
        if refresh:
            wanted |= {
                item.id: PluginOrigin(item.url, ref=item.ref)
                for item in saved.values()
                if item.removable
            }

        def update(item: tuple[str, PluginOrigin]) -> PluginCatalog:
            catalog_id, source = item
            try:
                return self._fetch_catalog(catalog_id, source)
            except (PluginError, OSError) as exc:
                old = saved.get(catalog_id)
                name = old.name if old else _BUILTIN_CATALOGS[catalog_id][0]
                return PluginCatalog(
                    id=catalog_id,
                    name=name,
                    url=source.url,
                    ref=source.ref,
                    commit=old.commit if old else "",
                    fetched_at=old.fetched_at if old else 0,
                    entries=old.entries if old else (),
                    removable=catalog_id not in _BUILTIN_CATALOGS,
                    error=str(exc),
                )

        if wanted:
            with ThreadPoolExecutor(max_workers=4) as pool:
                saved |= {item.id: item for item in pool.map(update, wanted.items())}
        order = [*_BUILTIN_CATALOGS, *sorted(saved.keys() - _BUILTIN_CATALOGS.keys())]
        return tuple(saved[catalog_id] for catalog_id in order if catalog_id in saved)

    def remove_catalog(self, catalog_id: str) -> None:
        path = self._catalog_path(catalog_id)
        if catalog_id in _BUILTIN_CATALOGS or not path.is_file():
            raise PluginError(f"Not a catalog that was added here: {catalog_id}")
        path.unlink()

    # Looking at one plugin --------------------------------------------------

    def look(self, text: str) -> StagedPlugin | PluginCatalog:
        """Download what an address names: a plugin, or a catalog of them."""

        source = parse_source(text)
        with _Checkout(self._staging, source) as checkout:
            folder = checkout.folder
            if any((folder / name).is_file() for name in _MANIFEST_FILES):
                return self._stage(checkout, source, None)
            if any((folder / name).is_file() for name in _CATALOG_FILES):
                key = f"{source.url}\0{source.ref or ''}".encode()
                return self._save_catalog(
                    f"c{sha256(key).hexdigest()[:15]}", source, checkout
                )
        raise PluginValidationError(
            "There is no plugin here. A plugin has a plugin.json, "
            ".claude-plugin/plugin.json or .codex-plugin/plugin.json"
        )

    def look_at_entry(self, catalog_id: str, name: str) -> StagedPlugin:
        catalog = next(
            (item for item in self._saved_catalogs() if item.id == catalog_id), None
        )
        entry = next(
            (item for item in catalog.entries if item.name == name) if catalog else (),
            None,
        )
        if catalog is None or entry is None:
            raise PluginError(f"This catalog has no plugin named {name}")
        source = _entry_source(catalog, entry.raw)
        with _Checkout(self._staging, source) as checkout:
            return self._stage(checkout, source, entry.raw)

    def look_for_update(self, origin: PluginOrigin) -> StagedPlugin | None:
        """Download a newer version of an installed plugin, or None."""

        if origin.catalog is None or origin.entry is None:
            source = PluginOrigin(origin.url, origin.path, origin.ref)
            if _remote_commit(self._staging, source) == origin.commit:
                return None
            with _Checkout(self._staging, source) as checkout:
                if checkout.tree == origin.tree:
                    return None
                return self._stage(checkout, source, None)
        catalog = next(
            (item for item in self._saved_catalogs() if item.id == origin.catalog), None
        )
        if catalog is None:
            raise PluginError("The catalog this plugin came from was removed")
        catalog = self._fetch_catalog(
            catalog.id, PluginOrigin(catalog.url, ref=catalog.ref)
        )
        entry = next(
            (item for item in catalog.entries if item.name == origin.entry), None
        )
        if entry is None:
            raise PluginError("The catalog no longer offers this plugin")
        source = _entry_source(catalog, entry.raw)
        if source.ref == origin.commit:
            return None
        with _Checkout(self._staging, source) as checkout:
            if checkout.tree == origin.tree:
                return None
            return self._stage(checkout, source, entry.raw)

    # Installing -------------------------------------------------------------

    def install(self, staged_id: str) -> ResolvedPlugin:
        """Move a looked-at copy into place, replacing an earlier version."""

        staged = self._staging / staged_id
        if not _ID.fullmatch(staged_id) or not (staged / "origin.json").is_file():
            raise PluginError("This preview has expired. Open the plugin again")
        plugin = resolve_plugin(staged / "package")
        target = self._installed / plugin.name
        old = self._staging / f"{uuid.uuid4().hex}.old"
        with exclusive_file_lock(self.root / "install.lock"):
            known = next(
                (item for item in self.registry.list() if item.name == plugin.name),
                None,
            )
            if known is not None and known.source.path != target / "package":
                raise PluginAlreadyRegisteredError(
                    f"Another plugin named {plugin.name} is already added from "
                    f"{known.source.path}"
                )
            ensure_private_directory(self._installed)
            if target.exists():
                os.replace(target, old)
            try:
                os.replace(staged, target)
                installed = resolve_plugin(target / "package")
                if known is None:
                    self.registry.add(installed)
            except (OSError, ValueError):
                if target.exists():
                    _delete(target)
                if old.exists():
                    os.replace(old, target)
                raise
        _delete(old)
        return installed

    def origin(self, path: Path) -> PluginOrigin | None:
        """Where a registered folder was downloaded from; None if it was not."""

        if path.name != "package" or path.parent.parent != self._installed:
            return None
        try:
            return PluginOrigin(
                **json.loads((path.parent / "origin.json").read_bytes())
            )
        except (OSError, TypeError, ValueError):
            return None

    def delete(self, path: Path) -> None:
        """Delete an installed copy. A folder of the person's own is kept."""

        if path.name == "package" and path.parent.parent == self._installed:
            _delete(path.parent)

    # Private ----------------------------------------------------------------

    def _stage(
        self, checkout: _Checkout, source: PluginOrigin, entry: dict[str, Any] | None
    ) -> StagedPlugin:
        checkout.fetch_all()
        self._forget_old_previews()
        staged = self._staging / uuid.uuid4().hex
        ensure_private_directory(staged)
        try:
            origin = PluginOrigin(
                url=source.url,
                path=source.path,
                ref=source.ref,
                commit=checkout.commit,
                tree=checkout.tree,
                catalog=source.catalog,
                entry=source.entry,
            )
            os.replace(checkout.folder, staged / "package")
            if not source.path:
                _delete(staged / "package" / ".git")
            _require_reasonable_size(staged / "package")
            if entry is not None:
                _complete_manifest(staged / "package", entry)
            plugin = resolve_plugin(staged / "package")
            (staged / "origin.json").write_text(
                json.dumps(asdict(origin)), encoding="utf-8"
            )
        except BaseException:
            _delete(staged)
            raise
        return StagedPlugin(staged.name, plugin, origin)

    def _forget_old_previews(self) -> None:
        for path in self._staging.iterdir() if self._staging.is_dir() else ():
            try:
                if time.time() - path.stat().st_mtime > _PREVIEW_SECONDS:
                    _delete(path)
            except OSError:
                continue

    def _catalog_path(self, catalog_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9]{1,32}", catalog_id):
            raise PluginError("Unknown plugin catalog")
        return self._catalogs / f"{catalog_id}.json"

    def _fetch_catalog(self, catalog_id: str, source: PluginOrigin) -> PluginCatalog:
        saved = next(
            (item for item in self._saved_catalogs() if item.id == catalog_id), None
        )
        if saved and _remote_commit(self._staging, source) == saved.commit:
            return saved
        with _Checkout(self._staging, source) as checkout:
            return self._save_catalog(catalog_id, source, checkout)

    def _save_catalog(
        self, catalog_id: str, source: PluginOrigin, checkout: _Checkout
    ) -> PluginCatalog:
        found = next(
            (
                checkout.folder / name
                for name in _CATALOG_FILES
                if (checkout.folder / name).is_file()
            ),
            None,
        )
        if found is None:
            raise PluginValidationError("There is no plugin catalog at this address")
        if found.stat().st_size > _MAX_CATALOG_BYTES:
            raise PluginValidationError("The plugin catalog is too large")
        try:
            raw = json.loads(found.read_bytes())
        except ValueError as exc:
            raise PluginValidationError(f"Invalid plugin catalog: {exc}") from exc
        if not isinstance(raw, dict) or not isinstance(raw.get("plugins"), list):
            raise PluginValidationError("The plugin catalog lists no plugins")
        _describe_entries(checkout, raw)
        saved = {
            "url": source.url,
            "ref": source.ref,
            "path": source.path,
            "commit": checkout.commit,
            "fetchedAt": int(time.time()),
            "catalog": raw,
        }
        path = self._catalog_path(catalog_id)
        ensure_private_directory(path.parent)
        temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        temporary.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, path)
        return _catalog(catalog_id, saved)

    def _saved_catalogs(self) -> tuple[PluginCatalog, ...]:
        catalogs = []
        paths = self._catalogs.glob("*.json") if self._catalogs.is_dir() else ()
        for path in sorted(paths):
            try:
                catalogs.append(_catalog(path.stem, json.loads(path.read_bytes())))
            except (AttributeError, KeyError, OSError, TypeError, ValueError):
                continue  # Unreadable: a built-in one is simply fetched again.
        return tuple(catalogs)


def parse_source(text: str) -> PluginOrigin:
    """Read ``owner/repo``, a GitHub page or an HTTPS Git address.

    ``#name`` picks a branch, tag or commit.
    """

    value, _, ref = text.strip().partition("#")
    value = value.strip().rstrip("/")
    path = ""
    if _REPOSITORY.fullmatch(value):
        value = f"https://github.com/{value}"
    elif "://" not in value and value.lower().startswith("github.com/"):
        value = f"https://{value}"
    parsed = urlparse(value)
    if (
        parsed.scheme not in _ALLOWED_PROTOCOLS
        or (parsed.scheme == "https" and not parsed.hostname)
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
    ):
        raise PluginValidationError(
            "Enter owner/repo or an https:// address without a password in it"
        )
    if parsed.hostname in {"github.com", "www.github.com"}:
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 2:
            raise PluginValidationError("Enter the address of a GitHub repository")
        repository = parts[1].removesuffix(".git")
        if len(parts) > 3 and parts[2] in {"tree", "blob"}:
            ref, path = ref or parts[3], "/".join(parts[4:])
        value = f"https://github.com/{parts[0]}/{repository}.git"
    return PluginOrigin(
        value, _clean_folder(path), _clean_ref(ref.strip()) if ref.strip() else None
    )


def _clean_ref(value: str) -> str:
    if len(value) > 200 or not _REF.fullmatch(value) or ".." in value:
        raise PluginValidationError(f"Not a branch, tag or commit: {value}")
    return value


def _clean_folder(value: str) -> str:
    folder = PurePosixPath(value.removeprefix("./")).as_posix()
    if folder == ".":
        return ""
    if not _FOLDER.fullmatch(folder) or ".." in folder.split("/"):
        raise PluginValidationError(f"Not a folder in the repository: {value}")
    return folder


def _catalog(catalog_id: str, saved: dict[str, Any]) -> PluginCatalog:
    raw = saved["catalog"]
    interface = raw.get("interface")
    title = interface.get("displayName") if isinstance(interface, dict) else None
    builtin = _BUILTIN_CATALOGS.get(catalog_id)
    catalog = PluginCatalog(
        id=catalog_id,
        name=builtin[0] if builtin else str(title or raw.get("name") or saved["url"]),
        url=saved["url"],
        ref=saved["ref"],
        commit=saved["commit"],
        fetched_at=saved["fetchedAt"],
        entries=(),
        removable=builtin is None,
    )
    base = {"path": saved.get("path") or "", "root": _plugin_root(raw)}
    entries = []
    for item in raw["plugins"]:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        item = {**item, "_base": base}
        try:
            _entry_source(catalog, item)
        except PluginError:
            continue  # Fetched some other way than Git, so not offered.
        interface = item.get("interface")
        interface = interface if isinstance(interface, dict) else {}
        entries.append(
            CatalogEntry(
                name=item["name"],
                display_name=_line(
                    item.get("displayName") or interface.get("displayName"), 80
                )
                or item["name"],
                description=_line(
                    item.get("description") or interface.get("shortDescription"), 240
                ),
                category=_line(item.get("category"), 40) or None,
                homepage=_line(item.get("homepage"), 300) or None,
                raw=item,
            )
        )
    entries.sort(key=lambda item: item.display_name.casefold())
    return PluginCatalog(**{**_fields(catalog), "entries": tuple(entries)})


def _describe_entries(checkout: _Checkout, raw: dict[str, Any]) -> None:
    """Take a name and a line about each plugin from its own manifest.

    Codex's catalog lists only where its plugins are.
    """

    silent = [
        item
        for item in raw["plugins"]
        if isinstance(item, dict)
        and not item.get("description")
        and isinstance(item.get("source"), str | dict)
    ]
    if not silent:
        return
    checkout.only("**/plugin.json")
    for item in silent:
        source = item["source"]
        path = source if isinstance(source, str) else source.get("path")
        try:
            folder = checkout.folder / _plugin_root(raw) / _clean_folder(path or "")
            manifest = next(
                json.loads((folder / name).read_bytes())
                for name in _MANIFEST_FILES
                if (folder / name).is_file()
            )
            interface = manifest.get("interface") or {}
            item["description"] = manifest.get("description") or interface.get(
                "shortDescription"
            )
            item.setdefault("displayName", interface.get("displayName"))
        except (AttributeError, OSError, StopIteration, ValueError):
            continue  # Shown by its name alone.


def _fields(catalog: PluginCatalog) -> dict[str, Any]:
    return {name: getattr(catalog, name) for name in catalog.__slots__}


def _plugin_root(raw: dict[str, Any]) -> str:
    metadata = raw.get("metadata")
    root = metadata.get("pluginRoot") if isinstance(metadata, dict) else None
    return root if isinstance(root, str) else ""


def _line(value: Any, limit: int) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    return text if len(text) <= limit else f"{text[: limit - 1].rstrip()}…"


def _entry_source(catalog: PluginCatalog, entry: dict[str, Any]) -> PluginOrigin:
    source = entry.get("source")
    if isinstance(source, str):
        source = {"source": "local", "path": source}
    if not isinstance(source, dict):
        raise PluginValidationError("The catalog does not say where this plugin is")
    kind = source.get("source")
    path = source.get("path") or ""
    ref = source.get("sha") or source.get("commit") or source.get("ref")
    if not isinstance(path, str) or not isinstance(ref, str | None):
        raise PluginValidationError("The catalog's address for this plugin is invalid")
    if kind == "local":
        base = entry["_base"]
        path = "/".join(
            part
            for part in (base["path"], _clean_folder(base["root"]), _clean_folder(path))
            if part
        )
        # Pinned to the commit the catalog was read at.
        url, ref = catalog.url, catalog.commit
    elif kind == "github" and isinstance(source.get("repo"), str):
        url = parse_source(source["repo"]).url
    elif kind in {"url", "git-subdir"} and isinstance(source.get("url"), str):
        url = parse_source(source["url"]).url
    else:
        raise PluginValidationError(f"Plugins from {kind!r} are not supported")
    return PluginOrigin(
        url,
        _clean_folder(path),
        _clean_ref(ref) if ref else None,
        catalog=catalog.id,
        entry=entry["name"],
    )


def _complete_manifest(package: Path, entry: dict[str, Any]) -> None:
    """Let a catalog describe a package that does not fully describe itself."""

    manifests = [package / name for name in _MANIFEST_FILES]
    extra = {name: entry[name] for name in _COMPONENT_FIELDS if name in entry}
    existing = next((path for path in manifests if path.is_file()), None)
    if existing is not None and not extra:
        return
    current: Any = {}
    if existing is not None:
        try:
            current = json.loads(existing.read_bytes())
        except ValueError:
            return  # Reported as invalid when it is read.
    described = {
        name: entry[name]
        for name in ("name", "version", "description", "author", "homepage")
        if name in entry
    }
    target = package / VENDOR_MANIFESTS["claude-plugin"].value
    if existing is None or existing == target:
        target.parent.mkdir(exist_ok=True)
        target.write_text(
            json.dumps({**described, **extra, **current}), encoding="utf-8"
        )


def _require_reasonable_size(folder: Path) -> None:
    files = size = 0
    for directory, _folders, names in os.walk(folder):
        for name in names:
            files += 1
            size += os.lstat(os.path.join(directory, name)).st_size
        if files > _MAX_FILES or size > _MAX_BYTES:
            raise PluginValidationError(
                "This is too large for a plugin. Point at the plugin's own folder"
            )


def _delete(path: Path) -> None:
    def make_writable(function, target, _error) -> None:
        # Git keeps its objects read-only, which Windows will not delete.
        os.chmod(target, stat.S_IWRITE)
        function(target)

    if path.exists():
        shutil.rmtree(path, onexc=make_writable)


class _Checkout:
    """One commit of a repository, fetched only as far as it is needed."""

    def __init__(self, parent: Path, source: PluginOrigin) -> None:
        self._source = source
        self._directory = ensure_private_directory(parent) / f"{uuid.uuid4().hex}.git"
        self.folder = self._directory / source.path if source.path else self._directory

    def __enter__(self) -> _Checkout:
        self._directory.mkdir()
        try:
            self._git("init", "-q")
            self._git("remote", "add", "origin", self._source.url)
            self._git(
                *("fetch", "-q", "--depth", "1", "--no-tags", "--filter=blob:none"),
                *("origin", self._source.ref or "HEAD"),
            )
            # What says what this is comes first; the rest only if it is wanted.
            self.only(*_MANIFEST_FILES, *_CATALOG_FILES)
            self._git("checkout", "-q", "--detach", "FETCH_HEAD")
            self.commit = self._git("rev-parse", "HEAD")
            try:
                self.tree = self._git("rev-parse", f"HEAD:{self._source.path}")
            except PluginError as exc:
                raise PluginValidationError(
                    f"The repository has no folder {self._source.path}"
                ) from exc
        except BaseException:
            _delete(self._directory)
            raise
        return self

    def __exit__(self, *_exc: object) -> None:
        _delete(self._directory)

    def fetch_all(self) -> None:
        if self._source.path:
            self.only("")
        else:
            self._git("sparse-checkout", "disable")

    def only(self, *names: str) -> None:
        prefix = f"/{self._source.path}" if self._source.path else ""
        self._git(
            *("sparse-checkout", "set", "--no-cone"),
            *(f"{prefix}/{name}" for name in names),
        )

    def _git(self, *arguments: str) -> str:
        return _git(self._directory, self._source.url, *arguments)


def _remote_commit(parent: Path, source: PluginOrigin) -> str | None:
    """The commit an address stands at now, asked without downloading it."""

    listed = _git(
        ensure_private_directory(parent),
        source.url,
        *("ls-remote", source.url, source.ref or "HEAD"),
    )
    return listed.split()[0] if listed else None


def _git(directory: Path, url: str, *arguments: str) -> str:
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}
    } | {"GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1", "LC_ALL": "C"}
    try:
        done = subprocess.run(
            [
                "git",
                *safe_git_options(directory),
                *("-c", "protocol.allow=never"),
                *(
                    option
                    for protocol in _ALLOWED_PROTOCOLS
                    for option in ("-c", f"protocol.{protocol}.allow=always")
                ),
                # A link could lead out of the package; it becomes a file.
                *("-c", "core.symlinks=false"),
                *("-c", "core.autocrlf=false"),
                *arguments,
            ],
            cwd=directory,
            env=environment,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_GIT_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise PluginError("Git is needed to download plugins") from exc
    except subprocess.TimeoutExpired as exc:
        raise PluginError("The download took too long. Try again") from exc
    if done.returncode != 0:
        reason = done.stderr.strip().splitlines()
        raise PluginError(
            f"Could not download from {url}: "
            f"{reason[-1][:300] if reason else 'git failed'}"
        )
    return done.stdout.strip()


__all__ = [
    "CatalogEntry",
    "PluginCatalog",
    "PluginOrigin",
    "PluginStore",
    "StagedPlugin",
    "parse_source",
]
