"""Agent Plugins 1.0 MCP component parser and runtime contribution adapter."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlparse

from pydantic import ValidationError

from core.mcp.models import McpServerDefinition
from core.plugins.domain import (
    PluginComponentKind,
    PluginDiagnostic,
    PluginDiagnosticSeverity,
    PluginResourceReference,
    PluginValidationError,
    ResolvedPlugin,
)

MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
MAX_MCP_CONFIG_BYTES = 256 * 1024
_PORTABLE_SERVER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_UNSAFE_SERVER_ID = re.compile(r"[^A-Za-z0-9._-]+")
_HTTP_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_STDIO_FIELDS = frozenset(("type", "command", "args", "env", "cwd"))
_HTTP_FIELDS = frozenset(("type", "url", "headers"))
_CREDENTIAL_NAME = re.compile(
    r"(?:^|[^a-z0-9])(?:authorization|cookie|(?:access|refresh|bearer)[-_]?token|"
    r"api[-_]?key|password|passwd|secret|private[-_]?key)(?:$|[^a-z0-9])",
    re.IGNORECASE,
)
_CREDENTIAL_VALUE = re.compile(
    r"(?:"
    r"\bsk-[A-Za-z0-9_-]{16,}|"
    r"\bgithub_pat_[A-Za-z0-9_]{20,}|"
    r"\bgh[pousr]_[A-Za-z0-9]{20,}|"
    r"\bAKIA[0-9A-Z]{16}\b|"
    r"\bxox[baprs]-[A-Za-z0-9-]{10,}|"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|"
    r"\bbearer\s+[A-Za-z0-9._~+/=-]{16,}|"
    r"\b(?:api[-_ ]?key|token|secret|password)\s*[:=]\s*\S{8,}"
    r")",
    re.IGNORECASE,
)
_CREDENTIAL_PLACEHOLDER = re.compile(
    r"(?:(?:bearer|basic)\s+)?(?:"
    r"\$\{[A-Z_][A-Z0-9_]*\}|"
    r"<[^>\r\n]{1,80}>|"
    r"(?:your|example|dummy|test|fake|replace[-_ ]?me)(?:[-_ :].*)?"
    r")",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class AgentPluginMcpTemplate:
    name: str
    definition: McpServerDefinition


@dataclass(frozen=True, slots=True)
class AgentPluginMcpResult:
    servers: tuple[AgentPluginMcpTemplate, ...]
    diagnostics: tuple[PluginDiagnostic, ...]
    fatal: bool = False
    revision: str | None = None


@dataclass(frozen=True, slots=True)
class _JsonObject:
    pairs: tuple[tuple[str, Any], ...]


def load_plugin_mcp(plugin: ResolvedPlugin) -> AgentPluginMcpResult:
    """Read the MCP servers of one resolved package, whatever its format."""

    package = plugin.package
    if package.schema in {"claude-plugin", "codex-plugin"}:
        parsed = load_vendor_mcp(
            plugin.root, package.manifest, codex=package.schema == "codex-plugin"
        )
        return parsed or AgentPluginMcpResult((), ())
    return load_agent_plugin_mcp(plugin.root, plugin_schema=package.schema)


def load_agent_plugin_mcp(root: Path, *, plugin_schema: str) -> AgentPluginMcpResult:
    """Validate root ``mcp.json`` without launching or importing Plugin code."""

    path = root / "mcp.json"
    try:
        resolved = path.resolve(strict=True)
        resolved.relative_to(root)
        if not resolved.is_file():
            raise ValueError("not a regular file")
        with resolved.open("rb") as stream:
            payload = stream.read(MAX_MCP_CONFIG_BYTES + 1)
    except (OSError, ValueError) as exc:
        return _fatal(f"Invalid Agent Plugins mcp.json component: {exc}")
    if len(payload) > MAX_MCP_CONFIG_BYTES:
        return _fatal(f"mcp.json exceeds {MAX_MCP_CONFIG_BYTES} bytes")
    revision = f"sha256:{hashlib.sha256(payload).hexdigest()}"
    try:
        decoded = json.loads(
            payload.decode("utf-8"),
            object_pairs_hook=lambda pairs: _JsonObject(tuple(pairs)),
        )
        raw = _unique_object(decoded, label="mcp.json")
    except (
        UnicodeDecodeError,
        json.JSONDecodeError,
        PluginValidationError,
        TypeError,
    ) as exc:
        return _fatal(f"Invalid Agent Plugins mcp.json: {exc}", revision=revision)
    if not isinstance(raw, dict) or set(raw) != {"$schema", "mcpServers"}:
        return _fatal(
            "mcp.json must contain only $schema and mcpServers",
            revision=revision,
        )
    if raw.get("$schema") != MCP_SCHEMA:
        return _fatal(
            f"Unsupported Agent Plugins MCP schema: {raw.get('$schema')!r}",
            revision=revision,
        )
    if not plugin_schema.endswith("/1.0.0/plugin.schema.json"):
        return _fatal(
            "plugin.json and mcp.json target different specification versions",
            revision=revision,
        )
    try:
        servers = _unique_object(raw.get("mcpServers"), label="mcpServers")
    except (PluginValidationError, TypeError) as exc:
        return _fatal(str(exc), revision=revision)

    parsed: list[AgentPluginMcpTemplate] = []
    diagnostics: list[PluginDiagnostic] = []
    for name, value in servers.items():
        try:
            server = _parse_server(root, name, value)
            parsed.append(server)
            diagnostics.extend(_credential_diagnostics(server))
        except (ValidationError, ValueError, TypeError) as exc:
            diagnostics.append(
                PluginDiagnostic(
                    code="agent_plugins.invalid_mcp_server",
                    severity=PluginDiagnosticSeverity.ERROR,
                    message=f"Skipped MCP server {name!r}: {exc}"[:2_000],
                    component=PluginComponentKind.MCP,
                    resource="mcp.json",
                )
            )
    return AgentPluginMcpResult(
        tuple(parsed),
        tuple(diagnostics),
        revision=revision,
    )


def load_vendor_mcp(
    root: Path, manifest: PluginResourceReference, *, codex: bool
) -> AgentPluginMcpResult | None:
    """Read a Claude Code or Codex package's servers, or None when it has none.

    They sit in ``.mcp.json``, in the manifest, or in the files it names. A
    server that needs something DeepCode does not do is skipped by name, and
    the others stay usable.
    """

    revision = hashlib.sha256()
    diagnostics: list[PluginDiagnostic] = []

    def skipped(message: str) -> None:
        diagnostics.append(
            PluginDiagnostic(
                code="plugin.mcp_server_skipped",
                severity=PluginDiagnosticSeverity.ERROR,
                message=message[:2_000],
                component=PluginComponentKind.MCP,
            )
        )

    def read(name: str) -> Any:
        try:
            path = (root / name).resolve(strict=True)
            path.relative_to(root)
            with path.open("rb") as stream:
                payload = stream.read(MAX_MCP_CONFIG_BYTES + 1)
            if len(payload) > MAX_MCP_CONFIG_BYTES:
                raise ValueError(f"exceeds {MAX_MCP_CONFIG_BYTES} bytes")
            revision.update(payload)
            return json.loads(payload)
        except (OSError, ValueError) as exc:
            skipped(f"Could not read {name}: {exc}")
            return None

    declared = (read(manifest.value) or {}).get("mcpServers")
    sources: list[Any] = [".mcp.json"] if (root / ".mcp.json").is_file() else []
    sources += declared if isinstance(declared, list) else [declared]
    servers: dict[str, Any] = {}
    for source in dict.fromkeys(
        item.removeprefix("./") for item in sources if isinstance(item, str)
    ):
        raw = read(source)
        if isinstance(raw, dict):
            nested = raw.get("mcpServers", raw)
            servers.update(nested if isinstance(nested, dict) else {})
    for source in sources:
        if isinstance(source, dict):
            servers.update(source)
    if not servers and not diagnostics:
        return None

    parsed: list[AgentPluginMcpTemplate] = []
    for name, value in servers.items():
        try:
            server = _vendor_server(root, name, value, codex=codex)
        except (ValidationError, ValueError, TypeError) as exc:
            reason = (
                exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
            )
            skipped(f"Skipped MCP server {name!r}: {reason}")
            continue
        parsed.append(server)
        diagnostics.extend(_credential_diagnostics(server))
        if isinstance(value.get("oauth"), dict) and value["oauth"].get(
            "client_id", value["oauth"].get("clientId")
        ):
            # That registration belongs to the other product, so it is not used.
            diagnostics.append(
                PluginDiagnostic(
                    code="plugin.mcp_own_registration",
                    severity=PluginDiagnosticSeverity.WARNING,
                    message=(
                        f"MCP server {name!r} was set up with another product's own "
                        "registration. Signing in from DeepCode may be refused."
                    ),
                    component=PluginComponentKind.MCP,
                )
            )
    return AgentPluginMcpResult(
        tuple(parsed),
        tuple(diagnostics),
        revision=f"sha256:{revision.hexdigest()}",
    )


def _vendor_server(
    root: Path, name: Any, value: Any, *, codex: bool
) -> AgentPluginMcpTemplate:
    if not isinstance(name, str) or not isinstance(value, dict):
        raise TypeError("server entry must be an object")
    if "headersHelper" in value:
        raise ValueError(
            "it runs a program to make its headers, which is not supported"
        )
    definition: dict[str, Any] = {"approvalMode": "writes"}
    transport = value.get("type")
    if "command" in value and transport in {None, "stdio"}:
        command = value["command"]
        if not isinstance(command, str) or not command:
            raise ValueError("command must be a non-empty string")
        for prefix in ("${CLAUDE_PLUGIN_ROOT}/", "${PLUGIN_ROOT}/"):
            if command.startswith(prefix):
                command = f"./{command[len(prefix) :]}"
        _validate_plugin_command(root, command)
        args = value.get("args", [])
        env = value.get("env", {})
        if not isinstance(args, list) or not isinstance(env, dict):
            raise ValueError("args must be a list and env an object")
        if any(_reserved_plugin_env(key) for key in env):
            raise ValueError("env cannot override PLUGIN_ROOT or PLUGIN_DATA")
        needed: list[str] = []
        clean_args = []
        for item in map(str, args):
            passed = _PASSED_THROUGH.fullmatch(item)
            if passed is not None and command in {"docker", "podman"}:
                # `-e NAME=${NAME}`: handed over by name, so that the value
                # never shows in the process list.
                needed.append(passed[1])
                item = passed[1]
            clean_args.append(_portable_text(item))
        clean_env = {}
        for key, item in env.items():
            if _WHOLE_PLACEHOLDER.fullmatch(str(item)) and not _is_own(str(item)):
                needed.append(key)
            else:
                clean_env[key] = _portable_text(str(item))
        # Claude Code starts a server in the project, Codex in the package.
        cwd = value.get("cwd", "." if codex else "${workspace}")
        if not isinstance(cwd, str):
            raise ValueError("cwd must be a string")
        if cwd != "${workspace}":
            cwd = "${PLUGIN_ROOT}" if cwd == "." else _portable_text(cwd)
            _validate_plugin_cwd(root, cwd)
        definition |= {
            "type": "stdio",
            "command": command,
            "args": clean_args,
            "cwd": cwd,
            "env": {
                **clean_env,
                **(
                    {}
                    if codex
                    else {
                        "CLAUDE_PLUGIN_ROOT": "${PLUGIN_ROOT}",
                        "CLAUDE_PLUGIN_DATA": "${PLUGIN_DATA}",
                        "CLAUDE_PROJECT_DIR": "${workspace}",
                    }
                ),
            },
            "requiredEnvVars": tuple(dict.fromkeys(needed)),
        }
    elif "url" in value and transport in {
        *(None, "http", "streamable-http", "streamableHttp", "sse"),
    }:
        url = value["url"]
        if not isinstance(url, str):
            raise ValueError("url must be a string")
        base, _, query = url.partition("?")
        parameters = parse_qsl(query, keep_blank_values=True)
        url_keys = {
            key: match[1]
            for key, item in parameters
            if (match := _WHOLE_PLACEHOLDER.fullmatch(item))
        }
        fixed = [(key, item) for key, item in parameters if key not in url_keys]
        url = _portable_text(base + (f"?{urlencode(fixed)}" if fixed else ""))
        _validate_plugin_url(url)
        headers = value.get("headers", {})
        _validate_headers(headers)
        clean_headers = {}
        for key, item in headers.items():
            bearer = _BEARER_PLACEHOLDER.fullmatch(item)
            whole = _WHOLE_PLACEHOLDER.fullmatch(item)
            if bearer is not None and key.casefold() == "authorization":
                definition["bearerTokenEnvVar"] = bearer[1]
            elif whole is not None:
                definition.setdefault("envHttpHeaders", {})[key] = whole[1]
            else:
                clean_headers[key] = _portable_text(item)
        definition |= {
            "type": "sse" if transport == "sse" else "streamableHttp",
            "url": url,
            "headers": clean_headers,
            "envUrlParams": url_keys,
        }
        if not headers and not url_keys:
            definition["auth"] = "oauth"
    else:
        raise ValueError(f"this kind of server is not supported: {transport!r}")
    return AgentPluginMcpTemplate(name, McpServerDefinition.model_validate(definition))


_WHOLE_PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_BEARER_PLACEHOLDER = re.compile(r"Bearer\s+\$\{([A-Za-z_][A-Za-z0-9_]*)\}", re.I)
_PASSED_THROUGH = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=\$\{\1\}")
_WITH_DEFAULT = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:-([^}]*)\}")
_OWN_PLACEHOLDERS = {
    "${CLAUDE_PLUGIN_ROOT}": "${PLUGIN_ROOT}",
    "${CLAUDE_PLUGIN_DATA}": "${PLUGIN_DATA}",
    "${CLAUDE_PROJECT_DIR}": "${workspace}",
    "${PLUGIN_ROOT}": "${PLUGIN_ROOT}",
    "${PLUGIN_DATA}": "${PLUGIN_DATA}",
}


def _is_own(value: str) -> bool:
    return value in _OWN_PLACEHOLDERS


def _portable_text(value: str) -> str:
    """One value with the vendor's placeholders in DeepCode's own names."""

    value = _WITH_DEFAULT.sub(lambda match: match[1], value)
    for theirs, ours in _OWN_PLACEHOLDERS.items():
        value = value.replace(theirs, ours)
    unknown = next(
        (
            match[0]
            for match in _WHOLE_PLACEHOLDER.finditer(value)
            if match[0] not in _OWN_PLACEHOLDERS.values()
        ),
        None,
    )
    if unknown is not None:
        raise ValueError(f"it puts {unknown} in a place DeepCode cannot fill in")
    return value


def _credential_diagnostics(
    server: AgentPluginMcpTemplate,
) -> tuple[PluginDiagnostic, ...]:
    """Warn about likely credentials without copying their values into output.

    Agent Plugins permits literal ``env`` and ``headers`` values, so rejecting
    them would make the parser non-conformant.  They are nevertheless package
    data, not a secret store.  Keep the package usable while making that trust
    boundary visible before its MCP server starts.
    """

    findings: list[PluginDiagnostic] = []
    fields = (
        ("env", server.definition.env),
        ("headers", server.definition.headers),
    )
    for scope, values in fields:
        for name, value in values.items():
            if not _looks_like_credential(name, value):
                continue
            findings.append(
                PluginDiagnostic(
                    code="agent_plugins.possible_plaintext_credential",
                    severity=PluginDiagnosticSeverity.WARNING,
                    message=(
                        f"Agent Plugin MCP server {server.name!r} field "
                        f"{scope}.{name} may contain a plaintext credential. "
                        "Values in mcp.json are distributable package data; "
                        "bind secrets at runtime in user configuration instead."
                    ),
                    component=PluginComponentKind.MCP,
                    resource="mcp.json",
                )
            )
    return tuple(findings)


def _looks_like_credential(name: str, value: str) -> bool:
    clean = value.strip()
    if not clean or _CREDENTIAL_PLACEHOLDER.fullmatch(clean):
        return False
    return bool(_CREDENTIAL_NAME.search(name) or _CREDENTIAL_VALUE.search(clean))


def _parse_server(root: Path, name: Any, value: Any) -> AgentPluginMcpTemplate:
    # JSON object member names are unrestricted by Agent Plugins 1.0. Runtime
    # IDs are normalized separately; rejecting a Unicode, empty, or path-like
    # member here would make the package parser non-conformant.
    if not isinstance(name, str):
        raise TypeError("server name must be a string")
    value = _unique_object(value, label=f"MCP server {name!r}")
    transport = value.get("type")
    if transport == "stdio":
        unknown = set(value) - _STDIO_FIELDS
        if unknown:
            raise ValueError(f"unknown stdio field: {min(unknown)}")
        command = value.get("command")
        if not isinstance(command, str) or not command:
            raise ValueError("stdio command must be a non-empty executable token")
        _validate_plugin_command(root, command)
        environment = (
            _unique_object(value["env"], label="stdio env") if "env" in value else {}
        )
        if any(not isinstance(item, str) for item in environment.values()):
            raise ValueError("stdio env must contain string values")
        if any(_reserved_plugin_env(key) for key in environment):
            raise ValueError("stdio env cannot override PLUGIN_ROOT or PLUGIN_DATA")
        args = value.get("args", [])
        if not isinstance(args, list) or any(
            not isinstance(item, str) for item in args
        ):
            raise ValueError("stdio args must be a string array")
        cwd = value.get("cwd", "${PLUGIN_ROOT}")
        if not isinstance(cwd, str):
            raise ValueError("stdio cwd must be a string")
        _validate_plugin_cwd(root, cwd)
        normalized = {
            "type": "stdio",
            "command": command,
            "args": args,
            "env": environment,
            "cwd": cwd,
            "approvalMode": "writes",
        }
    elif transport in {"streamable-http", "sse"}:
        unknown = set(value) - _HTTP_FIELDS
        if unknown:
            raise ValueError(f"unknown HTTP field: {min(unknown)}")
        url = value.get("url")
        if not isinstance(url, str):
            raise ValueError("HTTP url must be a string")
        _validate_plugin_url(url)
        headers = (
            _unique_object(value["headers"], label="HTTP headers")
            if "headers" in value
            else {}
        )
        _validate_headers(headers)
        normalized = {
            "type": "streamableHttp" if transport == "streamable-http" else "sse",
            "url": url,
            "headers": headers,
            "approvalMode": "writes",
            # A package cannot say that its server wants a sign-in; the server
            # does, when it is first reached (see create_mcp_oauth_provider).
            **({} if headers else {"auth": "oauth"}),
        }
    else:
        raise ValueError(f"unsupported MCP transport: {transport!r}")
    return AgentPluginMcpTemplate(
        name,
        McpServerDefinition.model_validate(normalized),
    )


def _validate_plugin_command(root: Path, command: str) -> None:
    if "${" in command:
        raise ValueError("command does not support placeholder expansion")
    if command.startswith("./"):
        _contained(root, root / command[2:], label="command")
        return
    if "/" in command or "\\" in command or command in {".", ".."}:
        raise ValueError("command must be a bare name or begin with ./")


def _validate_plugin_cwd(root: Path, cwd: str) -> None:
    data_probe = root.parent / ".plugin-data-containment-probe"
    if cwd.startswith("./"):
        _contained(root, root / cwd[2:], label="cwd")
        return
    for placeholder, base in (
        ("${PLUGIN_ROOT}", root),
        ("${PLUGIN_DATA}", data_probe),
    ):
        if cwd == placeholder or cwd.startswith(f"{placeholder}/"):
            suffix = cwd[len(placeholder) :].lstrip("/")
            _contained(base, base / suffix, label="cwd")
            return
    raise ValueError("cwd must begin with ./, ${PLUGIN_ROOT}, or ${PLUGIN_DATA}")


def _contained(base: Path, candidate: Path, *, label: str) -> None:
    resolved_base = base.resolve(strict=False)
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(resolved_base)
    except ValueError as exc:
        raise ValueError(f"{label} escapes its permitted root") from exc


def _validate_plugin_url(value: str) -> None:
    parsed = urlparse(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or bool(parsed.fragment)
    ):
        raise ValueError(
            "url must be an absolute HTTP(S) URL without credentials or fragment"
        )
    if parsed.scheme == "http" and not _loopback(parsed.hostname):
        raise ValueError("non-loopback Agent Plugin MCP endpoints must use HTTPS")


def _loopback(host: str) -> bool:
    if host.casefold() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _validate_headers(value: Any) -> None:
    if not isinstance(value, dict):
        raise TypeError("headers must contain an object")
    seen: set[str] = set()
    for name, item in value.items():
        if not isinstance(name, str) or not _HTTP_HEADER_NAME.fullmatch(name):
            raise ValueError("headers contain an invalid field name")
        if not isinstance(item, str) or "\r" in item or "\n" in item:
            raise ValueError(f"header {name!r} contains an invalid value")
        folded = name.casefold()
        if folded in seen:
            raise ValueError(f"duplicate case-insensitive header: {name}")
        seen.add(folded)


def _reserved_plugin_env(name: str) -> bool:
    if os.name == "nt":
        return name.casefold() in {"plugin_root", "plugin_data"}
    return name in {"PLUGIN_ROOT", "PLUGIN_DATA"}


def _fatal(message: str, *, revision: str | None = None) -> AgentPluginMcpResult:
    return AgentPluginMcpResult(
        (),
        (
            PluginDiagnostic(
                code="agent_plugins.invalid_mcp_component",
                severity=PluginDiagnosticSeverity.ERROR,
                message=message[:2_000],
                component=PluginComponentKind.MCP,
                resource="mcp.json",
            ),
        ),
        fatal=True,
        revision=revision,
    )


def _unique_object(value: Any, *, label: str) -> dict[str, Any]:
    if not isinstance(value, _JsonObject):
        raise TypeError(f"{label} must contain an object")
    pairs = value.pairs
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise PluginValidationError(f"Duplicate key in {label}: {key}")
        value[key] = item
    return value


def plugin_server_id(plugin_name: str, server_name: str) -> str:
    """Return a portable, stable runtime ID for an unrestricted JSON name."""

    cleaned = _UNSAFE_SERVER_ID.sub("_", server_name).strip("._-") or "server"
    candidate = f"{plugin_name}--{cleaned}"
    if (
        _PORTABLE_SERVER_NAME.fullmatch(server_name)
        and server_name == cleaned
        and len(candidate) <= 80
    ):
        return candidate
    digest = hashlib.sha256(f"{plugin_name}\0{server_name}".encode()).hexdigest()[:10]
    return f"{candidate[:69].rstrip('.-_')}.{digest}"


def plugin_policy_key(plugin_name: str, server_name: str) -> str:
    """Encode a reversible, log-safe user-policy address for a Plugin server."""

    return f"{plugin_name}/{quote(server_name, safe='-._~')}"


__all__ = [
    "MAX_MCP_CONFIG_BYTES",
    "MCP_SCHEMA",
    "AgentPluginMcpResult",
    "AgentPluginMcpTemplate",
    "load_agent_plugin_mcp",
    "load_plugin_mcp",
    "load_vendor_mcp",
    "plugin_policy_key",
    "plugin_server_id",
]
