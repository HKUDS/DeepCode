"""List and resolve durable approval requests from any DeepCode process."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing

from cli.exec_cli import print_approval
from core.application import DeepCodeApplication
from core.application.errors import ApplicationError
from core.application.views import approval_view
from core.domain.approval import ApprovalStatus
from core.mcp.tool_baseline import one_line


def _open_application() -> DeepCodeApplication:
    return DeepCodeApplication.open(
        host_surface="approvals_cli",
        run_automation_scheduler=False,
    )


def _print_error(args: argparse.Namespace, exc: ApplicationError) -> int:
    if args.json:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": {
                        "type": exc.code,
                        "message": exc.user_message,
                        "details": exc.details,
                    },
                },
                ensure_ascii=False,
            )
        )
    else:
        print(f"error [{exc.code}]: {exc.user_message}", file=sys.stderr)
    return 1


def _list(args: argparse.Namespace, application: DeepCodeApplication) -> int:
    approvals = application.approvals.pending(limit=args.limit)

    if args.json:
        print(
            json.dumps(
                {
                    "count": len(approvals),
                    "pending": [approval_view(approval) for approval in approvals],
                },
                ensure_ascii=False,
            )
        )
        return 0
    if not approvals:
        print("No pending approvals.")
        return 0
    for approval in approvals:
        tool = one_line(str(approval.request.get("toolName") or "tool"))
        print(
            f"{approval.id}  {tool}  {approval.category.value}  "
            f"thread={approval.thread_id}  turn={approval.turn_id}  "
            f"requested={approval.requested_at.strftime('%Y-%m-%d %H:%M')}"
        )
        print_approval(approval, file=sys.stdout, keys=False)
    return 0


def _resolve(
    args: argparse.Namespace, application: DeepCodeApplication, decision: ApprovalStatus
) -> int:
    resolved = application.approvals.respond(args.approval_id, decision=decision)

    if args.json:
        print(
            json.dumps(
                {"approval": approval_view(resolved)},
                ensure_ascii=False,
            )
        )
        return 0
    verb = "Approved" if decision is not ApprovalStatus.DENIED else "Denied"
    scope = " for this Session" if decision is ApprovalStatus.APPROVED_SESSION else ""
    print(f"{verb} {resolved.id}{scope}.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deepcode approvals",
        description="List and resolve durable approval requests.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    list_parser = commands.add_parser(
        "list",
        help="List pending approval requests across every Session.",
    )
    list_parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum number of requests to print (default: 50).",
    )
    list_parser.add_argument(
        "--json",
        action="store_true",
        help="Print a machine-readable result.",
    )
    for name, help_text in (
        ("approve", "Approve one pending request."),
        ("deny", "Deny one pending request."),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("approval_id", help="Approval id (apr_...).")
        if name == "approve":
            command.add_argument(
                "--session",
                action="store_true",
                help="Remember this exact tool/scope for the rest of the Session.",
            )
        command.add_argument(
            "--json",
            action="store_true",
            help="Print a machine-readable result.",
        )
    return parser


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        with closing(_open_application()) as application:
            if args.command == "list":
                return _list(args, application)
            decision = ApprovalStatus.DENIED
            if args.command == "approve":
                decision = (
                    ApprovalStatus.APPROVED_SESSION
                    if args.session
                    else ApprovalStatus.APPROVED_ONCE
                )
            return _resolve(args, application, decision)
    except ApplicationError as exc:
        return _print_error(args, exc)
    except (OSError, sqlite3.Error) as exc:
        return _print_error(
            args, ApplicationError(f"Cannot access local approval storage: {exc}")
        )


__all__ = ["run"]


if __name__ == "__main__":
    raise SystemExit(run())
