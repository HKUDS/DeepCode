"""Filesystem Skill Provider for one resolved Agent Plugin installation."""

from __future__ import annotations

import hashlib
import itertools
import re
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

from core.plugins.domain import (
    PluginComponentKind,
    PluginComponentStatus,
    ResolvedPlugin,
)
from core.plugins.formats import VENDOR_MANIFESTS
from core.skills.catalog import (
    _FRONTMATTER_RE,
    MAX_CATALOG_ENTRIES,
    MAX_DESCRIPTION_CHARS,
    MAX_SKILL_BYTES,
    SKILL_FILENAME,
    SkillCatalog,
    SkillValidationProfile,
    read_skill_candidate,
)
from core.skills.metadata import OPENAI_METADATA_PATH, PlainLoader
from core.skills.models import (
    SKILL_MAIN_RESOURCE,
    SkillAuthority,
    SkillKey,
    SkillMetadata,
    SkillOrigin,
    SkillOriginKind,
    SkillPackageId,
    SkillProviderKind,
    SkillRecord,
    SkillReference,
    SkillResolutionError,
    SkillResourceId,
    SkillScope,
    SkillSourceRoot,
    SkillStatus,
    SkillValidationError,
)
from core.skills.provider import (
    SkillListQuery,
    SkillReadRequest,
    SkillReadResult,
    SkillSearchMatch,
    SkillSearchRequest,
    SkillSearchResult,
)
from core.skills.resources import read_local_resource, search_local_resources


_COMMAND_NOTE = (
    "(A command of a plugin made for another coding agent: where it names a tool "
    "you do not have, use your own. Nothing in it has run. Where it writes "
    "!`command` or a ```! block, run that command yourself if you need its "
    "output; @path names a file to read. These instructions last for this Turn: "
    "ask the user with request_user_input, if you have it, rather than end the "
    "Turn with a question.)\n\n"
)


