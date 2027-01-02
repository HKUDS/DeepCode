"""Manage canonical DeepCode Sessions from the command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import closing

from core.application import DeepCodeApplication
from core.application.errors import ApplicationError
from core.sessions import SessionStore


def _confirm(session_id: str) -> bool:
    if not sys.stdin.isatty():
        print(
            "error: permanent deletion requires --yes when stdin is not interactive",
            file=sys.stderr,
        )
        return False
    answer = input(
        f"Permanently delete Session {session_id}? "
        "Conversation history cannot be recovered. [y/N] "
    )
    return answer.strip().lower() in {"y", "yes"}


def _delete(args: argparse.Namespace) -> int:
    if not args.yes and not _confirm(args.session_id):
        if sys.stdin.isatty():
            print("Deletion cancelled.")
        return 2

    try:
        with closing(
            DeepCodeApplication.open(
                host_surface="session_cli",
                run_automation_scheduler=False,
            )
        ) as application:
            result = application.deletions.delete(args.session_id)
    except ApplicationError as exc:
        if args.json:
            print(
                json.dumps(
                    {
                        "deleted": False,
                        "sessionId": args.session_id,
                        "error": {
                            "code": exc.code,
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

    payload = {
        "deleted": True,
        "sessionId": result.thread_id,
        "cleanupPending": result.cleanup_pending,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        suffix = " (background cleanup pending)" if result.cleanup_pending else ""
        print(f"Deleted Session {result.thread_id}{suffix}.")
    return 0


def _search(args: argparse.Namespace) -> int:
    root = os.environ.get("DEEPCODE_SESSIONS_DIR")
    store = SessionStore(root) if root else SessionStore()
    try:
        hits = store.search_sessions(args.query, limit=args.limit)
    finally:
        store.close()
    if args.json:
        print(
            json.dumps(
                {
                    "query": args.query,
                    "results": [hit.to_dict() for hit in hits],
                },
                ensure_ascii=False,
            )
        )
        return 0
    if not hits:
        print("No Sessions matched.")
        return 0
    for hit in hits:
        title = hit.title or "(untitled)"
        print(f"{hit.session_id}  {hit.updated_at[:10]}  {title}")
        if hit.snippet:
            print(f"    {hit.snippet}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deepcode session",
        description="Manage canonical DeepCode conversation Sessions.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    delete = commands.add_parser(
        "delete",
        help="Permanently delete a Session and its derived application state.",
    )
    delete.add_argument("session_id", help="Exact Session id to delete.")
    delete.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Skip the interactive permanent-deletion confirmation.",
    )
    delete.add_argument(
        "--json",
        action="store_true",
        help="Print a machine-readable result.",
    )
    search = commands.add_parser(
        "search",
        help="Full-text search over Session titles and transcripts.",
    )
    search.add_argument("query", help="Text to search for.")
    search.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of matches to print (default: 20).",
    )
    search.add_argument(
        "--json",
        action="store_true",
        help="Print a machine-readable result.",
    )
    return parser


def run(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "delete":
        return _delete(args)
    if args.command == "search":
        return _search(args)
    parser.error(f"unsupported command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(run())
