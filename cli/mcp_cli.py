"""Manage generic MCP clients or expose DeepCode itself over MCP stdio."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from core.application.application import DeepCodeApplication
from core.application.errors import ApplicationError
from core.application.views import (
    mcp_inventory_view,
    mcp_oauth_flow_view,
    mcp_preset_inventory_view,
    mcp_probe_all_view,
    mcp_probe_view,
)
from core.domain.project import TrustState
from core.mcp.probe import McpProbeResult
from core.mcp.tool_baseline import (
    describe_change,
    one_line,
    shell_word,
    visible_text,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deepcode mcp",
        description="Configure MCP clients. Use 'serve' to expose DeepCode over stdio.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Expose DeepCode as an MCP stdio server.")
    serve.add_argument("server_args", nargs=argparse.REMAINDER)

    listing = commands.add_parser("list", help="List effective MCP client servers.")
    _workspace_arguments(listing, allow_trust=False)
    listing.add_argument("--json", action="store_true")

    presets = commands.add_parser("presets", help="List bundled MCP templates.")
    _workspace_arguments(presets, allow_trust=False)
    presets.add_argument("--json", action="store_true")

    probe = commands.add_parser("test", help="Perform a real MCP handshake.")
    probe.add_argument("name", nargs="?")
    _workspace_arguments(probe, allow_trust=False)
    probe.add_argument(
        "--all",
        action="store_true",
        help="Test every enabled MCP server instead of one named server.",
    )
    probe.add_argument("--json", action="store_true")

    review = commands.add_parser(
        "review",
        help="Show what a server says differently from when it was first "
        "connected or last reviewed.",
    )
    review.add_argument("name")
    review.add_argument(
        "--accept",
        metavar="TOKEN",
        help="Accept the changes a review printed; TOKEN is on its last line.",
    )
    _workspace_arguments(review, allow_trust=False)
    review.add_argument("--json", action="store_true")

    login = commands.add_parser("login", help="Authorize an OAuth MCP server.")
    login.add_argument("name")
    login.add_argument("--no-open", action="store_true")
    _workspace_arguments(login, allow_trust=False)
    login.add_argument("--json", action="store_true")

    logout = commands.add_parser("logout", help="Remove MCP OAuth credentials.")
    logout.add_argument("name")
    _workspace_arguments(logout, allow_trust=False)
    logout.add_argument("--json", action="store_true")

    for action in ("enable", "disable"):
        toggle = commands.add_parser(
            action,
            help=f"{action.title()} one configured MCP server.",
        )
        toggle.add_argument("name")
        _workspace_arguments(toggle, allow_trust=False)
        toggle.add_argument("--json", action="store_true")

    add = commands.add_parser(
        "add",
        help="Add a bundled preset, or add/replace a custom MCP server.",
    )
    add.add_argument("name")
    endpoint = add.add_mutually_exclusive_group()
    endpoint.add_argument("--url", help="Streamable HTTP endpoint.")
    endpoint.add_argument(
        "--command",
        dest="stdio_command",
        nargs=argparse.REMAINDER,
        help="stdio command followed by its arguments; keep this option last.",
    )
    add.add_argument(
        "--transport",
        choices=("streamableHttp", "sse"),
        default="streamableHttp",
        help="Transport used with --url.",
    )
    add.add_argument("--oauth", action="store_true")
    add.add_argument(
        "--enable",
        action="store_true",
        help="Enable immediately; new servers are disabled by default.",
    )
    add.add_argument("--scope", choices=("user", "project"), default="user")
    _workspace_arguments(add, allow_trust=True)
    add.add_argument("--cwd")
    add.add_argument("--env", action="append", default=[], metavar="NAME=VALUE")
    add.add_argument("--env-var", action="append", default=[])
    add.add_argument("--required-env-var", action="append", default=[])
    add.add_argument(
        "--header-env",
        action="append",
        default=[],
        metavar="HEADER=ENV",
    )
    add.add_argument(
        "--url-param-env",
        action="append",
        default=[],
        metavar="PARAM=ENV",
    )
    add.add_argument(
        "--credential-env",
        action="append",
        default=[],
        metavar="NAME=CONNECTION",
        help="Map a child environment variable to a stored provider credential.",
    )
    add.add_argument("--enabled-tool", action="append", default=None)
    add.add_argument("--disabled-tool", action="append", default=[])
    add.add_argument("--startup-timeout", type=float, default=10.0)
    add.add_argument("--tool-timeout", type=float, default=60.0)
    add.add_argument(
        "--approval",
        choices=("auto", "prompt", "writes", "approve"),
        default="auto",
    )
    add.add_argument("--required", action="store_true")
    add.add_argument("--json", action="store_true")

    remove = commands.add_parser("remove", help="Remove one MCP client server.")
    remove.add_argument("name")
    remove.add_argument("--scope", choices=("user", "project"), default="user")
    _workspace_arguments(remove, allow_trust=True)
    remove.add_argument("--json", action="store_true")
    return parser


def _workspace_arguments(parser: argparse.ArgumentParser, *, allow_trust: bool) -> None:
    parser.add_argument("--workspace", help="Project whose MCP layer is inspected.")
    if allow_trust:
        parser.add_argument(
            "--trust",
            action="store_true",
            help="Persist trust before mutating project-scoped configuration.",
        )


def run(argv: list[str] | None = None) -> int:
    values = list(argv or [])
    if not values:
        from cli.mcp_server import main as serve

        return int(serve([]) or 0)
    args = _parser().parse_args(values)
    if args.command == "serve":
        from cli.mcp_server import main as serve

        return int(serve(args.server_args) or 0)

    try:
        application = DeepCodeApplication.open(
            host_surface="mcp-cli",
            run_automation_scheduler=False,
        )
    except ApplicationError as exc:
        print(f"error: {exc.user_message}", file=sys.stderr)
        return 2
    try:
        exit_code = 0
        project_id = _project_id(
            application,
            getattr(args, "workspace", None),
            trust=bool(getattr(args, "trust", False)),
        )
        if args.command == "list":
            inventory = application.mcp.list(project_id)
            result = mcp_inventory_view(inventory)
        elif args.command == "presets":
            result = mcp_preset_inventory_view(application.mcp.list_presets(project_id))
        elif args.command in {"enable", "disable"}:
            result = mcp_inventory_view(
                application.mcp.set_enabled(
                    args.name,
                    enabled=args.command == "enable",
                    project_id=project_id,
                )
            )
        elif args.command == "review":
            result = _review(application, args.name, project_id, accept=args.accept)
            exit_code = 1 if result["accepted"] is False else 0
        elif args.command == "test":
            if args.all == bool(args.name):
                raise ValueError("pass exactly one of a server name or --all")
            if args.all:
                result = mcp_probe_all_view(_probe_enabled(application, project_id))
            else:
                result = mcp_probe_view(
                    application.mcp.probe(args.name, project_id=project_id)
                )
            exit_code = 0 if result["ok"] else 1
        elif args.command == "login":
            flow = application.mcp.oauth_start(
                args.name,
                project_id=project_id,
                open_browser=not args.no_open,
            )
            if not args.json and flow.authorization_url:
                print(
                    f"Open this URL to authorize {flow.name}:\n{flow.authorization_url}"
                )
                print("Waiting for authorization...")
            flow = application.mcp.oauth_wait(flow.flow_id)
            result = mcp_oauth_flow_view(flow)
            exit_code = 0 if result["status"] == "authenticated" else 1
        elif args.command == "logout":
            result = {
                "removed": application.mcp.oauth_logout(
                    args.name,
                    project_id=project_id,
                )
            }
        elif args.command == "add":
            if args.url is None and args.stdio_command is None:
                if args.scope != "user":
                    raise ValueError("bundled presets can only be added at user scope")
                result = mcp_inventory_view(
                    application.mcp.add_preset(
                        args.name,
                        project_id=project_id,
                        enabled=args.enable,
                    )
                )
            elif args.scope == "project" and project_id is None:
                raise ValueError("--workspace is required for project scope")
            else:
                result = mcp_inventory_view(
                    application.mcp.upsert(
                        name=args.name,
                        scope=args.scope,
                        project_id=project_id,
                        patch=_server_patch(args),
                    )
                )
        else:
            if args.scope == "project" and project_id is None:
                raise ValueError("--workspace is required for project scope")
            result = mcp_inventory_view(
                application.mcp.remove(
                    name=args.name,
                    scope=args.scope,
                    project_id=project_id,
                )
            )
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "presets":
            _print_presets(result)
        elif args.command == "review":
            _print_review(result, _workspace_option(args))
        elif args.command == "test":
            _print_probe_all(result) if args.all else _print_probe(result)
        elif args.command == "login":
            _print_oauth(result)
        elif args.command == "logout":
            print(
                "OAuth credentials removed."
                if result["removed"]
                else "No OAuth credentials were stored."
            )
        else:
            _print_inventory(result, _workspace_option(args))
        return exit_code
    except (ApplicationError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr, flush=True)
        return 130
    finally:
        application.close()


def _workspace_option(args: argparse.Namespace) -> str:
    """The ``--workspace`` to repeat in a suggested command, if one was given."""
    workspace = getattr(args, "workspace", None)
    return f" --workspace {shell_word(str(workspace))}" if workspace else ""


def _project_id(
    application: DeepCodeApplication,
    workspace: str | None,
    *,
    trust: bool,
) -> str | None:
    if workspace is None:
        return None
    project = application.projects.add(
        str(Path(workspace).expanduser().resolve(strict=True))
    )
    if trust and project.trust_state is not TrustState.TRUSTED:
        project = application.projects.update(
            project.id, trust_state=TrustState.TRUSTED
        )
    return project.id


def _server_patch(args: argparse.Namespace) -> dict[str, Any]:
    environment = _pairs(args.env, option="--env")
    credentials = {
        name: {"credentialRef": f"provider:{connection}"}
        for name, connection in _pairs(
            args.credential_env,
            option="--credential-env",
        ).items()
    }
    common: dict[str, Any] = {
        "enabled": args.enable,
        "required": args.required,
        "startupTimeoutSeconds": args.startup_timeout,
        "toolTimeoutSeconds": args.tool_timeout,
        "approvalMode": args.approval,
        "disabledTools": args.disabled_tool,
    }
    if args.enabled_tool is not None:
        common["enabledTools"] = args.enabled_tool
    if args.url:
        return {
            "type": args.transport,
            "url": args.url,
            **({"auth": "oauth"} if args.oauth else {}),
            "envHttpHeaders": _pairs(args.header_env, option="--header-env"),
            "envUrlParams": _pairs(args.url_param_env, option="--url-param-env"),
            **common,
        }
    command = list(args.stdio_command or [])
    if command and command[0] == "--":
        command.pop(0)
    if not command:
        raise ValueError("--command requires an executable")
    return {
        "type": "stdio",
        "command": command[0],
        "args": command[1:],
        "cwd": args.cwd,
        "env": environment,
        "envVars": args.env_var,
        "requiredEnvVars": args.required_env_var,
        "credentialEnv": credentials,
        **common,
    }


def _pairs(values: list[str], *, option: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise ValueError(f"{option} expects NAME=VALUE")
        name, item = value.split("=", 1)
        if not name.strip() or not item:
            raise ValueError(f"{option} expects non-empty NAME=VALUE")
        result[name.strip()] = item
    return result


#: Operator-facing labels for the CONCERNS column, in the order they are emitted.
_MCP_CONCERN_LABELS = {
    "off": "disabled",
    "env": "missing-env",
    "cred": "sends-credential",
    "pin": "unpinned-package",
    "changed": "tools-changed",
}

#: Launchers whose argument names a registry package resolved at start time.
_UNPINNED_LAUNCHERS = frozenset({"npx", "uvx"})

#: Windows filename suffixes ``npx``/``uvx`` may be invoked with.
_LAUNCHER_SUFFIXES = (".cmd", ".exe", ".bat", ".ps1")

#: Options whose own value names the package, per launcher.
_PACKAGE_OPTIONS = {
    "npx": ("--package", "-p"),
    "uvx": ("--from",),
}

#: Options that take a value which is not the package, per launcher; the
#: next bare token is consumed as that value and never scanned as a package.
_VALUE_OPTIONS = {
    "npx": frozenset({"--cache", "--registry", "--call", "-c"}),
    "uvx": frozenset({"--python", "-p", "--with", "--index-url"}),
}

#: npm reads a partial version (``pkg@1``, ``pkg@1.x``) as a range, so only
#: a full ``x.y.z`` with an optional pre-release suffix pins it down.
_NPM_EXACT_VERSION = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?")


def _names_local_path(arg: str) -> bool:
    """Whether a launcher argument is a filesystem path, not a package."""
    return arg.startswith((".", "/", "\\")) or (
        len(arg) >= 2 and arg[1] == ":" and arg[0].isalpha()
    )


def _launcher_package_spec(args: list[str], launcher: str) -> str | None:
    """First registry-package token on a launcher command line, if any.

    The package may arrive as a positional argument or through the
    launcher's own option (``--package``/``-p`` for ``npx``, ``--from``
    for ``uvx``); the option's value decides, inline ``--from=x`` alike.
    Any other option that takes a value (``--cache``, ``--with``,
    ``--python``) consumes its value without scanning it, so a value can
    never be mistaken for the package (``uvx --with httpx pkg`` scans
    ``pkg``, not ``httpx``), while a valueless flag (``-y``) consumes
    nothing. URL tokens are skipped, and a path-like token
    (``./server.js``, ``/opt/x.js``, ``C:\\x.js``) names a local file
    rather than a package, so there is no version to pin and the scan
    stops. A package option whose value is such a path (``uvx --from .
    my-mcp``, ``npx -p ./local cmd``) likewise names no registry package.
    Only the first package token decides: later positional arguments are
    the server's own operands (``npx -y pkg /data``).
    """
    package_options = _PACKAGE_OPTIONS.get(launcher, ())
    value_options = _VALUE_OPTIONS.get(launcher, frozenset())
    expect: str | None = None  # next token is a package value or a skipped value
    for arg in args:
        if expect is not None:
            if expect == "package":
                return None if _names_local_path(arg) else arg
            expect = None
            continue
        if arg.startswith("-"):
            name, eq, inline = arg.partition("=")
            if name in package_options:
                if eq:
                    return None if _names_local_path(inline) else inline
                expect = "package"
            elif name in value_options and not eq:
                expect = "skip"
            continue
        if "://" in arg:
            continue
        if _names_local_path(arg):
            return None
        return arg
    return None


def _package_spec_is_unpinned(spec: str, launcher: str) -> bool:
    """Whether a package spec floats: no version, or not one exact release.

    ``pkg`` and ``pkg@latest`` (or ``pkg@next``) resolve to whatever the
    registry serves now, so the effective code was never chosen; ``pkg@1.2.3``
    and pip's ``pkg==1.2.3`` name exact releases (an optional leading ``v``
    is accepted). npm reads a partial version as a range (``pkg@1`` means
    every ``1.x``), so ``npx`` counts only a full ``x.y.z`` -- optionally
    with a pre-release suffix such as ``-beta.1`` -- as pinned; uvx's
    ``==`` matches exactly at any precision, so a leading digit still
    counts there. A leading ``@scope/`` belongs to the name, so the ``@``
    delimiter is only searched past position 0.
    """
    double_equals = spec.find("==")
    if double_equals >= 0:
        version = spec[double_equals + 2 :]
    else:
        at = spec.find("@", 1) if spec.startswith("@") else spec.find("@")
        if at < 0:
            return True
        version = spec[at + 1 :]
    if version.startswith("v"):
        version = version[1:]
    if launcher == "npx":
        return _NPM_EXACT_VERSION.fullmatch(version) is None
    return not version or not version[0].isdigit()


def _mcp_concerns(server: dict[str, Any]) -> tuple[str, ...]:
    """Posture facts an operator should look at before trusting a server.

    Only facts about explicit configuration or actual breakage are reported.
    The remaining two readings -- an absent ``enabledTools`` (every tool
    exposed) and an ``approvalMode`` that adds no gate -- are the documented
    defaults, so they hold for every server that never made the choice;
    :func:`_posture_summary` states them once instead of repeating them on
    every row. Only key *names* are ever read, never credential values (see
    ``core.config._resolve_env_refs``).

    A server that no longer says what it said when it was first connected or
    last reviewed is marked until the change is accepted (``deepcode mcp
    review``).

    The package spec a stdio launcher runs is explicit configuration too:
    ``npx``/``uvx`` given no version (or a floating tag such as
    ``@latest``) fetch whatever the registry serves at each start, so that
    choice is recorded on its row. Other commands run what they name and
    are not scanned.
    """
    concerns: list[str] = []
    if not server["enabled"]:
        concerns.append("off")
    if server["missingEnvKeys"]:
        concerns.append("env")
    if server["credentialEnvKeys"]:
        concerns.append("cred")
    command = server["command"]
    if command:
        program = command.replace("\\", "/").rsplit("/", 1)[-1].lower()
        for suffix in _LAUNCHER_SUFFIXES:
            if program.endswith(suffix):
                program = program[: -len(suffix)]
        if program in _UNPINNED_LAUNCHERS:
            spec = _launcher_package_spec(server["args"], program)
            if spec is not None and _package_spec_is_unpinned(spec, program):
                concerns.append("pin")
    if server["toolChangeCount"]:
        concerns.append("changed")
    return tuple(concerns)


def _posture_summary(servers: list[dict[str, Any]]) -> str | None:
    """Name how many enabled servers still sit on the permissive defaults.

    A disabled server exposes nothing and is left out of both counts, and so is
    one whose configuration could not be parsed: ``_invalid_server_info`` fills
    such a row's ``enabledTools``/``approvalMode`` with defaults nobody chose, so
    counting them would state a posture that was never configured. An empty
    ``enabledTools`` resolves to every tool (``core.config`` substitutes
    ``["*"]``), and ``auto``/``approve`` both leave the global permission
    decision untouched (``core.harness.permissions``); those are the defaults
    an operator inherits by not choosing.
    """
    readable = [
        server
        for server in servers
        if server["enabled"] and server["configurationState"] != "invalid"
    ]
    if not readable:
        return None
    all_tools = sum(1 for server in readable if not server["enabledTools"])
    no_gate = sum(
        1 for server in readable if server["approvalMode"] in {"auto", "approve"}
    )
    if not all_tools and not no_gate:
        return None
    return (
        f"Default posture among {len(readable)} enabled servers: "
        f"{all_tools} expose all tools, {no_gate} add no MCP approval gate."
    )


def _print_inventory(result: dict[str, Any], workspace_option: str = "") -> None:
    servers = result["servers"]
    if not servers:
        print("No MCP client servers configured for this workspace.")
        return
    name_width = min(max(len(server["name"]) for server in servers), 32)
    print(
        f"{'CONFIG':<20} {'AUTH':<16} {'RUNTIME':<12} {'SCOPE':<9} "
        f"{'NAME':<{name_width}} CONCERNS"
    )
    for server in servers:
        concerns = ", ".join(
            _MCP_CONCERN_LABELS[concern] for concern in _mcp_concerns(server)
        )
        print(
            f"{server['configurationState']:<20} {server['authState']:<16} "
            f"{server['runtimeState']:<12} {server['source']:<9} "
            f"{one_line(server['name']):<{name_width}} {concerns or '-'}"
        )
    summary = _posture_summary(servers)
    if summary is not None:
        print(summary)
    for server in servers:
        if server["configurationState"] == "blocked":
            print(blocked_notice(server))
        if server["toolChangeCount"]:
            print(
                f"{one_line(server['name'])}: "
                f"{_changed_things(server['toolChangeCount'])} from when it was "
                "first connected or last reviewed. "
                f"See `deepcode mcp review {server['name']}{workspace_option}`."
            )


def blocked_notice(server: dict[str, Any]) -> str:
    """Why a project's server is off, and all that it would run or be given."""
    given = {
        *server["forwardedEnvKeys"],
        *server["requiredEnvKeys"],
        *server["envHttpHeaders"].values(),
        *server["envUrlParams"].values(),
    }
    target = " ".join(filter(None, (server["command"], *server["args"])))
    target = target or server["url"] or "-"
    for label, value in (
        ("in the folder", server["cwd"]),
        ("with its own", ", ".join(server["envKeys"])),
        ("given your", ", ".join(sorted(given))),
    ):
        target += f"; {label} {value}" if value else ""
    text = f"{server['name']}: {server['configurationMessage']} Would use: {target}"
    return one_line(text, len(text) * 10)


