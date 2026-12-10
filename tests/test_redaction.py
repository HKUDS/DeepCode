"""Outbound credential redaction: recognised shapes never leave the process.

No rule set can enumerate every credential format, so this is not a detector
and not a boundary. It exists so the shapes we *can* recognise do not travel
inside a model request, where an intermediary reads the body in plaintext.

The tests guard four things:

* the named shapes are redacted, including inside nested message structures;
* ordinary text is left alone (a redactor that mangles normal code gets
  switched off, and a switched-off redactor protects nothing);
* the surrounding payload stays valid JSON;
* log previews are redacted *before* truncation.
"""

from __future__ import annotations

import json

import pytest

from core.harness.redaction import (
    REDACT_ENV_VAR,
    is_enabled,
    redact_messages,
    redact_text,
)
from core.observability.bus import _redacted_preview


def _openai() -> str:
    return "sk-" + "A" * 32


def _anthropic() -> str:
    return "sk-ant-api03-" + "B" * 32


def _github() -> str:
    return "ghp_" + "C" * 36


def _aws() -> str:
    return "AKIA" + "D" * 16


def _nvidia() -> str:
    return "nvapi-" + "E" * 32


@pytest.mark.parametrize(
    ("build", "rule"),
    [
        (_openai, "openai-key"),
        (_anthropic, "anthropic-key"),
        (_github, "github-token"),
        (_aws, "aws-access-key"),
        (_nvidia, "nvidia-key"),
    ],
)
def test_named_shapes_are_redacted(build, rule):
    value = build()

    text, hits = redact_text(f"key={value}")

    assert value not in text
    assert f"[[REDACTED:{rule}:" in text
    assert any(hit.rule == rule for hit in hits)


def test_bearer_and_credential_assignment_shapes():
    bearer = "Bearer " + "f" * 32
    text, hits = redact_text(f"Authorization: {bearer}")
    assert "f" * 32 not in text
    assert any(hit.rule == "bearer-token" for hit in hits)

    secret = "s3cr3t-value-12345"
    text, hits = redact_text(f"MY_SERVICE_PASSWORD={secret}")
    assert secret not in text
    assert "MY_SERVICE_PASSWORD" in text, "the variable name stays debuggable"
    assert any(hit.rule == "credential-assignment" for hit in hits)


def test_ordinary_text_is_untouched():
    sample = "def f(x):\n    return x + 1  # a normal comment\n"

    text, hits = redact_text(sample)

    assert text == sample
    assert hits == []


def test_redaction_keeps_json_parseable():
    payload = json.dumps({"api_key": _github(), "note": "keep me"})

    redacted, _hits = redact_text(payload)

    parsed = json.loads(redacted)
    assert parsed["note"] == "keep me"
    assert parsed["api_key"] != _github()


def test_nested_messages_are_walked_and_input_is_not_mutated():
    secret = _github()
    messages = [
        {"role": "user", "content": f"token {secret}"},
        {
            "role": "tool",
            "content": [{"type": "text", "text": f"again {secret}"}],
        },
    ]
    original = json.loads(json.dumps(messages))

    redacted, hits = redact_messages(messages)

    assert secret not in json.dumps(redacted)
    assert messages == original, "the stored transcript must not be rewritten"
    assert len(hits) == 2


def test_enabled_by_default_and_can_be_disabled(monkeypatch):
    monkeypatch.delenv(REDACT_ENV_VAR, raising=False)
    assert is_enabled() is True

    for value in ("0", "false", "off", "no"):
        monkeypatch.setenv(REDACT_ENV_VAR, value)
        assert is_enabled() is False


def test_log_preview_redacts_before_truncating():
    secret = _github()
    text = f"prefix {secret} suffix"

    preview = _redacted_preview(text, 200)

    assert preview is not None
    assert secret not in preview
    assert "[[REDACTED:github-token:" in preview


def test_log_preview_can_be_disabled_independently(monkeypatch):
    monkeypatch.setenv("DEEPCODE_REDACT_LOGS", "0")
    secret = _github()

    preview = _redacted_preview(secret, 200)

    assert preview == secret


def test_provider_sanitizing_redacts_the_wire_copy():
    from core.providers.openai_compat import OpenAICompatProvider

    provider = OpenAICompatProvider(
        api_key="test",
        api_base="https://gateway.example/v1",
        default_model="plain",
        protocol="openai_chat",
    )
    secret = _github()
    try:
        sanitized = provider._sanitize_messages(
            [{"role": "user", "content": f"token {secret}"}]
        )
        assert secret not in json.dumps(sanitized)
        assert "[[REDACTED:github-token:" in json.dumps(sanitized)
    finally:
        import asyncio

        asyncio.run(provider._client.close())
