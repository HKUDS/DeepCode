"""Agent-facing CLI contract commands: schema, exit-codes, doctor."""

from __future__ import annotations

import argparse
import json
import platform
import sys

from cli.agent_contract import (
    UnknownCommand,
    build_schema,
    error_payload,
    exit_codes_payload,
)


def _schema(args: argparse.Namespace) -> int:
    try:
        payload = build_schema(args.schema_command)
    except UnknownCommand as exc:
        print(
            json.dumps(
                error_payload(
                    "usage.unknown_command",
                    str(exc),
                    hint="run `deepcode schema` to list the available commands",
                    detail={"available": list(exc.available)},
                ),
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _exit_codes(args: argparse.Namespace) -> int:
    print(json.dumps(exit_codes_payload(), ensure_ascii=False, indent=2))
    return 0


def _check_python() -> dict:
    try:
        ok = sys.version_info >= (3, 12)
    except Exception as exc:  # noqa: BLE001 - a doctor check reports, never raises
        return {"name": "python", "status": "fail", "detail": str(exc)}
    return {
        "name": "python",
        "status": "pass" if ok else "fail",
        "detail": platform.python_version(),
    }


def _check_home() -> dict:
    from core.config import deepcode_home

    home = deepcode_home()
    if home.exists():
        return {"name": "home", "status": "pass", "detail": str(home)}
    return {
        "name": "home",
        "status": "warn",
        "detail": f"{home} does not exist; run `deepcode init`",
    }


def _check_config() -> dict:
    from core.config import load_config

    try:
        load_config()
    except Exception as exc:  # noqa: BLE001 - a broken config is the finding
        return {
            "name": "config",
            "status": "fail",
            "detail": f"configuration could not be loaded ({type(exc).__name__})",
        }
    return {"name": "config", "status": "pass", "detail": "configuration loads"}


def _check_sessions() -> dict:
    from core.sessions import SessionStore

    store = None
    try:
        store = SessionStore()
        sessions = store.list_sessions(limit=1)
        index = store._index
        if index is None or not index.available:
            return {
                "name": "sessions",
                "status": "warn",
                "detail": "session index unavailable; JSONL fallback is active",
            }
        return {
            "name": "sessions",
            "status": "pass",
            "detail": f"{len(sessions)} recent session(s); index available",
        }
    except Exception as exc:  # noqa: BLE001 - a doctor check reports, never raises
        return {"name": "sessions", "status": "fail", "detail": str(exc)[:500]}
    finally:
        if store is not None:
            store.close()


def _check_sandbox() -> dict:
    from core.harness.sandbox import sandbox_backend

    try:
        backend = sandbox_backend()
    except Exception as exc:  # noqa: BLE001 - a doctor check reports, never raises
        return {"name": "sandbox", "status": "fail", "detail": str(exc)[:500]}
    if backend == "none":
        return {
            "name": "sandbox",
            "status": "warn",
            "detail": "no OS sandbox backend available; approval-first remains",
        }
    return {"name": "sandbox", "status": "pass", "detail": backend}


def _checks() -> list[dict]:
    return [
        _check_python(),
        _check_home(),
        _check_config(),
        _check_sessions(),
        _check_sandbox(),
    ]


def _doctor(args: argparse.Namespace) -> int:
    from core.config import deepcode_home
    from core.version import __version__

    checks = _checks()
    ok = all(check["status"] != "fail" for check in checks)
    payload = {
        "schemaVersion": 1,
        "ok": ok,
        "version": __version__,
        "home": str(deepcode_home()),
        "checks": checks,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for check in checks:
            print(f"[{check['status'].upper():<4}] {check['name']}: {check['detail']}")
        print(
            f"\n{'OK' if ok else 'FAILED'} · deepcode {__version__} · {payload['home']}"
        )
    return 0 if ok else 1


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="deepcode",
        description="Agent-facing CLI contract and self-checks.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    schema = commands.add_parser(
        "schema",
        help="Print the machine-readable CLI contract.",
    )
    schema.add_argument(
        "schema_command",
        metavar="command",
        nargs="?",
        help="Limit the output to one command.",
    )
    commands.add_parser(
        "exit-codes",
        help="Print the CLI exit-code matrix.",
    )
    doctor = commands.add_parser(
        "doctor",
        help="Run local configuration and runtime self-checks.",
    )
    doctor.add_argument(
        "--json",
        action="store_true",
        help="Print a machine-readable report.",
    )
    args = parser.parse_args(argv)
    if args.command == "schema":
        return _schema(args)
    if args.command == "exit-codes":
        return _exit_codes(args)
    if args.command == "doctor":
        return _doctor(args)
    parser.error(f"unsupported command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(run())
