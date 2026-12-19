"""CLI for validating and planning declarative LOOP specs.

A preview: the two commands read a workflow file and say whether it holds
together and in what order its nodes would run. Nothing in the file is run.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from cli.agent_contract import error_payload
from core.loop_spec import LoopSpec, SpecError, load_spec


def _shown(text: str) -> str:
    """A line of an error, with nothing in it that a terminal would act on.

    An error may quote the file, and the file may hold an escape sequence or
    a character that reorders the line. (Names in a spec that loaded are
    visible text already: the reader refuses any other.)
    """
    return "".join(
        ch if ch.isprintable() else ch.encode("unicode_escape").decode("ascii")
        for ch in text
    )


def _complain(text: str) -> None:
    """Print to stderr; say nothing when the caller closed it (``2>&-``).

    ``print(file=None)`` would write to stdout, where a script expects the
    result and nothing else.
    """
    if sys.stderr is not None:
        print(text, file=sys.stderr)


def _load(args: argparse.Namespace) -> LoopSpec | None:
    """The spec, or ``None`` after the reason was printed to stderr."""
    try:
        return load_spec(args.path)
    except SpecError as exc:
        error_type, message, problems = (
            "spec.invalid",
            "LOOP spec is invalid",
            list(exc.errors),
        )
    except OSError as exc:
        error_type, message, problems = (
            "spec.unreadable",
            f"cannot read LOOP spec: {exc}",
            [],
        )
    if args.format == "text":
        _complain(f"error: {_shown(message)}")
        for problem in problems:
            first, *rest = problem.splitlines() or [""]
            _complain(f"  - {_shown(first)}")
            for line in rest:
                _complain(f"    {_shown(line)}")
    else:
        detail = {"errors": problems} if problems else None
        _complain(
            json.dumps(
                error_payload(error_type, message, detail=detail), ensure_ascii=False
            )
        )
    return None


def _validate(args: argparse.Namespace) -> int:
    spec = _load(args)
    if spec is None:
        return 1
    order = spec.topological_order()
    if args.format == "text":
        print(
            f"OK: {spec.name} · {len(spec.nodes)} node(s) · "
            f"{len(spec.edges)} edge(s) · join={spec.join_policy.value}"
        )
        print(f"  order: {', '.join(order)}")
    else:
        payload = {
            "ok": True,
            "name": spec.name,
            "nodes": len(spec.nodes),
            "edges": len(spec.edges),
            "joinPolicy": spec.join_policy.value,
            "order": order,
        }
        print(json.dumps(payload, ensure_ascii=False))
    return 0


def _plan(args: argparse.Namespace) -> int:
    spec = _load(args)
    if spec is None:
        return 1
    waves = spec.plan_waves()
    if args.format == "text":
        print(f"Plan: {spec.name}")
        for index, wave in enumerate(waves, start=1):
            print(f"  wave {index}: {', '.join(wave)}")
    else:
        payload = {
            "ok": True,
            "name": spec.name,
            "joinPolicy": spec.join_policy.value,
            "waves": waves,
        }
        print(json.dumps(payload, ensure_ascii=False))
    return 0


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="deepcode loop-spec",
        description=(
            "Check declarative LOOP workflow files. Preview: a file is "
            "validated and planned; nothing in it is run."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("validate", "Validate a LOOP spec and print its topological order."),
        ("plan", "Print the structural execution waves for a LOOP spec."),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument(
            "path", help="LOOP spec: YAML, or JSON when the name ends in .json."
        )
        command.add_argument(
            "--format",
            choices=("json", "text"),
            default="json",
            help="Output format (default: json).",
        )
    args = parser.parse_args(argv)
    handler = _validate if args.command == "validate" else _plan
    try:
        code = handler(args)
        for stream in (sys.stdout, sys.stderr):
            # A stream is None when the caller closed it (``>&-``).
            if stream is not None:
                stream.flush()
    except OSError as exc:
        return _output_failed(exc)
    return code


def _output_failed(exc: OSError) -> int:
    """A stream this command writes to is gone or cannot take more.

    Whoever was reading left (``… | head``; Windows reports that as EINVAL),
    or the output could not be written at all. Nothing more can be said to a
    reader who left; anything else is said on stderr if stderr still works.
    """
    if not isinstance(exc, BrokenPipeError):
        try:
            _complain(f"error: cannot write the result: {exc}")
        except OSError:
            pass
    _silence(sys.stdout)
    _silence(sys.stderr)
    return 1


def _silence(stream: Any) -> None:
    """Point a stream that fails at nothing, and leave a working one alone.

    Otherwise the interpreter finds the same failure again when it flushes
    the stream on its way out, and ends with its own exit code and message.
    """
    if stream is None:
        return
    try:
        stream.flush()
        return
    except (AttributeError, ValueError):
        return
    except OSError:
        pass
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(devnull, stream.fileno())
        finally:
            os.close(devnull)
    except (AttributeError, OSError, ValueError):
        pass


__all__ = ["run"]


if __name__ == "__main__":
    from core.platform_compat import configure_utf8_stdio

    configure_utf8_stdio()
    raise SystemExit(run())
