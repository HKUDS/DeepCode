"""Secret placeholders: tool results carry markers, tools receive real values.

Anchors the second half of the 2026-12-02 boundary-redaction landing. The
outbound request copy was already redacted; this layer keeps the same
credentials out of the stored transcript, spilled tool-result files and later
prompts, then restores them only at tool execution.

Hermetic: a temporary workspace, a stub provider, and values built at runtime so
the test itself never contains a credential-shaped literal.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from core.agent_runtime.runner import AgentRunner
from core.secret_placeholders import (
    SecretPlaceholderRegistry,
    is_enabled,
)


def _secret() -> str:
    return "ghp_" + "A" * 36


def test_markers_are_stable_and_round_trip() -> None:
    registry = SecretPlaceholderRegistry()
    secret = _secret()
    text = f"TOKEN={secret}"

    first = registry.redact(text)
    second = registry.redact(f"again TOKEN={secret}")

    assert secret not in first
    assert "__SECRET_1__" in first
    assert "__SECRET_1__" in second, "the same value keeps one marker"
    assert registry.restore(first) == text
    assert len(registry) == 1


def test_two_credentials_get_distinct_markers() -> None:
    registry = SecretPlaceholderRegistry()
    alpha = "ghp_" + "A" * 36
    beta = "ghp_" + "B" * 36
    out = registry.redact(f"{alpha} {beta}")

    assert "__SECRET_1__" in out and "__SECRET_2__" in out
    assert alpha not in out and beta not in out
    assert registry.restore(out) == f"{alpha} {beta}"


def test_restore_arguments_walks_the_tree() -> None:
    registry = SecretPlaceholderRegistry()
    secret = _secret()
    out = registry.redact(f"x={secret}")

    restored = registry.restore_arguments(
        {"cmd": out, "nested": [out, 3], "flag": True}
    )

    assert restored["cmd"] == f"x={secret}"
    assert restored["nested"] == [f"x={secret}", 3]
    assert restored["flag"] is True


def test_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEPCODE_SECRET_PLACEHOLDERS", raising=False)
    assert is_enabled() is False


def test_runner_redacts_model_visible_result_when_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPCODE_SECRET_PLACEHOLDERS", "1")
    runner = AgentRunner(provider=object())  # type: ignore[arg-type]
    spec = SimpleNamespace(
        workspace=str(tmp_path),
        session_key="test",
        max_tool_result_chars=10_000,
    )
    secret = _secret()

    content = runner._normalize_tool_result(spec, "call_1", "bash", f"TOKEN={secret}")

    assert secret not in content
    assert "__SECRET_1__" in content
    # The registry still knows the real value, so tool execution can restore it.
    assert runner._ph.restore(content) == f"TOKEN={secret}"


def test_runner_leaves_result_untouched_when_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEEPCODE_SECRET_PLACEHOLDERS", raising=False)
    runner = AgentRunner(provider=object())  # type: ignore[arg-type]
    spec = SimpleNamespace(
        workspace=str(tmp_path),
        session_key="test",
        max_tool_result_chars=10_000,
    )
    secret = _secret()

    content = runner._normalize_tool_result(spec, "call_1", "bash", f"TOKEN={secret}")

    assert secret in content
