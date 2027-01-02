"""Find, install and manage Plugins consumed by every DeepCode surface."""

from __future__ import annotations

import argparse
import json
import sys

from core.application.plugin_service import (
    PluginDiscovery,
    PluginMarket,
    PluginPreview,
    PluginService,
)
from core.application.views import (
    plugin_diagnostic_view,
    plugin_info_view,
    plugin_market_view,
)
from core.application.errors import ApplicationError
from core.plugins.host import LocalPluginHost
from core.skills.host import SkillWorkspaceRegistry


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deepcode plugin",
        description=(
            "Install Plugins from GitHub or a catalog, or use a local folder. "
            "Their Skills, commands and MCP servers join the shared runtime."
        ),
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List registered Plugins and validation errors.")
    add = commands.add_parser("add", help="Register a local Plugin directory.")
    add.add_argument("path")
    for action in ("enable", "disable"):
        command = commands.add_parser(action, help=f"{action.title()} a Plugin.")
        command.add_argument("plugin_id")
    search = commands.add_parser("search", help="Search the Plugin catalogs.")
    search.add_argument("words", nargs="*")
    search.add_argument(
        "--refresh", action="store_true", help="Download the catalogs again."
    )
    install = commands.add_parser(
        "install",
        help="Install owner/repo, an https:// Git address, or CATALOG:NAME.",
    )
    install.add_argument("source")
    update = commands.add_parser("update", help="Get a Plugin's newest version.")
    update.add_argument("plugin_id")
    remove = commands.add_parser(
        "remove",
        help="Remove a Plugin. A local folder of your own is not deleted.",
    )
    remove.add_argument("plugin_id")
    for command in (install, update, remove):
        command.add_argument("--yes", action="store_true", help="Skip confirmation.")
    return parser


