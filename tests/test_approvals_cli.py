"""Tests for the approvals CLI over the durable approval service."""

from __future__ import annotations

import json
from pathlib import Path

from cli import approvals_cli
from core.application import DeepCodeApplication
from core.domain import TrustState
from core.domain.turn import TurnStatus
from core.sessions import SessionStore
from tests.application.test_cross_process_approval import (
    _ApprovalFactory,
    _wait_for_status,
)


def _setup(tmp_path: Path, monkeypatch):
    factory = _ApprovalFactory()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    database_path = tmp_path / "state.sqlite3"
    session_root = tmp_path / "sessions"
    owner = DeepCodeApplication.open(
        database_path,
        session_factory=factory,
        session_store=SessionStore(session_root),
        host_surface="approval-owner",
        run_automation_scheduler=False,
    )
    project = owner.projects.add(
        str(workspace),
        trust_state=TrustState.TRUSTED,
    )
    thread = owner.threads.start(project.id, title="Approval CLI")

    def open_cli():
        return DeepCodeApplication.open(
            database_path,
            session_factory=factory,
            session_store=SessionStore(session_root),
            host_surface="approvals_cli",
            run_automation_scheduler=False,
        )

    monkeypatch.setattr(approvals_cli, "_open_application", open_cli)
    return owner, factory, thread.id


def _waiting_approval(owner, thread_id):
    started = owner.turns.start(thread_id, prompt="Request approval")
    waiting = _wait_for_status(owner, started.turn.id, TurnStatus.WAITING_APPROVAL)
    return started.turn.id, waiting.approvals[0]


def test_list_shows_pending_approval(tmp_path, monkeypatch, capsys):
    owner, _factory, thread_id = _setup(tmp_path, monkeypatch)
    try:
        _turn_id, approval = _waiting_approval(owner, thread_id)

        assert approvals_cli.run(["list", "--json"]) == 0

        payload = json.loads(capsys.readouterr().out)
        assert payload["count"] == 1
        assert payload["pending"][0]["id"] == approval.id
        assert payload["pending"][0]["request"]["toolName"] == "write"
    finally:
        owner.close()


def test_list_human_output_contains_tool_and_reason(tmp_path, monkeypatch, capsys):
    owner, _factory, thread_id = _setup(tmp_path, monkeypatch)
    try:
        _turn_id, approval = _waiting_approval(owner, thread_id)

        assert approvals_cli.run(["list"]) == 0

        output = capsys.readouterr().out
        assert approval.id in output
        assert "write" in output
        assert "mutating tool" in output
    finally:
        owner.close()


def test_approve_completes_the_waiting_turn(tmp_path, monkeypatch, capsys):
    owner, factory, thread_id = _setup(tmp_path, monkeypatch)
    try:
        turn_id, approval = _waiting_approval(owner, thread_id)

        assert approvals_cli.run(["approve", approval.id, "--json"]) == 0

        payload = json.loads(capsys.readouterr().out)
        assert payload["approval"]["status"] == "approved_once"
        _wait_for_status(owner, turn_id, TurnStatus.COMPLETED)
        assert factory.decisions == [True]
    finally:
        owner.close()


def test_deny_completes_the_waiting_turn(tmp_path, monkeypatch, capsys):
    owner, factory, thread_id = _setup(tmp_path, monkeypatch)
    try:
        turn_id, approval = _waiting_approval(owner, thread_id)

        assert approvals_cli.run(["deny", approval.id, "--json"]) == 0

        payload = json.loads(capsys.readouterr().out)
        assert payload["approval"]["status"] == "denied"
        _wait_for_status(owner, turn_id, TurnStatus.COMPLETED)
        assert factory.decisions == [False]
    finally:
        owner.close()


def test_unknown_approval_returns_a_typed_error(tmp_path, monkeypatch, capsys):
    owner, _factory, _thread_id = _setup(tmp_path, monkeypatch)
    try:
        assert approvals_cli.run(["approve", "apr_missing", "--json"]) == 1

        payload = json.loads(capsys.readouterr().out)
        assert payload["ok"] is False
        assert payload["error"]["type"]
        assert "apr_missing" in payload["error"]["message"]
    finally:
        owner.close()


def test_schema_exposes_approval_commands():
    from cli.agent_contract import build_schema

    subcommands = build_schema("approvals")["parser"]["subcommands"]
    assert set(subcommands) == {"list", "approve", "deny"}
    assert any(
        "--session" in option["flags"] for option in subcommands["approve"]["options"]
    )


def test_startup_failure_keeps_json_contract(monkeypatch, capsys):
    def unavailable():
        raise OSError("storage unavailable")

    monkeypatch.setattr(approvals_cli, "_open_application", unavailable)
    assert approvals_cli.run(["list", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["type"] == "INTERNAL_ERROR"
