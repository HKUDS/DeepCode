"""Tests for the Session failure-to-regression converter."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.session_failure_corpus import (
    Redactor,
    build_trace,
    main,
)

FIXTURES = Path(__file__).parent / "fixtures" / "session_failures"
FAKE_KEY = "sk-" + "test" + "0" * 12
FAKE_PASSWORD = "hunter" + "2"


def _metadata(workspace: Path) -> dict:
    return {
        "_type": "metadata",
        "session_id": "abc12345",
        "title": "A failed run",
        "created_at": "2026-12-05T00:00:00+00:00",
        "metadata": {
            "workspace": str(workspace),
            "model": "deepseek-flash",
            "mode": "code",
            "connection_id": "deepseek",
            "reasoning_effort": "max",
            "context_window": 1_048_576,
        },
    }


def _messages(*, failure: bool = True) -> list[dict]:
    exit_line = "[exit 1]\nValueError: bad input" if failure else "[exit 0]"
    return [
        {
            "_type": "message",
            "role": "user",
            "content": "run it for alice@example.com",
            "metadata": {"turnId": "turn-1"},
        },
        {
            "_type": "message",
            "role": "assistant",
            "content": "running the command",
            "metadata": {
                "turnId": "turn-1",
                "toolCalls": [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {
                            "name": "bash",
                            "arguments": json.dumps(
                                {
                                    "command": (
                                        f"API_{'KEY'}={FAKE_KEY} "
                                        f"cd {Path.home()} && ./run.sh"
                                    )
                                }
                            ),
                        },
                    }
                ],
            },
        },
        {
            "_type": "message",
            "role": "tool",
            "content": f"{exit_line}\nC:\\Users\\alice\\secret.txt",
            "metadata": {
                "turnId": "turn-1",
                "name": "bash",
                "toolCallId": "call-1",
            },
        },
        {
            "_type": "message",
            "role": "assistant",
            "content": "that failed",
            "metadata": {"turnId": "turn-1"},
        },
    ]


def _write_session(path: Path, *, failure: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [_metadata(path.parent), *_messages(failure=failure)]
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    return path


def test_build_trace_keeps_the_failed_turn(tmp_path):
    messages = _messages()
    trace = build_trace(_metadata(tmp_path), messages, include_user_text=True)

    assert trace["schema_version"] == 1
    assert trace["failure"]["tool"] == "bash"
    assert trace["failure"]["signature"] == "exit 1"
    assert [step["role"] for step in trace["steps"]] == [
        "user",
        "assistant",
        "tool",
    ]
    assert trace["context"]["tool_names"] == ["bash"]
    assert len(trace["context"]["fingerprint"]) == 16


def test_build_trace_redacts_secrets_and_paths(tmp_path):
    trace = build_trace(_metadata(tmp_path), _messages(), include_user_text=True)
    serialized = json.dumps(trace)

    assert "sk-" not in serialized
    assert "alice@example.com" not in serialized
    assert str(Path.home()) not in serialized
    assert "C:\\\\Users\\\\alice" not in serialized
    assert trace["redactions"] > 0


def test_build_trace_requires_a_failure(tmp_path):
    with pytest.raises(ValueError, match="no failed tool result"):
        build_trace(_metadata(tmp_path), _messages(failure=False))


def test_redactor_handles_common_shapes():
    redactor = Redactor({})
    text = redactor.text(
        "Authorization: Bearer abcdefghijklmnop\n"
        f"API_{'KEY'}={FAKE_KEY}\n"
        f"https://user:{FAKE_PASSWORD}@example.test/x\n"
        "C:\\Users\\bob\\key.pem\n"
        "/home/bob/.ssh/id_rsa\n"
        "mail bob@example.com"
    )
    assert "abcdefghijklmnop" not in text
    assert FAKE_KEY not in text
    assert FAKE_PASSWORD not in text
    assert "bob" not in text
    assert "bob@example.com" not in text
    assert "<redacted>" in text


def test_redactor_replaces_secret_named_keys():
    redactor = Redactor({})
    assert redactor.value({"token": "abc", "safe": "value"}) == {
        "token": "<redacted>",
        "safe": "value",
    }


def test_redactor_covers_the_shapes_review_named():
    redactor = Redactor({})
    jwt = (
        "eyJhbGciOiJIUzI1NiJ9."
        "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
        "dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    )
    slack = "xox" + "b-" + "1234567890" + "abcdefghij"
    text = redactor.text(
        f"slack {slack}\n"
        f"jwt {jwt}\n"
        "setting password: hunter2\n"
        "cli run.sh --token abcdef123456 --dry-run\n"
        "db postgres://app:s3cretpw@db.internal:5432/app\n"
        "path /srv/acme/private/key.txt\n"
        "win D:\\clients\\acme\\notes.md\n"
        "google AIza" + "b" * 35 + "\n"
    )
    assert slack not in text
    assert jwt not in text
    assert "hunter2" not in text
    assert "abcdef123456" not in text
    assert "s3cretpw" not in text
    assert "/srv/acme" not in text
    assert "D:\\clients" not in text
    assert "AIza" not in text
    assert "--dry-run" in text


def test_redactor_keeps_benign_lookalikes():
    redactor = Redactor({})
    text = redactor.text(
        "npm install react@18.2.0\n"
        "git clone git@github.com:raymondginger2018-sudo/DeepCode.git\n"
        "TOKEN_BUDGET=4096\n"
        "MAX_TOKENS=2048\n"
    )
    assert text == (
        "npm install react@18.2.0\n"
        "git clone git@github.com:raymondginger2018-sudo/DeepCode.git\n"
        "TOKEN_BUDGET=4096\n"
        "MAX_TOKENS=2048\n"
    )


def test_main_default_out_is_outside_the_repository(tmp_path, monkeypatch):
    home = tmp_path / "deepcode-home"
    monkeypatch.setenv("DEEPCODE_HOME", str(home))
    monkeypatch.chdir(tmp_path)
    session = _write_session(tmp_path / "src" / "abc12345" / "session.jsonl")

    assert main(["--session", str(session)]) == 0
    assert (home / "session_failures" / "abc12345.json").is_file()
    assert not (tmp_path / "tests").exists()


def test_main_warns_when_out_is_inside_a_git_repository(tmp_path, capsys):
    session = _write_session(tmp_path / "abc12345" / "session.jsonl")
    out = tmp_path / "repo" / "tests" / "fixtures"
    (tmp_path / "repo" / ".git").mkdir(parents=True)

    assert main(["--session", str(session), "--out", str(out)]) == 0
    assert "inside a git repository" in capsys.readouterr().err


def test_readme_states_what_replay_does_not_carry(tmp_path):
    session = _write_session(tmp_path / "abc12345" / "session.jsonl")
    out = tmp_path / "fixtures"
    assert main(["--session", str(session), "--out", str(out)]) == 0
    readme = (out / "abc12345.md").read_text(encoding="utf-8")
    assert "does not carry" in readme
    assert "<workspace>" in readme
    assert "outside the repository" in readme


def test_main_writes_json_and_readme(tmp_path, capsys):
    session = _write_session(tmp_path / "abc12345" / "session.jsonl")
    out = tmp_path / "fixtures"

    assert main(["--session", str(session), "--out", str(out)]) == 0
    json_path = out / "abc12345.json"
    readme_path = out / "abc12345.md"
    assert json_path.is_file()
    assert readme_path.is_file()
    trace = json.loads(json_path.read_text(encoding="utf-8"))
    assert trace["failure"]["signature"] == "exit 1"
    assert "Session failure fixture" in readme_path.read_text(encoding="utf-8")
    assert "Review before committing" in readme_path.read_text(encoding="utf-8")
    assert "wrote" in capsys.readouterr().out


def test_main_refuses_to_overwrite_without_force(tmp_path, capsys):
    session = _write_session(tmp_path / "abc12345" / "session.jsonl")
    out = tmp_path / "fixtures"
    assert main(["--session", str(session), "--out", str(out)]) == 0

    assert main(["--session", str(session), "--out", str(out)]) == 2
    assert "already exists" in capsys.readouterr().err
    assert main(["--session", str(session), "--out", str(out), "--force"]) == 0


def test_main_json_prints_without_writing(tmp_path, capsys):
    session = _write_session(tmp_path / "abc12345" / "session.jsonl")
    out = tmp_path / "fixtures"

    assert main(["--session", str(session), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["failure"]["tool"] == "bash"
    assert not out.exists()


def test_committed_fixtures_are_clean():
    for path in sorted(FIXTURES.glob("*.json")):
        trace = json.loads(path.read_text(encoding="utf-8"))
        serialized = json.dumps(trace)
        assert trace["schema_version"] == 1
        assert trace["failure"]["signature"]
        assert trace["steps"]
        assert "sk-" not in serialized
        assert "alice@example.com" not in serialized
        assert "C:\\\\Users\\\\" not in serialized
        assert "/home/" not in serialized
        assert str(Path.home()) not in serialized
