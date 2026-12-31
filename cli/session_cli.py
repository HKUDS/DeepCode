"""Manage canonical DeepCode Sessions from the command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from core.application import DeepCodeApplication
from core.application.errors import ApplicationError
from core.application.views import goal_outcome_view, timestamp
from core.domain.item import Item, ItemKind, ItemStatus
from core.domain.thread import ThreadMode
from core.domain.turn import Turn
from core.persistence.database import Database, default_database_path
from core.persistence.execution_repository import ItemRepository, TurnRepository
from core.persistence.migrations import LATEST_SCHEMA_VERSION
from core.persistence.thread_repository import ThreadRepository
from core.sessions import Session, SessionStore
from core.sessions.thread_goal_store import ThreadGoalStore, ThreadGoalStoreError

_TOOL_ITEM_KINDS = frozenset(
    {
        ItemKind.TOOL_CALL,
        ItemKind.COMMAND_EXECUTION,
        ItemKind.FILE_CHANGE,
        ItemKind.PLAN,
    }
)
_TOOL_MARKS = {
    ItemStatus.COMPLETED.value: "✓",
    ItemStatus.FAILED.value: "✗",
    ItemStatus.DECLINED.value: "✗",
}
_TOOL_STATUS_LABELS = {
    ItemStatus.COMPLETED.value: "completed",
    ItemStatus.FAILED.value: "failed",
    ItemStatus.DECLINED.value: "denied",
    ItemStatus.IN_PROGRESS.value: "in progress",
    ItemStatus.PENDING.value: "pending",
}
_GOAL_REVIEW_LIMIT = 20
_NO_TURNS_RECORDED = "No Turns recorded for this Session."
_NO_TURN_FACTS = (
    "Per-Turn facts are unavailable: this Session has no records in the "
    "local state database."
)


def _one_line(value: object, limit: int = 100) -> str:
    text = " ".join(str(value).split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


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

    application = DeepCodeApplication.open(
        host_surface="session_cli",
        run_automation_scheduler=False,
    )
    try:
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
    finally:
        application.close()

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


def _show_error(
    args: argparse.Namespace,
    session_id: str,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> int:
    if args.json:
        print(
            json.dumps(
                {
                    "sessionId": session_id,
                    "error": {
                        "code": code,
                        "message": message,
                        "details": details or {},
                    },
                },
                ensure_ascii=False,
            )
        )
    else:
        print(f"error [{code}]: {message}", file=sys.stderr)
    return 1


def _recorded_state(
    session_id: str,
) -> tuple[bool, list[Turn], dict[str, list[Item]]]:
    """The Turns and Items the local state database recorded for one Session.

    Read directly, without opening the application: ``session show`` must not
    recover interrupted work, resume queued Turns or rewrite projections. An
    empty first value means the Session has no projection in the state
    database (or the database is not at the current schema yet).
    """

    database = Database(default_database_path())
    if database.schema_version() != LATEST_SCHEMA_VERSION:
        return False, [], {}
    with database.read() as connection:
        if ThreadRepository(connection).get(session_id) is None:
            return False, [], {}
        turns = TurnRepository(connection).list_for_thread(session_id)
        items = {
            turn.id: ItemRepository(connection).list_for_turn(turn.id) for turn in turns
        }
    return True, turns, items


def _goal_report(store: SessionStore, session_id: str) -> dict[str, Any] | None:
    goal_store = ThreadGoalStore(store)
    try:
        record = goal_store.read_record(session_id)
        if record.goal is None:
            return None
        reviews = goal_store.read_reviews(
            session_id,
            goal_id=record.goal.id,
            limit=_GOAL_REVIEW_LIMIT,
        )
    except ThreadGoalStoreError:
        # A Goal ledger is auxiliary to the Turn facts; an unreadable one
        # must not hide how the Session's Turns ended.
        return None
    return {
        "id": record.goal.id,
        "status": record.goal.status.value,
        "objective": record.goal.objective,
        "outcome": (
            goal_outcome_view(record.outcome) if record.outcome is not None else None
        ),
        "reviews": list(reviews),
    }


def _session_mode(session: Session) -> str:
    raw = str((session.metadata or {}).get("mode") or "").strip()
    if raw:
        try:
            return ThreadMode(raw).value
        except ValueError:
            pass
    elif any(task.task_kind == "paper" for task in session.tasks):
        return ThreadMode.PAPER.value
    return ThreadMode.CODE.value


def _duration_seconds(turn: Turn) -> float | None:
    if turn.started_at is None or turn.completed_at is None:
        return None
    return round((turn.completed_at - turn.started_at).total_seconds(), 1)


def _tool_views(items: list[Item]) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = []
    for item in items:
        if item.kind not in _TOOL_ITEM_KINDS:
            continue
        payload = item.payload or {}
        is_error = payload.get("isError")
        tools.append(
            {
                "kind": item.kind.value,
                "callId": payload.get("callId"),
                "name": payload.get("name") or item.summary,
                "status": item.status.value,
                "isError": is_error if isinstance(is_error, bool) else None,
                "detail": payload.get("detail"),
                "resultPreview": payload.get("resultPreview"),
            }
        )
    return tools


def _tool_counts(tools: list[dict[str, Any]]) -> dict[str, int]:
    def count(*statuses: str) -> int:
        return sum(1 for tool in tools if tool["status"] in statuses)

    return {
        "tools": len(tools),
        "completed": count(ItemStatus.COMPLETED.value),
        "failed": count(ItemStatus.FAILED.value),
        "denied": count(ItemStatus.DECLINED.value),
        "inProgress": count(ItemStatus.PENDING.value, ItemStatus.IN_PROGRESS.value),
    }


def _answer_text(items: list[Item]) -> str | None:
    fallback: str | None = None
    final: str | None = None
    for item in items:
        if item.kind is not ItemKind.ASSISTANT_MESSAGE:
            continue
        if item.status is not ItemStatus.COMPLETED:
            continue
        text = item.payload.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        fallback = text
        if item.payload.get("phase") == "final_answer":
            final = text
    return final if final is not None else fallback


def _turn_report(
    turn: Turn,
    items: list[Item],
    goal: dict[str, Any] | None,
) -> dict[str, Any]:
    tools = _tool_views(items)
    errors = [
        {
            "severity": (
                "warning" if item.payload.get("severity") == "warning" else "error"
            ),
            "code": item.payload.get("code"),
            "message": item.payload.get("message") or item.summary,
        }
        for item in items
        if item.kind is ItemKind.ERROR
    ]
    return {
        "id": turn.id,
        "ordinal": turn.ordinal,
        "prompt": turn.prompt,
        "status": turn.status.value,
        "stopReason": turn.stop_reason,
        "errorCode": turn.error_code,
        "errorMessage": turn.error_message,
        "goalId": turn.goal_id,
        "startedAt": timestamp(turn.started_at),
        "completedAt": timestamp(turn.completed_at),
        "durationSeconds": _duration_seconds(turn),
        "counts": _tool_counts(tools),
        "tools": tools,
        "answer": _answer_text(items),
        "errors": errors,
        "goal": goal if goal is not None and turn.goal_id == goal["id"] else None,
    }


def _session_report(
    store: SessionStore,
    session: Session,
) -> tuple[dict[str, Any], bool]:
    session_id = session.session_id
    metadata = session.metadata or {}
    recorded, turns, items_by_turn = _recorded_state(session_id)
    goal = (
        _goal_report(store, session_id)
        if any(turn.goal_id is not None for turn in turns)
        else None
    )
    report = {
        "sessionId": session_id,
        "title": session.title.strip() or f"Session {session_id}",
        "model": str(metadata.get("model") or "").strip() or None,
        "mode": _session_mode(session),
        "workspace": str(metadata.get("workspace") or "").strip() or None,
        "turns": [
            _turn_report(turn, items_by_turn.get(turn.id, []), goal) for turn in turns
        ],
    }
    return report, recorded


def _review_detail(review: dict[str, Any]) -> str:
    for check in review.get("checks") or ():
        if not isinstance(check, dict):
            continue
        exit_code = check.get("exitCode")
        problem = str(check.get("problem") or "").strip()
        if not problem and (exit_code is None or exit_code == 0):
            continue
        command = " ".join(str(part) for part in check.get("command") or ())
        reason = problem or f"exit {exit_code}"
        detail = f"check `{_one_line(command, 60)}` {reason}" if command else reason
        return _one_line(detail, 140)
    text = str(review.get("summary") or review.get("justification") or "").strip()
    return _one_line(text, 120) if text else ""


def _format_goal(goal: dict[str, Any]) -> str:
    line = f"  goal    {goal['id']}  {goal['status']}"
    reviews = goal.get("reviews") or []
    if not reviews:
        return line
    latest = reviews[-1]
    line += (
        f"   last review: {latest.get('result') or 'unknown'}"
        f" ({latest.get('stage') or 'unknown'})"
    )
    detail = _review_detail(latest)
    if detail:
        line += f" — {detail}"
    return line


def _format_turn(turn: dict[str, Any]) -> list[str]:
    head = [f"Turn {turn['ordinal']}", turn["status"]]
    if turn["durationSeconds"] is not None:
        head.append(f"{turn['durationSeconds']:.1f}s")
    if turn["stopReason"]:
        head.append(f"stop={turn['stopReason']}")
    lines = ["  ".join(head)]
    if turn["errorCode"] or turn["errorMessage"]:
        code = turn["errorCode"]
        message = _one_line(turn["errorMessage"], 200) if turn["errorMessage"] else ""
        detail = f"{code}: {message}" if code and message else (code or message)
        lines.append(f"  error   {detail}")
    tools = turn["tools"]
    if tools:
        counts = turn["counts"]
        summary = (
            f"  tools   {counts['tools']} total · {counts['completed']} completed · "
            f"{counts['failed']} failed · {counts['denied']} denied"
        )
        if counts["inProgress"]:
            summary += f" · {counts['inProgress']} in progress"
        lines.append(summary)
        width = max(len(str(tool["name"] or "")) for tool in tools)
        for tool in tools:
            name = str(tool["name"] or "")
            row = f"    {_TOOL_MARKS.get(tool['status'], '…')} {name:<{width}}"
            if tool["detail"]:
                row += f"  {_one_line(tool['detail'], 80)}"
            row += f"  {_TOOL_STATUS_LABELS.get(tool['status'], tool['status'])}"
            lines.append(row)
    if turn["answer"]:
        lines.append(f"  answer  {_one_line(turn['answer'], 100)}")
    for error in turn["errors"]:
        label = "warning" if error["severity"] == "warning" else "error item"
        lines.append(f"  {label:<10}  {_one_line(error['message'], 200)}")
    if turn["goal"] is not None:
        lines.append(_format_goal(turn["goal"]))
    return lines


def _format_report(report: dict[str, Any], *, recorded: bool) -> str:
    lines = [
        f"Session  {report['sessionId']}  —  {report['title']}",
        (
            f"model    {report['model'] or '(not recorded)'} · "
            f"mode {report['mode']} · "
            f"workspace {report['workspace'] or '(not recorded)'}"
        ),
    ]
    turns = report["turns"]
    if not turns:
        lines.extend(["", _NO_TURNS_RECORDED if recorded else _NO_TURN_FACTS])
        return "\n".join(lines)
    for turn in turns:
        lines.append("")
        lines.extend(_format_turn(turn))
    return "\n".join(lines)


def _show(args: argparse.Namespace) -> int:
    root = os.environ.get("DEEPCODE_SESSIONS_DIR")
    store = SessionStore(root) if root else SessionStore()
    try:
        try:
            session = store.get_session(args.session_id)
            if session is None:
                gone = store.is_missing(args.session_id) or store.is_deletion_pending(
                    args.session_id
                )
                if gone:
                    return _show_error(
                        args,
                        args.session_id,
                        "THREAD_NOT_FOUND",
                        f"thread not found: {args.session_id}",
                    )
                return _show_error(
                    args,
                    args.session_id,
                    "THREAD_UNREADABLE",
                    "This Session's file is on disk but can't be read right now "
                    "(it may be locked, still syncing, or damaged). "
                    "Nothing was deleted.",
                    {"threadId": args.session_id},
                )
        except ValueError:
            return _show_error(
                args,
                args.session_id,
                "INVALID_REQUEST",
                "invalid session id",
            )
        report, recorded = _session_report(store, session)
    finally:
        store.close()
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(_format_report(report, recorded=recorded))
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
    show = commands.add_parser(
        "show",
        help="Show how each Turn of a Session ended and which tool calls failed.",
    )
    show.add_argument("session_id", help="Exact Session id to show.")
    show.add_argument(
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
    if args.command == "show":
        return _show(args)
    parser.error(f"unsupported command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(run())