class PluginSkillProvider:
    """Expose the Skills of one plugin package, and its commands as Skills."""

    def __init__(
        self,
        plugin: ResolvedPlugin,
        *,
        installation_id: str,
        workspace: Path,
    ) -> None:
        self.plugin = plugin
        self.installation_id = installation_id
        self.workspace = workspace.resolve(strict=True)
        self.authority = SkillAuthority(SkillProviderKind.CUSTOM, installation_id)
        self._vendor = plugin.package.schema in VENDOR_MANIFESTS
        self._lock = threading.RLock()
        self._signature: tuple[Any, ...] | None = None
        self._catalog: SkillCatalog | None = None

    def list(self, query: SkillListQuery) -> SkillCatalog:
        signature = self._filesystem_signature()
        with self._lock:
            if (
                not query.force
                and self._catalog is not None
                and signature == self._signature
            ):
                return self._catalog
            catalog = self._discover()
            self._signature = signature
            self._catalog = catalog
            return catalog

    def read(self, request: SkillReadRequest) -> SkillReadResult:
        self._validate_authority(request.authority)
        record = self.list(SkillListQuery()).get_package(
            request.authority,
            request.package,
        )
        if record is None:
            raise SkillResolutionError(
                f"Plugin Skill not found: {request.package.value}"
            )
        contents, resource_revision = read_local_resource(
            record,
            request.resource,
            workspace=self.workspace,
            trust_boundary=self.plugin.root,
        )
        package_revision = record.revision
        if request.resource == record.main_resource:
            loaded = self._read_package(
                record.key.skill_file
                if record.argument_names is not None
                else Path(record.directory),
                request.package,
                self._command_files(),
            )
            if loaded.status is SkillStatus.INVALID:
                raise SkillResolutionError(
                    loaded.error or "Plugin Skill became invalid during read"
                )
            if loaded.id != record.id:
                raise SkillResolutionError("Plugin Skill identity changed during read")
            contents = loaded.require_instructions()
            if self._vendor:
                # Written for a product that fills these in before the model
                # reads the Skill; left alone they name no file.
                for name, path in (
                    ("${CLAUDE_PLUGIN_ROOT}", self.plugin.root),
                    ("${CLAUDE_SKILL_DIR}", record.directory),
                ):
                    contents = contents.replace(name, str(path))
            package_revision = loaded.revision
        return SkillReadResult(
            reference=request.reference,
            contents=contents,
            package_revision=package_revision,
            resource_revision=resource_revision,
        )

    def search(self, request: SkillSearchRequest) -> SkillSearchResult:
        self._validate_authority(request.authority)
        query = request.query.strip().casefold()
        if not query:
            return SkillSearchResult()
        catalog = self.list(SkillListQuery())
        if request.package is not None:
            record = catalog.get_package(request.authority, request.package)
            if record is None:
                raise SkillResolutionError(
                    f"Plugin Skill not found: {request.package.value}"
                )
            return SkillSearchResult(
                matches=search_local_resources(
                    record,
                    request.query,
                    workspace=self.workspace,
                    trust_boundary=self.plugin.root,
                    limit=request.limit,
                )
            )

        matches: list[SkillSearchMatch] = []
        for record in catalog.records:
            interface = record.metadata.interface
            searchable = "\n".join(
                value
                for value in (
                    record.name,
                    record.description,
                    interface.display_name,
                    interface.short_description,
                    self.plugin.name,
                )
                if value
            ).casefold()
            if query in searchable:
                matches.append(
                    SkillSearchMatch(
                        reference=record.provider_reference,
                        title=record.name,
                        snippet=record.description,
                    )
                )
                if len(matches) >= request.limit:
                    break
        return SkillSearchResult(matches=tuple(matches))

    def invalidate(self) -> None:
        with self._lock:
            self._signature = None

    def skill_change_token(self) -> object:
        return self._filesystem_signature()

    def _discover(self) -> SkillCatalog:
        records: list[SkillRecord] = []
        warnings: list[str] = []
        commands = self._command_files()
        for source in (*self._skill_directories(), *commands):
            if len(records) >= MAX_CATALOG_ENTRIES:
                warnings.append(
                    f"Plugin {self.plugin.name} Skill catalog is limited to "
                    f"{MAX_CATALOG_ENTRIES} entries"
                )
                break
            package = SkillPackageId(source.relative_to(self.plugin.root).as_posix())
            record = self._read_package(source, package, commands)
            if record.status is SkillStatus.INVALID:
                warnings.append(
                    f"Plugin {self.plugin.name} skipped invalid Skill "
                    f"{source.name!r}: {record.error or 'validation failed'}"
                )
                continue
            records.append(
                replace(record, status=SkillStatus.ACTIVE).without_instructions()
            )
        return SkillCatalog(tuple(records), warnings=tuple(warnings))

    def _skill_directories(self) -> tuple[Path, ...]:
        component = self.plugin.package.component(PluginComponentKind.SKILLS)
        if component is None or component.status is not PluginComponentStatus.READY:
            return ()
        candidates: list[Path] = []
        for root in self._skill_roots():
            if component.folders and (root / SKILL_FILENAME).is_file():
                candidates.append(root)
                continue
            try:
                candidates += sorted(
                    root.iterdir(), key=lambda item: item.name.casefold()
                )
            except OSError:
                continue
        directories: list[Path] = []
        for child in dict.fromkeys(candidates):
            try:
                if not child.is_dir():
                    continue
                skill_file = (child / SKILL_FILENAME).resolve(strict=True)
                skill_file.relative_to(self.plugin.root)
                if skill_file.is_file():
                    directories.append(child)
            except (OSError, ValueError):
                continue
        return tuple(directories)

    def _skill_roots(self) -> tuple[Path, ...]:
        component = self.plugin.package.component(PluginComponentKind.SKILLS)
        if component is None:
            return ()
        folders = component.folders or (
            (component.resource.value,) if component.resource is not None else ()
        )
        return tuple(self.plugin.root / folder for folder in folders)

    def _read_candidate(self, directory: Path) -> SkillRecord:
        return read_skill_candidate(
            root=directory.parent,
            directory=directory,
            scope=SkillScope.USER,
            source_root=SkillSourceRoot.AGENTS,
            trust_boundary=self.plugin.root,
            writable=False,
            validation_profile=(
                SkillValidationProfile.DEEPCODE_COMPAT
                if self._vendor
                else SkillValidationProfile.AGENT_SKILLS_V1
            ),
        )

    def _command_files(self) -> dict[Path, str]:
        """Each command of the package, with the name that starts it."""

        component = self.plugin.package.component(PluginComponentKind.COMMANDS)
        if component is None or component.status is not PluginComponentStatus.READY:
            return {}
        files: dict[Path, str] = {}
        for place in component.folders:
            path = (self.plugin.root / place).resolve(strict=False)
            folder = path.parent if path.is_file() else path
            found = (file for file in path.rglob("*.md") if file.is_file())
            # One more than can be listed, so that the list says it is cut short.
            first = itertools.islice(found, MAX_CATALOG_ENTRIES + 1)
            for file in [path] if path.is_file() else sorted(first):
                try:
                    file.resolve(strict=True).relative_to(self.plugin.root)
                    place_in_plugin = file.relative_to(self.plugin.root)
                except (OSError, ValueError):
                    continue  # It leads out of the plugin.
                if not str(place_in_plugin).isprintable():
                    continue
                parts = file.relative_to(folder).with_suffix("").parts
                # A space would end the name where the user types it.
                name = re.sub(r"\s+", "-", ":".join((self.plugin.name, *parts)))
                files.setdefault(file, name)
        return files

    def _read_command(self, file: Path, name: str) -> SkillRecord:
        key = SkillKey(
            scope=SkillScope.USER,
            source_root=SkillSourceRoot.AGENTS,
            skill_file=file,
            relative_path=file.relative_to(self.plugin.root).as_posix(),
        )
        record = SkillRecord(
            key=key,
            name=name,
            description="",
            # It names what runs without asking in Claude Code. Here every tool
            # stays as it is for the Turn, neither allowed nor taken away.
            allowed_tools=(),
            revision="sha256:unavailable",
            status=SkillStatus.INVALID,
            byte_size=0,
            argument_names=(),
        )
        try:
            with file.open("rb") as stream:
                payload = stream.read(MAX_SKILL_BYTES + 1)
            if len(payload) > MAX_SKILL_BYTES:
                raise SkillValidationError(f"exceeds {MAX_SKILL_BYTES} bytes")
            front, body = _front_matter(payload.decode("utf-8-sig"))
            if not body:
                return replace(record, error=f"{file}: the command is empty")
            names = front.get("arguments")
            names = names.split() if isinstance(names, str) else names
            hint = front.get("argument-hint")
            if isinstance(hint, list):  # `[name]` is a list to YAML.
                hint = f"[{', '.join(map(str, hint))}]"
            about = str(front.get("description") or body.splitlines()[0].lstrip("# "))
            return replace(
                record,
                description=(f"{hint} · {about}" if hint else about).strip()[
                    :MAX_DESCRIPTION_CHARS
                ],
                revision=f"sha256:{hashlib.sha256(payload).hexdigest()}",
                status=SkillStatus.ACTIVE,
                byte_size=len(payload),
                # Only the user starts one.
                metadata=SkillMetadata(allow_implicit_invocation=False),
                argument_names=tuple(
                    map(str, names if isinstance(names, list) else ())
                ),
                instructions=_COMMAND_NOTE + body,
            )
        except Exception as exc:  # a YAML tag such as !!int raises almost anything
            return replace(record, error=f"{file}: {exc}"[:2_000])

    def _read_package(
        self, source: Path, package: SkillPackageId, commands: dict[Path, str]
    ) -> SkillRecord:
        command = source in commands
        record = (
            self._read_command(source, commands[source])
            if command
            else self._read_candidate(source)
        )
        return replace(
            record,
            reference=SkillReference(
                authority=self.authority,
                package=package,
                resource=(
                    SkillResourceId(source.name) if command else SKILL_MAIN_RESOURCE
                ),
            ),
            origin=SkillOrigin(
                kind=SkillOriginKind.PROVIDER,
                label=self.plugin.name,
                location=f"plugin/{self.installation_id}/{package.value}",
            ),
        )

    def _validate_authority(self, authority: SkillAuthority) -> None:
        if authority != self.authority:
            raise SkillResolutionError(
                f"Plugin {self.plugin.name} does not own authority "
                f"{authority.kind.value}:{authority.provider_id}"
            )

    def _filesystem_signature(self) -> tuple[Any, ...]:
        values: list[Any] = [self.plugin.package.manifest_revision]
        values.extend(_stat_signature(root) for root in self._skill_roots())
        values.extend(map(_stat_signature, self._command_files()))
        for directory in self._skill_directories()[:MAX_CATALOG_ENTRIES]:
            values.append(_stat_signature(directory / SKILL_FILENAME))
            values.append(_stat_signature(directory / OPENAI_METADATA_PATH))
        return tuple(values)


def _front_matter(text: str) -> tuple[dict[str, Any], str]:
    match = _FRONTMATTER_RE.match(text)
    if match is None:
        return {}, text.strip()
    try:
        front = yaml.load(match.group(1), Loader=PlainLoader)
    except yaml.YAMLError:
        # `argument-hint: [a] [b]` is common, and is not YAML.
        front = dict(re.findall(r"^([\w-]+):[ \t]*(.+?)\r?$", match.group(1), re.M))
    return front if isinstance(front, dict) else {}, text[match.end() :].strip()


def _stat_signature(path: Path) -> tuple[str, int | None, int | None]:
    try:
        stat = path.stat()
        return (str(path), stat.st_mtime_ns, stat.st_size)
    except OSError:
        return (str(path), None, None)


__all__ = ["PluginSkillProvider"]
