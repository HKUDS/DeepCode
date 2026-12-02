"""CLI for validating and planning declarative LOOP specs."""

from __future__ import annotations

import argparse
import json
import sys

from core.loop_spec import SpecError, load_spec


def _error(message: str, detail: dict | None = None) -> dict:
    error: dict = {"type": "spec.invalid", "message": message}
    if detail:
        error["detail"] = detail
    return {"ok": False, "error": error}


def _load(path: str):
    try:
        return load_spec(path)
    except SpecError as exc:
        print(
            json.dumps(
                _error(
                    "LOOP spec is invalid",
                    {"errors": list(exc.errors)},
                ),
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return None
    except OSError as exc:
        print(
            json.dumps(
                _error(f"cannot read LOOP spec: {exc}"),
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return None


def _validate(args: argparse.Namespace) -> int:
    spec = _load(args.path)
    if spec is None:
        return 1
    payload = {
        "ok": True,
        "name": spec.name,
        "nodes": len(spec.nodes),
        "edges": len(spec.edges),
        "joinPolicy": spec.join_policy.value,
        "order": spec.topological_order(),
    }
    if args.format == "text":
        print(
            f"OK: {spec.name} · {len(spec.nodes)} node(s) · "
            f"{len(spec.edges)} edge(s) · join={spec.join_policy.value}"
        )
    else:
        print(json.dumps(payload, ensure_ascii=False))
    return 0


def _plan(args: argparse.Namespace) -> int:
    spec = _load(args.path)
    if spec is None:
        return 1
    payload = {
        "ok": True,
        "name": spec.name,
        "joinPolicy": spec.join_policy.value,
        "waves": spec.plan_waves(),
    }
    if args.format == "text":
        print(f"Plan: {spec.name}")
        for index, wave in enumerate(payload["waves"], start=1):
            print(f"  wave {index}: {', '.join(wave)}")
    else:
        print(json.dumps(payload, ensure_ascii=False))
    return 0


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="deepcode loop-spec",
        description="Validate and plan declarative LOOP workflow specs.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("validate", "Validate a LOOP spec and print its topological order."),
        ("plan", "Print the structural execution waves for a LOOP spec."),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("path", help="YAML or JSON LOOP spec.")
        command.add_argument(
            "--format",
            choices=("json", "text"),
            default="json",
            help="Output format (default: json).",
        )
    args = parser.parse_args(argv)
    if args.command == "validate":
        return _validate(args)
    if args.command == "plan":
        return _plan(args)
    parser.error(f"unsupported command: {args.command}")
    return 2


__all__ = ["run"]


if __name__ == "__main__":
    raise SystemExit(run())