def run(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    skill_hosts = SkillWorkspaceRegistry()
    host = LocalPluginHost(skill_hosts, monitor=False)
    service = PluginService(host)
    try:
        if args.command == "list":
            return _print_discovery(service.list(), as_json=args.json)
        if args.command == "add":
            return _print_discovery(service.add(args.path), as_json=args.json)
        if args.command in {"enable", "disable"}:
            return _print_discovery(
                service.set_enabled(
                    args.plugin_id,
                    enabled=args.command == "enable",
                ),
                as_json=args.json,
            )
        if args.command == "search":
            return _print_market(
                service.market(refresh=args.refresh),
                " ".join(args.words).casefold().split(),
                as_json=args.json,
            )
        if args.command in {"install", "update"}:
            return _install(service, args)
        if args.command == "remove":
            current = next(
                (
                    plugin
                    for plugin in service.list().plugins
                    if plugin.id == args.plugin_id or plugin.name == args.plugin_id
                ),
                None,
            )
            if current is None:
                raise ValueError(f"Plugin is not registered: {args.plugin_id}")
            kept = "its copy is deleted" if current.origin else "source files kept"
            if not _confirmed(args, f"Remove Plugin {current.name!r} ({kept})?"):
                return 1
            removed = service.remove(current.id)
            if args.json:
                print(
                    json.dumps(
                        {"removed": True, "plugin": plugin_info_view(removed)},
                        ensure_ascii=False,
                    )
                )
            else:
                print(f"removed {removed.name} ({removed.id}); {kept}")
            return 0
    except (ApplicationError, OSError, ValueError) as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        service.close()
        skill_hosts.close()
    return 2


def _confirmed(args: argparse.Namespace, question: str) -> bool:
    if args.yes:
        return True
    if not sys.stdin.isatty():
        raise ValueError(f"{args.command} requires --yes when stdin is not interactive")
    if input(f"{question} [y/N] ").strip().lower() in {"y", "yes"}:
        return True
    print("cancelled")
    return False


def _visible(text: str) -> str:
    """``text`` of a Plugin with its control characters spelled out.

    Sent to the terminal they could wipe the line that names a command.
    """
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def _install(service: PluginService, args: argparse.Namespace) -> int:
    """Show what a Plugin adds and runs before anything is installed."""

    if args.command == "update":
        current = next(
            (
                plugin.id
                for plugin in service.list().plugins
                if args.plugin_id in (plugin.id, plugin.name)
            ),
            args.plugin_id,
        )
        found = service.look_for_update(current)
    elif (parts := args.source.split(":", 1))[0] in {
        catalog.id for catalog in service.store.catalogs()
    } and len(parts) == 2:
        found = service.look_at_entry(*parts)
    else:
        found = service.look(args.source)
    if found is None or getattr(found, "change", None) == "same":
        print(f"{getattr(args, 'plugin_id', None) or args.source} is up to date")
        return 0
    if not isinstance(found, PluginPreview):
        print(f"added catalog {found.id} with {len(found.entries)} Plugins")
        print(
            "Run `deepcode plugin search`, then `deepcode plugin install CATALOG:NAME`"
        )
        return 0
    plugin = found.plugin
    if not args.json:
        print(_visible(f"{plugin.name} {plugin.version or ''}".rstrip()))
        if plugin.description:
            print(_visible(plugin.description))
        if origin := plugin.origin:
            source = _visible(" ".join(filter(None, (origin.url, origin.path))))
            print(f"  From        {source} @ {origin.commit[:10]}")
        for skill in plugin.skills:
            command = ":" in skill.name
            kind = "Command     /" if command else "Skill       "
            print(f"  {kind}{_visible(skill.name)}")
        for server in plugin.servers:
            needs = f"  (needs {', '.join(server.needed_keys)})" * bool(
                server.needed_keys
            )
            print(_visible(f"  MCP server  {server.name}: {server.target}{needs}"))
        for component in plugin.components:
            if component.status == "unsupported":
                print(f"  Not used    {component.item_count} {component.kind}")
    if not _confirmed(args, f"Install {plugin.name}?"):
        return 1
    return _print_discovery(service.install(found.id), as_json=args.json)


def _print_market(market: PluginMarket, words: list[str], *, as_json: bool) -> int:
    entries = [
        entry
        for entry in market.entries
        if all(
            word in f"{entry.name} {entry.display_name} {entry.description}".casefold()
            for word in words
        )
    ]
    if as_json:
        print(
            json.dumps(
                plugin_market_view(PluginMarket(market.catalogs, tuple(entries))),
                ensure_ascii=False,
            )
        )
        return 0
    for catalog in market.catalogs:
        if catalog.error:
            print(f"warning: {catalog.name}: {catalog.error}", file=sys.stderr)
    for entry in entries:
        mark = "installed  " if entry.installed_id else ""
        print(_visible(f"{entry.catalog_id}:{entry.name}"))
        print(f"  {mark}{_visible(entry.description)}")
    if not entries:
        print("No Plugins found.")
    return 0


def _print_discovery(discovery: PluginDiscovery, *, as_json: bool) -> int:
    if as_json:
        print(
            json.dumps(
                {
                    "revision": discovery.revision,
                    "plugins": [
                        plugin_info_view(plugin) for plugin in discovery.plugins
                    ],
                    "diagnostics": [
                        plugin_diagnostic_view(item) for item in discovery.diagnostics
                    ],
                },
                ensure_ascii=False,
            )
        )
        return 0
    for diagnostic in discovery.diagnostics:
        print(
            f"{diagnostic.severity}: {_visible(diagnostic.message)}",
            file=sys.stderr,
        )
    if not discovery.plugins:
        print("No Plugins registered.")
        return 0
    print(f"{'STATUS':<10} {'VERSION':<14} {'NAME':<28} PATH")
    for plugin in discovery.plugins:
        print(
            f"{plugin.status:<10} {_visible(plugin.version or '-'):<14} "
            f"{_visible(plugin.name)[:28]:<28} {plugin.path}"
        )
        if plugin.error:
            print(f"  error: {_visible(plugin.error)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
