"""Machine-readable contract for the agent-facing DeepCode CLI.

The CLI is a tool surface for agents as much as for people. This module keeps
the exit-code matrix and derives a JSON description of the parsers that
agent-facing commands expose, so a caller can discover flags and subcommands
without scraping ``--help``.
"""

from __future__ import annotations

import argparse
from typing import Any

SCHEMA_VERSION = 1

# Keep this list aligned with what the CLI actually returns. Codes that are
# not listed here remain implementation details, not contract.
EXIT_CODES: tuple[dict[str, Any], ...] = (
    {
        "code": 0,
        "name": "success",
        "meaning": "The command completed successfully.",
        "retryable": False,
    },
    {
        "code": 1,
        "name": "failure",
        "meaning": "The command failed or the Turn did not complete.",
        "retryable": False,
    },
    {
        "code": 2,
        "name": "usage",
        "meaning": "Invalid arguments, or a destructive action was not confirmed.",
        "retryable": False,
    },
    {
        "code": 130,
        "name": "interrupted",
        "meaning": "The command was interrupted by the user.",
        "retryable": True,
    },
)

_COMMAND_SUMMARIES = {
    "approvals": "List and resolve durable approval requests.",
    "exec": "Run one durable coding Turn headlessly.",
    "session": "Manage canonical DeepCode conversation Sessions.",
    "schema": "Print the machine-readable CLI contract.",
    "exit-codes": "Print the CLI exit-code matrix.",
    "doctor": "Run local configuration and runtime self-checks.",
}


class UnknownCommand(ValueError):
    """The requested command is not part of the agent-facing contract."""

    def __init__(self, name: str, available: tuple[str, ...]) -> None:
        super().__init__(
            f"unknown command {name!r}; available: {', '.join(available) or 'none'}"
        )
        self.name = name
        self.available = available


def error_payload(
    error_type: str,
    message: str,
    *,
    hint: str | None = None,
    retry_argv: list[str] | None = None,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The shared ``{ok: false, error: ...}`` shape for agent consumers."""

    error: dict[str, Any] = {"type": error_type, "message": message}
    if hint:
        error["hint"] = hint
    if retry_argv:
        error["retry_argv"] = retry_argv
    if detail:
        error["detail"] = detail
    return {"ok": False, "error": error}


def exit_codes_payload() -> dict[str, Any]:
    return {"schemaVersion": SCHEMA_VERSION, "codes": list(EXIT_CODES)}


def build_schema(command: str | None = None) -> dict[str, Any]:
    """Return the whole contract, or one command's schema when named."""

    commands = _command_schemas()
    if command is not None:
        entry = commands.get(command)
        if entry is None:
            raise UnknownCommand(command, tuple(sorted(commands)))
        return entry
    return {
        "schemaVersion": SCHEMA_VERSION,
        "name": "deepcode",
        "commands": [commands[name] for name in sorted(commands)],
    }


def _command_schemas() -> dict[str, dict[str, Any]]:
    from cli import approvals_cli, exec_cli, session_cli

    commands: dict[str, dict[str, Any]] = {}
    for name, module in (
        ("approvals", approvals_cli),
        ("exec", exec_cli),
        ("session", session_cli),
    ):
        builder = getattr(module, "build_parser", None)
        if builder is None:
            continue
        commands[name] = {
            "name": name,
            "summary": _COMMAND_SUMMARIES[name],
            "parser": parser_to_schema(builder()),
        }
    commands["schema"] = {
        "name": "schema",
        "summary": _COMMAND_SUMMARIES["schema"],
        "arguments": [
            {
                "name": "command",
                "required": False,
                "help": "Limit the output to one command.",
            }
        ],
    }
    commands["exit-codes"] = {
        "name": "exit-codes",
        "summary": _COMMAND_SUMMARIES["exit-codes"],
        "arguments": [],
    }
    commands["doctor"] = {
        "name": "doctor",
        "summary": _COMMAND_SUMMARIES["doctor"],
        "options": [
            {
                "name": "json",
                "flags": ["--json"],
                "help": "Print a machine-readable report.",
                "required": False,
            }
        ],
    }
    return commands


def parser_to_schema(parser: argparse.ArgumentParser) -> dict[str, Any]:
    """Describe an argparse parser without exposing Python objects."""

    options: list[dict[str, Any]] = []
    positionals: list[dict[str, Any]] = []
    subcommands: dict[str, Any] = {}
    for action in parser._actions:  # argparse exposes no public iterator.
        if isinstance(action, argparse._HelpAction):
            continue
        if isinstance(action, argparse._SubParsersAction):
            subcommands = {
                name: parser_to_schema(child) for name, child in action.choices.items()
            }
            continue
        entry = _action_schema(action)
        if action.option_strings:
            options.append(entry)
        else:
            positionals.append(entry)
    schema: dict[str, Any] = {
        "prog": parser.prog,
        "description": parser.description,
    }
    if options:
        schema["options"] = options
    if positionals:
        schema["positionals"] = positionals
    if subcommands:
        schema["subcommands"] = subcommands
    return schema


def _action_schema(action: argparse.Action) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": action.dest,
        "help": action.help,
        "required": bool(action.required),
    }
    if action.option_strings:
        entry["flags"] = list(action.option_strings)
    if action.choices is not None and not isinstance(action.choices, dict):
        entry["choices"] = list(action.choices)
    if action.type is not None:
        entry["type"] = getattr(action.type, "__name__", str(action.type))
    if action.nargs is not None:
        entry["nargs"] = action.nargs
    if action.default is not argparse.SUPPRESS:
        entry["default"] = _json_default(action.default)
    return entry


def _json_default(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_json_default(item) for item in value]
    return str(value)


__all__ = [
    "EXIT_CODES",
    "SCHEMA_VERSION",
    "UnknownCommand",
    "build_schema",
    "error_payload",
    "exit_codes_payload",
    "parser_to_schema",
]