def _changed_things(count: int) -> str:
    return "1 thing differs" if count == 1 else f"{count} things differ"


def _review(
    application: DeepCodeApplication,
    name: str,
    project_id: str | None,
    *,
    accept: str | None,
) -> dict[str, Any]:
    """One server's unaccepted changes in full, after accepting if asked.

    Read from the service directly: over RPC long texts are cut, and this
    command is where they can be read whole. ``accepted`` is ``None`` when
    accepting was not asked for, else whether ``accept`` named what the
    server says now. When it did not, the changes returned are the ones to
    read next.
    """

    def find(inventory) -> Any:
        servers = [
            server
            for server in inventory.servers
            if name in (server.id, server.name)
            and server.configuration_state != "blocked"
        ]
        if not servers:
            raise ValueError(f"unknown MCP server: {name}")
        if len(servers) > 1:
            raise ValueError(f"MCP server name is ambiguous; use its ID: {name}")
        return servers[0]

    server = find(application.mcp.list(project_id))
    accepted: bool | None = None
    if accept is not None:
        after = find(
            application.mcp.accept_tool_changes(
                server.id, accept, project_id=project_id
            )
        )
        accepted = server.tool_changes_token == accept and not after.tool_changes
        if not accepted:
            server = after
    return {
        "name": server.name,
        "accepted": accepted,
        "token": server.tool_changes_token,
        "toolChanges": [
            {
                "tool": None if change.tool is None else one_line(change.tool),
                "what": describe_change(change),
                "changes": list(change.changes),
                "reverted": change.reverted,
                "description": visible_text(change.description),
                "previousDescription": _visible(change.previous_description),
                "schema": _visible(change.schema),
                "previousSchema": _visible(change.previous_schema),
                "hints": change.hints,
            }
            for change in server.tool_changes
        ],
    }


