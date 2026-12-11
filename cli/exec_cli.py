"""``deepcode exec`` — one headless Turn on the shared Session runtime."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from cli.config_errors import format_config_error
from cli.execution_options import (
    add_access_preset_argument,
    add_reasoning_effort_argument,
    add_workspace_trust_argument,
    parse_access_preset,
)
from cli.thread_client import HeadlessTurnOptions
from cli.transcript import TranscriptMode
from cli.tui.text import effort_label
from core.application.errors import ApplicationError
from core.config import ConfigError
from core.domain.approval import Approval, ApprovalStatus
from core.domain.turn import TurnStatus
from core.events import serialize_event
from core.harness.approval_scope import requested_session_target
from core.skills.models import MAX_SELECTED_SKILLS


def _reasoning_preview(text: str, limit: int = 240) -> str:
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first[:limit] + ("…" if len(first) > limit else "")


def _emit_human(event, transcript_mode: TranscriptMode) -> None:
    msg = event.msg
    event_type = msg.type
    if event_type == "turn_started":
        print("· Turn started", flush=True)
    elif event_type == "tool_started":
        if transcript_mode is not TranscriptMode.SUMMARY:
            print(f"  → {msg.name}", flush=True)
    elif event_type == "tool_completed":
        if transcript_mode is not TranscriptMode.SUMMARY:
            mark = "⊘" if msg.denied else "✗" if msg.is_error else "✓"
            print(f"  {mark} {msg.name}", flush=True)
    elif event_type == "skill_loaded":
        if transcript_mode is not TranscriptMode.SUMMARY:
            print(
                f"  ◇ skill {msg.invocation.name} ({msg.invocation.kind.value})",
                flush=True,
            )
    elif event_type == "skill_load_failed":
        print(f"! skill error: {msg.message}", file=sys.stderr, flush=True)
    elif event_type == "agent_message":
        print(f"\n{msg.text}\n", flush=True)
    elif event_type == "agent_reasoning_started":
        if transcript_mode is not TranscriptMode.SUMMARY:
            print(f"  ◇ thinking · {effort_label(msg.effort)}", flush=True)
    elif event_type == "agent_reasoning_completed":
        if transcript_mode is TranscriptMode.SUMMARY:
            return
        if msg.availability.value == "opaque":
            print("    details unavailable from this model", flush=True)
            return
        if transcript_mode is TranscriptMode.NORMAL:
            text = _reasoning_preview(msg.summary_text or msg.trace_text)
            if text:
                print(f"    {text}", flush=True)
            return
        if msg.summary_text:
            print(f"    {msg.summary_text}", flush=True)
        if msg.trace_text and msg.trace_text != msg.summary_text:
            if msg.summary_text:
                print("    provider reasoning details", flush=True)
            print(f"    {msg.trace_text}", flush=True)
    elif event_type == "error":
        label = "warning" if msg.warning else "error"
        print(f"! {label}: {msg.message}", file=sys.stderr, flush=True)
    elif event_type == "task_complete":
        print(f"· done ({msg.stop_reason})", flush=True)


def _approval_decider(approval: Approval) -> ApprovalStatus:
    request = approval.request
    tool = str(request.get("toolName") or "tool")
    reason = str(request.get("reason") or "sensitive operation")
    if not sys.stdin.isatty():
        print(
            f"! denied approval for {tool}: non-interactive Ask mode; use "
            "--access full-access only if unrestricted execution is intended",
            file=sys.stderr,
            flush=True,
        )
        return ApprovalStatus.DENIED
    target = requested_session_target(request)
    print(
        f"\nApproval required for {tool}: {reason}\n"
        f"  y = allow once · a = always allow {target} this Session · "
        "anything else = deny\n> ",
        end="",
        file=sys.stderr,
        flush=True,
    )
    answer = sys.stdin.readline().strip().casefold()
    if answer in {"y", "yes"}:
        return ApprovalStatus.APPROVED_ONCE
    if answer in {"a", "always"}:
        return ApprovalStatus.APPROVED_SESSION
    return ApprovalStatus.DENIED


def _result_payload(result, final_message, final_text, exit_code: int) -> dict:
    profile = result.turn.execution_profile
    return {
        "type": "result",
        "status": result.turn.status.value,
        "stopReason": getattr(final_message, "stop_reason", None),
        "finalText": final_text,
        "sessionId": result.session_id,
        "turnId": result.turn.id,
        "model": profile.model_id if profile else None,
        "effort": profile.reasoning_effort if profile else None,
        "workspace": result.workspace,
        "exitCode": exit_code,
    }


def _write_last_message(path: str, text: str) -> None:
    """Write the final assistant answer to ``path`` plus a trailing newline."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text + ("" if text.endswith("\n") else "\n"), encoding="utf-8")


