"""Per-session secret placeholders for model-visible tool results.

Why this exists. Outbound redaction (``core/harness/redaction.py``) rewrites the
copy of a request *just before* it leaves the machine, so a credential that a
tool printed never reaches the provider. But the same value still lands in the
stored transcript, in spilled tool-result files, and in the UI. A session that
is later exported, pasted into an issue, or handed to a support bundle carries
the secret with it.

This layer takes the other half: a credential-shaped value found in a tool
result is replaced by a stable ``__SECRET_n__`` marker **before** the result is
persisted or becomes a model message. The marker is remembered for the session,
and tool arguments are restored just before execution — so the model can still
say "write this marker to the file" and the tool receives the real value,
without the model ever seeing it.

Deliberate limits:

* This is not a boundary. A model that is told to put a marker in a URL can
  still cause an outbound request; restore-at-execution is exactly the path that
  makes that possible (Rig accepts the same tradeoff and adds shell-shape
  refusals we have not built). Treat it as "keep secrets out of transcripts and
  prompts", not "prevent exfiltration".
* Only ``redaction._RULES`` shapes are recognised; nothing enumerates every
  credential format.
* Off unless ``DEEPCODE_SECRET_PLACEHOLDERS=1``. Turning it on changes what the
  model reads, so it is a ready position, not a silent default.
"""

from __future__ import annotations

import os
import re
from typing import Any

MARKER_PREFIX = "__SECRET_"
MARKER_SUFFIX = "__"
_ENV_VAR = "DEEPCODE_SECRET_PLACEHOLDERS"


def _marker_pattern() -> re.Pattern[str]:
    return re.compile(re.escape(MARKER_PREFIX) + r"(\d+)" + re.escape(MARKER_SUFFIX))


_PLACEHOLDER_PATTERN = _marker_pattern()


def is_enabled() -> bool:
    """Whether tool results are rewritten to markers in this process."""
    return os.environ.get(_ENV_VAR, "").strip().lower() in {"1", "true", "on", "yes"}


class SecretPlaceholderRegistry:
    """Maps distinct credential values to stable markers and back.

    One registry per runner (session). Markers are assigned in first-seen order
    and never reused, so a conversation stays coherent: ``__SECRET_1__`` is the
    same credential across turns, and a second credential is a second marker.
    """

    def __init__(self) -> None:
        self._by_value: dict[str, str] = {}
        self._by_marker: dict[str, str] = {}

    def __len__(self) -> int:
        return len(self._by_value)

    def marker_for(self, value: str) -> str:
        existing = self._by_value.get(value)
        if existing is not None:
            return existing
        label = f"{MARKER_PREFIX}{len(self._by_value) + 1}{MARKER_SUFFIX}"
        self._by_value[value] = label
        self._by_marker[label] = value
        return label

    def redact(self, text: str) -> str:
        """Replace every recognised credential with its session marker."""
        if not text:
            return text
        from core.harness.redaction import _RULES  # same package, one rule set

        replacements: list[tuple[str, str]] = []
        for rule, pattern in _RULES:
            for match in pattern.finditer(text):
                value = (
                    match.group(3)
                    if rule == "credential-assignment"
                    else match.group(0)
                )
                if not value or len(value) < 8:
                    continue
                replacements.append((value, self.marker_for(value)))
        if not replacements:
            return text
        # Longest first: a short credential that is a substring of a longer one
        # must not split the longer match.
        for value, label in sorted(replacements, key=lambda item: -len(item[0])):
            text = text.replace(value, label)
        return text

    def restore(self, text: str) -> str:
        """Put the real values back, for tool arguments at execution time."""
        if not text or not self._by_marker:
            return text
        return _PLACEHOLDER_PATTERN.sub(
            lambda match: self._by_marker.get(match.group(0), match.group(0)),
            text,
        )

    def restore_arguments(self, value: Any) -> Any:
        """Restore markers in a JSON-like argument tree (string leaves only)."""
        if not self._by_marker:
            return value
        if isinstance(value, str):
            return self.restore(value)
        if isinstance(value, list):
            return [self.restore_arguments(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.restore_arguments(item) for item in value)
        if isinstance(value, dict):
            return {key: self.restore_arguments(item) for key, item in value.items()}
        return value


__all__ = [
    "MARKER_PREFIX",
    "MARKER_SUFFIX",
    "SecretPlaceholderRegistry",
    "is_enabled",
]