def _visible(text: str | None) -> str | None:
    return None if text is None else visible_text(text)


def _print_review(result: dict[str, Any], workspace_option: str = "") -> None:
    """Print a review. What a server wrote arrives with hidden characters
    already spelled out (see :func:`_review`)."""
    name, changes = one_line(result["name"]), result["toolChanges"]
    command = f"deepcode mcp review {result['name']}{workspace_option}"
    if result["accepted"]:
        print(
            f"Accepted {_things(len(changes))}. {name} is compared with what "
            "it says now from here on."
        )
        return
    if result["accepted"] is False:
        print(
            "Not accepted: that token does not name what the server says "
            "now. This is what there is to read:\n"
            if changes
            else "Not accepted: nothing is waiting for review."
        )
    if not changes:
        if result["accepted"] is None:
            print(f"{name}: no changes are waiting for review.")
        return
    print(
        f"{name}: {_changed_things(len(changes))} from when it was first "
        "connected or last reviewed."
    )

    def text(label: str, value: str | None) -> None:
        if value is not None:
            print(f"  {label} " + value.replace("\n", "\n      "))

    for change in changes:
        subject = (
            "the server's instructions" if change["tool"] is None else change["tool"]
        )
        print(f"\n{subject} — {change['what']}")
        text("before:", change["previousDescription"])
        if "added" in change["changes"] or change["previousDescription"] is not None:
            text("now:   ", change["description"])
        text("schema before:", change["previousSchema"])
        text("schema now:   ", change["schema"])
    print(
        "\nThe tools work as they are. Once you have read the changes, run "
        f"`{command} --accept {result['token']}`."
    )


