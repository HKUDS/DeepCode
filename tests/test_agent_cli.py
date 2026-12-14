"""Tests for the agent-facing CLI contract: schema, exit codes, doctor."""

from __future__ import annotations

import json

from cli import agent_cli
from cli.agent_contract import build_schema


def _stdout_json(capsys):
    return json.loads(capsys.readouterr().out)


def test_schema_lists_agent_commands(capsys):
    assert agent_cli.run(["schema"]) == 0

    payload = _stdout_json(capsys)
    assert payload["schemaVersion"] == 1
    names = {command["name"] for command in payload["commands"]}
    assert {"exec", "session", "schema", "exit-codes", "doctor"} <= names


def test_schema_single_command_contains_parser(capsys):
    assert agent_cli.run(["schema", "exec"]) == 0

    payload = _stdout_json(capsys)
    assert payload["name"] == "exec"
    flags = {
        flag
        for option in payload["parser"]["options"]
        for flag in option.get("flags", [])
    }
    assert "--json" in flags
    assert "--workspace" in flags


def test_schema_session_exposes_subcommands(capsys):
    assert agent_cli.run(["schema", "session"]) == 0

    payload = _stdout_json(capsys)
    assert {"delete", "search"} <= payload["parser"]["subcommands"].keys()


def test_schema_unknown_command_is_a_typed_error(capsys):
    assert agent_cli.run(["schema", "nope"]) == 2

    payload = json.loads(capsys.readouterr().err)
    assert payload["ok"] is False
    assert payload["error"]["type"] == "usage.unknown_command"
    assert "exec" in payload["error"]["detail"]["available"]


def test_schema_is_json_serializable():
    json.dumps(build_schema())


def test_exit_codes_matrix(capsys):
    assert agent_cli.run(["exit-codes"]) == 0

    payload = _stdout_json(capsys)
    codes = {entry["code"]: entry for entry in payload["codes"]}
    assert {0, 1, 2, 130} <= set(codes)
    for entry in codes.values():
        assert entry["name"]
        assert entry["meaning"]
        assert isinstance(entry["retryable"], bool)


def test_doctor_json_has_a_stable_shape(capsys):
    rc = agent_cli.run(["doctor", "--json"])

    assert rc in (0, 1)
    payload = _stdout_json(capsys)
    assert payload["schemaVersion"] == 1
    assert isinstance(payload["ok"], bool)
    assert payload["version"]
    assert payload["home"]
    names = {check["name"] for check in payload["checks"]}
    assert {"python", "home", "config", "sessions", "sandbox"} <= names


def test_doctor_reports_a_failed_check(monkeypatch, capsys):
    monkeypatch.setattr(
        agent_cli,
        "_checks",
        lambda: [{"name": "x", "status": "fail", "detail": "boom"}],
    )

    assert agent_cli.run(["doctor", "--json"]) == 1
    payload = _stdout_json(capsys)
    assert payload["ok"] is False
    assert payload["checks"] == [{"name": "x", "status": "fail", "detail": "boom"}]


def test_doctor_human_output_on_success(monkeypatch, capsys):
    monkeypatch.setattr(
        agent_cli,
        "_checks",
        lambda: [{"name": "x", "status": "pass", "detail": "fine"}],
    )

    assert agent_cli.run(["doctor"]) == 0
    output = capsys.readouterr().out
    assert "[PASS] x: fine" in output
    assert "OK · deepcode" in output


def test_doctor_reports_session_store_startup_failure(monkeypatch):
    import core.sessions

    def unavailable():
        raise OSError("storage unavailable")

    monkeypatch.setattr(core.sessions, "SessionStore", unavailable)
    assert agent_cli._check_sessions()["status"] == "fail"
