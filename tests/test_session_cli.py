from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cli.session_cli import run
from core.application import DeepCodeApplication
from core.domain.item import Item, ItemKind, ItemStatus
from core.domain.thread_goal import ThreadGoal
from core.domain.turn import Turn, TurnStatus
from core.persistence.database import Database
from core.persistence.execution_repository import ItemRepository, TurnRepository
from core.sessions import SessionStore
from core.sessions.thread_goal_store import ThreadGoalStore


def _seed(
    tmp_path: Path,
    monkeypatch,
    *,
    title: str = "CLI deletion",
    model: str | None = None,
) -> tuple[SessionStore, str]:
    home = tmp_path / "home"
    sessions = tmp_path / "sessions"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.setenv("DEEPCODE_SESSIONS_DIR", str(sessions))
    store = SessionStore(sessions)
    application = DeepCodeApplication.open(session_store=store)
    try:
        project = application.projects.add(str(workspace))
        thread = application.threads.start(
            project.id,
            title=title,
            model=model,
        )
        store.append_message(thread.id, "user", "temporary")
        return store, thread.id
    finally:
        application.close()


def test_session_delete_cli_uses_shared_application_service(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    store, session_id = _seed(tmp_path, monkeypatch)

    assert run(["delete", session_id, "--yes", "--json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "deleted": True,
        "sessionId": session_id,
        "cleanupPending": False,
    }
    assert store.get_session(session_id) is None


def test_session_delete_cli_reports_cross_process_owner(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    store, session_id = _seed(tmp_path, monkeypatch)
    activity = store.acquire_activity_lease(session_id)
    assert activity is not None
    try:
        assert run(["delete", session_id, "--yes", "--json"]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["deleted"] is False
        assert payload["error"]["code"] == "CONFLICT"
        assert payload["error"]["details"]["blockers"][0]["code"] == "SESSION_IN_USE"
    finally:
        activity.close()


def test_session_delete_cli_requires_yes_when_piped(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    _store, session_id = _seed(tmp_path, monkeypatch)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)

    assert run(["delete", session_id]) == 2
    assert "requires --yes" in capsys.readouterr().err


def test_session_search_cli_prints_json(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    _store, session_id = _seed(tmp_path, monkeypatch)

    assert run(["search", "temporary", "--json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["query"] == "temporary"
    assert [hit["session_id"] for hit in payload["results"]] == [session_id]
    assert payload["results"][0]["snippet"]


def test_session_search_cli_prints_text(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    _store, session_id = _seed(tmp_path, monkeypatch)

    assert run(["search", "temporary"]) == 0

    output = capsys.readouterr().out
    assert session_id in output
    assert "temporary" in output


def test_session_search_cli_reports_no_matches(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    _seed(tmp_path, monkeypatch)

    assert run(["search", "does-not-exist", "--json"]) == 0

    assert json.loads(capsys.readouterr().out)["results"] == []


_SHOW_MODEL = "deepseek-v4-flash"
_SHOW_START = datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC)


def _record_turn(
    session_id: str,
    ordinal: int,
    *,
    status: TurnStatus,
    prompt: str,
    started_at: datetime,
    completed_at: datetime,
    stop_reason: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    goal_id: str | None = None,
) -> Turn:
    turn = Turn(
        thread_id=session_id,
        ordinal=ordinal,
        prompt=prompt,
        status=status,
        stop_reason=stop_reason,
        error_code=error_code,
        error_message=error_message,
        started_at=started_at,
        completed_at=completed_at,
        goal_id=goal_id,
    )
    with Database().transaction() as connection:
        TurnRepository(connection).add(turn)
    return turn


def _record_item(
    session_id: str,
    turn_id: str,
    ordinal: int,
    *,
    kind: ItemKind,
    status: ItemStatus,
    summary: str,
    payload: dict,
) -> None:
    item = Item(
        thread_id=session_id,
        turn_id=turn_id,
        ordinal=ordinal,
        kind=kind,
        status=status,
        summary=summary,
        payload=payload,
    )
    with Database().transaction() as connection:
        ItemRepository(connection).add(item)


def _recorded_session(tmp_path: Path, monkeypatch) -> tuple[str, Turn, Turn]:
    store, session_id = _seed(
        tmp_path, monkeypatch, title="Session show", model=_SHOW_MODEL
    )
    store.close()
    completed_turn = _record_turn(
        session_id,
        1,
        status=TurnStatus.COMPLETED,
        prompt="用 bash 工具执行命令",
        stop_reason="completed",
        started_at=_SHOW_START,
        completed_at=_SHOW_START + timedelta(seconds=38.4),
    )
    _record_item(
        session_id,
        completed_turn.id,
        1,
        kind=ItemKind.USER_MESSAGE,
        status=ItemStatus.COMPLETED,
        summary="用 bash 工具执行命令",
        payload={"text": "用 bash 工具执行命令"},
    )
    _record_item(
        session_id,
        completed_turn.id,
        2,
        kind=ItemKind.COMMAND_EXECUTION,
        status=ItemStatus.COMPLETED,
        summary="echo FULL_ACCESS_WORKS",
        payload={
            "callId": "call_1",
            "name": "bash",
            "detail": "echo FULL_ACCESS_WORKS",
            "isError": False,
            "resultPreview": "FULL_ACCESS_WORKS",
        },
    )
    _record_item(
        session_id,
        completed_turn.id,
        3,
        kind=ItemKind.ASSISTANT_MESSAGE,
        status=ItemStatus.COMPLETED,
        summary="bash 执行成功。",
        payload={"text": "bash 执行成功。", "phase": "final_answer"},
    )
    failed_start = _SHOW_START + timedelta(minutes=1)
    failed_turn = _record_turn(
        session_id,
        2,
        status=TurnStatus.FAILED,
        prompt="Repair the database",
        stop_reason="error",
        error_code="AGENT_EXECUTION_ERROR",
        error_message="OperationalError: attempt to write a readonly database",
        started_at=failed_start,
        completed_at=failed_start + timedelta(seconds=136.7),
    )
    tools = (
        ("call_2", "glob", ItemKind.TOOL_CALL, ItemStatus.COMPLETED, "*", False),
        (
            "call_3",
            "bash",
            ItemKind.COMMAND_EXECUTION,
            ItemStatus.DECLINED,
            "cd workspace && ls -la",
            True,
        ),
        (
            "call_4",
            "bash",
            ItemKind.COMMAND_EXECUTION,
            ItemStatus.DECLINED,
            "pwd",
            True,
        ),
        (
            "call_5",
            "web_fetch",
            ItemKind.TOOL_CALL,
            ItemStatus.FAILED,
            "https://example.test",
            True,
        ),
    )
    for ordinal, (call_id, name, kind, status, detail, is_error) in enumerate(
        tools,
        start=1,
    ):
        _record_item(
            session_id,
            failed_turn.id,
            ordinal,
            kind=kind,
            status=status,
            summary=detail,
            payload={
                "callId": call_id,
                "name": name,
                "detail": detail,
                "isError": is_error,
                "resultPreview": (
                    "Error: permission denied: user rejected"
                    if status is ItemStatus.DECLINED
                    else "Error: request failed"
                    if status is ItemStatus.FAILED
                    else "package.json"
                ),
            },
        )
    _record_item(
        session_id,
        failed_turn.id,
        5,
        kind=ItemKind.ERROR,
        status=ItemStatus.FAILED,
        summary="OperationalError: attempt to write a readonly database",
        payload={"message": "OperationalError: attempt to write a readonly database"},
    )
    return session_id, completed_turn, failed_turn


def test_session_show_cli_prints_json(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    session_id, completed_turn, failed_turn = _recorded_session(tmp_path, monkeypatch)

    assert run(["show", session_id, "--json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["sessionId"] == session_id
    assert payload["title"] == "Session show"
    assert payload["model"] == _SHOW_MODEL
    assert payload["mode"] == "code"
    assert Path(payload["workspace"]) == (tmp_path / "workspace").resolve()
    assert [turn["id"] for turn in payload["turns"]] == [
        completed_turn.id,
        failed_turn.id,
    ]
    assert payload["turns"][0] == {
        "id": completed_turn.id,
        "ordinal": 1,
        "prompt": "用 bash 工具执行命令",
        "status": "completed",
        "stopReason": "completed",
        "errorCode": None,
        "errorMessage": None,
        "goalId": None,
        "startedAt": "2026-12-19T10:00:00Z",
        "completedAt": "2026-12-19T10:00:38.400000Z",
        "durationSeconds": 38.4,
        "counts": {
            "tools": 1,
            "completed": 1,
            "failed": 0,
            "denied": 0,
            "inProgress": 0,
        },
        "tools": [
            {
                "kind": "command_execution",
                "callId": "call_1",
                "name": "bash",
                "status": "completed",
                "isError": False,
                "detail": "echo FULL_ACCESS_WORKS",
                "resultPreview": "FULL_ACCESS_WORKS",
            }
        ],
        "answer": "bash 执行成功。",
        "errors": [],
        "goal": None,
    }
    failed = payload["turns"][1]
    assert failed["status"] == "failed"
    assert failed["stopReason"] == "error"
    assert failed["errorCode"] == "AGENT_EXECUTION_ERROR"
    assert failed["errorMessage"] == (
        "OperationalError: attempt to write a readonly database"
    )
    assert failed["durationSeconds"] == 136.7
    assert failed["counts"] == {
        "tools": 4,
        "completed": 1,
        "failed": 1,
        "denied": 2,
        "inProgress": 0,
    }
    assert [tool["status"] for tool in failed["tools"]] == [
        "completed",
        "declined",
        "declined",
        "failed",
    ]
    assert failed["tools"][1] == {
        "kind": "command_execution",
        "callId": "call_3",
        "name": "bash",
        "status": "declined",
        "isError": True,
        "detail": "cd workspace && ls -la",
        "resultPreview": "Error: permission denied: user rejected",
    }
    assert failed["answer"] is None
    assert failed["errors"] == [
        {
            "severity": "error",
            "code": None,
            "message": "OperationalError: attempt to write a readonly database",
        }
    ]
    assert failed["goal"] is None


def test_session_show_cli_prints_text(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    session_id, _completed_turn, _failed_turn = _recorded_session(tmp_path, monkeypatch)

    assert run(["show", session_id]) == 0

    output = capsys.readouterr().out
    assert f"Session  {session_id}  —  Session show" in output
    assert f"model    {_SHOW_MODEL} · mode code · workspace " in output
    assert "Turn 1  completed  38.4s  stop=completed" in output
    assert "  tools   1 total · 1 completed · 0 failed · 0 denied" in output
    assert "    ✓ bash  echo FULL_ACCESS_WORKS  completed" in output
    assert "  answer  bash 执行成功。" in output
    assert "Turn 2  failed  136.7s  stop=error" in output
    assert (
        "  error   AGENT_EXECUTION_ERROR: OperationalError: attempt to write a "
        "readonly database"
    ) in output
    assert "  tools   4 total · 1 completed · 1 failed · 2 denied" in output
    assert f"    ✓ {'glob':<9}  *  completed" in output
    assert f"    ✗ {'bash':<9}  cd workspace && ls -la  denied" in output
    assert f"    ✗ {'web_fetch':<9}  https://example.test  failed" in output
    assert (
        "  error item  OperationalError: attempt to write a readonly database"
    ) in output


def test_session_show_cli_reports_unavailable_turn_facts_for_older_sessions(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setenv("DEEPCODE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DEEPCODE_SESSIONS_DIR", str(tmp_path / "sessions"))
    store = SessionStore(tmp_path / "sessions")
    try:
        session = store.create_session(
            title="Older transcript",
            metadata={"workspace": str(tmp_path), "model": _SHOW_MODEL},
        )
    finally:
        store.close()

    assert run(["show", session.session_id, "--json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["sessionId"] == session.session_id
    assert payload["title"] == "Older transcript"
    assert payload["turns"] == []

    assert run(["show", session.session_id]) == 0
    assert "Per-Turn facts are unavailable" in capsys.readouterr().out


def test_session_show_cli_reports_a_session_without_turns(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    store, session_id = _seed(tmp_path, monkeypatch)
    store.close()

    assert run(["show", session_id, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["turns"] == []

    assert run(["show", session_id]) == 0
    assert "No Turns recorded for this Session." in capsys.readouterr().out


def test_session_show_cli_reports_unknown_session(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    store, _session_id = _seed(tmp_path, monkeypatch)
    store.close()

    assert run(["show", "does-not-exist", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["sessionId"] == "does-not-exist"
    assert payload["error"]["code"] == "THREAD_NOT_FOUND"

    assert run(["show", "does-not-exist"]) == 1
    assert "error [THREAD_NOT_FOUND]" in capsys.readouterr().err


def test_session_show_cli_rejects_an_invalid_session_id(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setenv("DEEPCODE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DEEPCODE_SESSIONS_DIR", str(tmp_path / "sessions"))

    assert run(["show", "../escape", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "INVALID_REQUEST"


def test_session_show_cli_reports_a_goal_and_its_latest_review(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    store, session_id = _seed(
        tmp_path, monkeypatch, title="Goal show", model=_SHOW_MODEL
    )
    goal_store = ThreadGoalStore(store)
    goal = goal_store.create(ThreadGoal(thread_id=session_id, objective="Ship the fix"))
    turn = _record_turn(
        session_id,
        1,
        status=TurnStatus.FAILED,
        prompt="work on the goal",
        stop_reason="error",
        error_code="AGENT_EXECUTION_ERROR",
        error_message="goal verification rejected completion",
        started_at=_SHOW_START,
        completed_at=_SHOW_START + timedelta(seconds=12.5),
        goal_id=goal.id,
    )
    review = {
        "goalId": goal.id,
        "turnId": turn.id,
        "recordedAt": "2026-12-19T10:00:20Z",
        "stage": "checks",
        "result": "rejected",
        "faithfulness": "contradicted",
        "justification": "a confirmed check failed",
        "summary": "the confirmed check failed",
        "requirements": [
            {
                "requirement": "tests pass",
                "finding": "contradicted",
                "evidence": "pytest exited 1",
            }
        ],
        "checks": [
            {
                "requirement": "tests pass",
                "command": ["python", "-m", "pytest"],
                "exitCode": 1,
                "problem": "",
                "seconds": 1.5,
                "output": "1 failed",
            }
        ],
        "checked": ["python -m pytest"],
        "tokens": 42,
    }
    goal_store.append_review(session_id, review)
    store.close()

    assert run(["show", session_id, "--json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    rendered_goal = payload["turns"][0]["goal"]
    assert rendered_goal["id"] == goal.id
    assert rendered_goal["status"] == "active"
    assert rendered_goal["objective"] == "Ship the fix"
    assert rendered_goal["outcome"] is None
    assert rendered_goal["reviews"] == [review]

    assert run(["show", session_id]) == 0
    assert (
        f"  goal    {goal.id}  active   last review: rejected (checks) — "
        "check `python -m pytest` exit 1"
    ) in capsys.readouterr().out