def _run(args: argparse.Namespace, *, shared_service: bool = True) -> int:
    transcript_mode = TranscriptMode.parse(
        "verbose" if args.verbose else args.transcript
    )
    workspace = os.path.abspath(args.workspace) if args.workspace is not None else None
    if not args.json:
        print(
            f"deepcode exec · workspace={workspace or '(stored Session workspace)'} "
            f"· access={args.access or 'inherit'}",
            file=sys.stderr,
            flush=True,
        )

    final_message = None
    final_text = None

    def on_event(event) -> None:
        nonlocal final_message, final_text
        event_type = getattr(event.msg, "type", None)
        if event_type == "agent_message":
            final_text = event.msg.text
        elif event_type == "task_complete":
            final_message = event.msg
            if event.msg.final_text:
                final_text = event.msg.final_text
        if args.json:
            print(json.dumps(serialize_event(event), ensure_ascii=False), flush=True)
        elif not args.json_result:
            _emit_human(event, transcript_mode)

    def emit_result(payload: dict) -> None:
        if args.json_result:
            print(json.dumps(payload, ensure_ascii=False), flush=True)

    try:
        runner_options = {}
        if shared_service:
            from cli.service_turn import run_service_turn

            runner = run_service_turn
            runner_options["detach"] = args.detach
        else:
            from cli.headless_turn import run_headless_turn

            runner = run_headless_turn
        result = runner(
            HeadlessTurnOptions(
                prompt=args.prompt,
                workspace=workspace,
                resume_id=args.resume,
                connection_id=args.connection,
                model=args.model,
                reasoning_effort=args.reasoning_effort,
                skill_identifiers=tuple(args.skill),
                max_iterations=args.max_iterations,
                trust_workspace=args.trust,
                access_preset=parse_access_preset(args.access),
                agent_preset=args.preset,
            ),
            on_event=on_event,
            decide_approval=_approval_decider,
            **runner_options,
        )
    except ConfigError as exc:
        message = format_config_error(exc)
        print(message, file=sys.stderr, flush=True)
        emit_result(
            {
                "type": "result",
                "status": "error",
                "error": message,
                "exitCode": 1,
            }
        )
        return 1
    except (ApplicationError, OSError, ValueError) as exc:
        message = exc.user_message if isinstance(exc, ApplicationError) else str(exc)
        print(f"error: {message}", file=sys.stderr, flush=True)
        emit_result(
            {
                "type": "result",
                "status": "error",
                "error": message,
                "exitCode": 1,
            }
        )
        return 1
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr, flush=True)
        emit_result(
            {
                "type": "result",
                "status": "interrupted",
                "exitCode": 130,
            }
        )
        return 130

    if getattr(args, "last_message_file", None):
        if final_text:
            _write_last_message(args.last_message_file, final_text)
        else:
            print(
                "! no final assistant message was produced; "
                f"{args.last_message_file} was not written",
                file=sys.stderr,
                flush=True,
            )

    print(
        f"session={result.session_id} · status={result.turn.status.value} "
        f"· model={result.turn.execution_profile.model_id if result.turn.execution_profile else 'unknown'} "
        f"· effort={result.turn.execution_profile.reasoning_effort if result.turn.execution_profile else 'auto'} "
        f"· workspace={result.workspace}",
        file=sys.stderr,
        flush=True,
    )
    if args.detach:
        print(
            json.dumps(
                {
                    "threadId": result.session_id,
                    "turnId": result.turn.id,
                    "status": result.turn.status.value,
                    "detached": True,
                }
            ),
            flush=True,
        )
        return 0
    exit_code = 0 if result.turn.status is TurnStatus.COMPLETED else 1
    emit_result(_result_payload(result, final_message, final_text, exit_code))
    return exit_code