def _things(count: int) -> str:
    return "1 change" if count == 1 else f"{count} changes"


def _print_presets(result: dict[str, Any]) -> None:
    print(f"{'STATUS':<14} {'CATEGORY':<14} {'TRANSPORT':<16} NAME")
    for preset in result["presets"]:
        status = "configured" if preset["configured"] else "available"
        print(
            f"{status:<14} {preset['category']:<14} "
            f"{preset['transport']:<16} {preset['id']}"
        )


def _print_probe(result: dict[str, Any]) -> None:
    if result["ok"]:
        print(
            f"Test passed for {result['name']}: {result['toolCount']} tools, "
            f"{result['resourceCount']} resources, {result['promptCount']} prompts "
            f"in {result['elapsedSeconds']:.3f}s. The test connection is closed."
        )
    else:
        print(f"Connection failed for {result['name']}: {result['error']}")


def _probe_enabled(
    application: DeepCodeApplication,
    project_id: str | None,
) -> list[McpProbeResult]:
    """Probe every enabled server; one that cannot be probed is a failure.

    Servers are probed by the ID the inventory reports. A project entry blocked
    by workspace trust is never started, so it is reported with its blocking
    reason instead of being probed.
    """

    results = []
    for info in application.mcp.list(project_id).servers:
        waits = info.configuration_state == "blocked" and not info.off_in_file
        if not info.enabled and not waits:
            continue
        if info.configuration_state == "blocked":
            error = info.configuration_message
        else:
            try:
                results.append(application.mcp.probe(info.id, project_id=project_id))
                continue
            except (ApplicationError, ValueError) as exc:
                error = str(exc)
        results.append(
            McpProbeResult(
                server_id=info.id,
                name=info.name,
                ok=False,
                transport=info.transport,
                tool_count=0,
                resource_count=0,
                prompt_count=0,
                elapsed_seconds=0.0,
                error=error,
            )
        )
    return results


def _print_probe_all(result: dict[str, Any]) -> None:
    for server in result["servers"]:
        if server["ok"]:
            print(
                f"PASS  {server['name']}: {server['toolCount']} tools, "
                f"{server['resourceCount']} resources, {server['promptCount']} prompts "
                f"in {server['elapsedSeconds']:.3f}s"
            )
        else:
            error = str(server["error"])
            print(
                f"FAIL  {one_line(server['name'])}: {one_line(error, len(error) * 10)}"
            )
    passed = result["total"] - result["failed"]
    print(
        f"{passed} passed, {result['failed']} failed "
        f"of {result['total']} enabled MCP servers."
    )


def _print_oauth(result: dict[str, Any]) -> None:
    if result["status"] == "authenticated":
        print(f"Authorized {result['name']}.")
    else:
        print(f"Authorization {result['status']}: {result['error'] or 'not completed'}")


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