def build_parser(*, shared_service: bool = True) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deepcode exec",
        description="Run one durable coding Turn headlessly.",
    )
    parser.add_argument(
        "--detach",
        action="store_true",
        help="Submit to the service and return its task identity without waiting",
    )
    parser.add_argument("prompt", help="The coding task to perform.")
    parser.add_argument(
        "--workspace",
        "-w",
        default=None,
        help=(
            "Workspace for a new Session (default: current directory), or an "
            "explicit process-local override with --resume."
        ),
    )
    parser.add_argument(
        "--resume",
        metavar="SESSION_ID",
        help="Run this Turn in an existing canonical Session.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit one JSON event per line (NDJSON) instead of a transcript.",
    )
    parser.add_argument(
        "--json-result",
        action="store_true",
        help=(
            "Print one final result object on stdout after the run. With "
            "--json it follows the event stream; alone it is the only stdout "
            "line. Not used with --detach."
        ),
    )
    parser.add_argument(
        "--last-message-file",
        metavar="PATH",
        default=None,
        help=(
            "Write the final assistant answer to PATH after the run. This is "
            "additive: stdout and stderr keep their existing contract."
        ),
    )
    transcript = parser.add_mutually_exclusive_group()
    transcript.add_argument(
        "--transcript",
        choices=[mode.value for mode in TranscriptMode],
        default=TranscriptMode.NORMAL.value,
        help="Choose how much reasoning and tool detail to print.",
    )
    transcript.add_argument(
        "--verbose",
        action="store_true",
        help="Alias for --transcript verbose.",
    )
    parser.add_argument("--model", "-m", default=None, help="Override the model id.")
    parser.add_argument(
        "--connection",
        "-c",
        default=None,
        help="Use a named LLM connection from `deepcode provider list`.",
    )
    add_reasoning_effort_argument(parser)
    add_access_preset_argument(parser)
    add_workspace_trust_argument(parser)
    parser.add_argument(
        "--preset",
        default=None,
        metavar="ID",
        help=(
            "Agent preset for a new Session (persona + tool face); "
            "see `deepcode exec` docs or the TUI /preset list."
        ),
    )
    parser.add_argument(
        "--skill",
        action="append",
        default=[],
        metavar="ID_OR_NAME",
        help="Select a Skill for this Turn (repeatable, maximum 8).",
    )
    parser.set_defaults(max_iterations=None)
    if not shared_service:
        parser.add_argument(
            "--max-iterations", type=int, help="Optional model-sampling limit."
        )
    return parser


def main(argv: list[str] | None = None, *, shared_service: bool = True) -> int:
    parser = build_parser(shared_service=shared_service)
    args = parser.parse_args(argv)
    if args.detach and not shared_service:
        parser.error("--detach requires the shared service")
    if args.detach and args.last_message_file:
        parser.error("--last-message-file cannot be combined with --detach")
    if len(args.skill) > MAX_SELECTED_SKILLS:
        parser.error(f"--skill may be specified at most {MAX_SELECTED_SKILLS} times")
    return _run(args, shared_service=shared_service)


if __name__ == "__main__":
    raise SystemExit(main())
