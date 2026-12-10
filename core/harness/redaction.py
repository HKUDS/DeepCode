"""Last-hop redaction of live credentials from outbound model requests.

Why this exists. The harness holds real provider credentials, and tool output
regularly contains more of them: an ``env`` dump, a ``cat .env``, a config file
read, a stack trace with a token in it. Every one of those lands in the
transcript, and the transcript is what we send back to the model on the next
turn. Anything that sits between us and the provider — a relay, an aggregator,
an OpenAI-compatible gateway — terminates TLS and reads that request body in
plaintext.

That path is *passive*: the relay does not have to modify a single byte of the
response, and response signing would not help, because the credential is
already exposed on the request side. The only mitigation that actually works is
to not send the credential in the first place.

Where this runs. At the request-building choke point, on the copy that is about
to go over the wire — never on the stored transcript. Redacting the local
session would destroy the user's own data and make debugging impossible; the
goal is narrower, which is that the secret does not leave the machine.

What this is not. It is not a detection system and it makes no attempt to be
complete. There is no way to enumerate every credential format, so this is a
fixed rule set over the shapes that matter, and an operator who needs certainty
should use short-lived scoped credentials instead (a token that expires in
minutes is not worth stealing, and no redaction rule is required to make that
true).

Waivable with ``DEEPCODE_REDACT_OUTBOUND=0`` for the case where the model
genuinely needs to see a credential to do its job.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from typing import Any

__all__ = [
    "REDACT_ENV_VAR",
    "RedactionHit",
    "is_enabled",
    "redact_messages",
    "redact_text",
]

REDACT_ENV_VAR = "DEEPCODE_REDACT_OUTBOUND"

# Ordered most-specific first: a JWT is also a long opaque token, and a
# provider key with a known prefix should be named by its real rule rather than
# by the generic one.
_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b")),
    ("openai-key", re.compile(r"\bsk-(?!ant-)[A-Za-z0-9_\-]{20,}\b")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("gitlab-token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b")),
    ("nvidia-key", re.compile(r"\bnvapi-[A-Za-z0-9_\-]{20,}\b")),
    ("ethereum-private-key", re.compile(r"\b0x[a-fA-F0-9]{64}\b")),
    ("pem-private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "jwt",
        re.compile(
            r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b"
        ),
    ),
    (
        "bearer-token",
        re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]{20,}=*", re.IGNORECASE),
    ),
    # Last resort: a credential-shaped *assignment*, which is the shape an
    # `env` dump or a .env read produces. Deliberately last so a value with a
    # known prefix is reported under its own rule.
    #
    # Two shapes, kept separate on purpose: an IGNORECASE "contains a
    # credential word" rule also matches `firstToken` (first + Token) and
    # `maxTokens`, which are ordinary code. The ENV rule stays case-sensitive
    # so only shouty names match; the camel rule requires the credential word
    # to come first; the snake rule requires it to be its own segment.
    (
        "credential-assignment-env",
        re.compile(
            r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9]*(?:[_.][A-Z0-9]+)*"
            r"(?:APIKEY|API_KEY|ACCESS_KEY|SECRET|PASSWORD|PASSWD|TOKEN|"
            r"CREDENTIAL)[A-Z0-9_.]*)"
            r"([\"']?\s*[:=]\s*[\"']?)(?!\[\[REDACTED:)"
            r"([A-Za-z0-9_\-+/=]{12,})([\"']?)"
        ),
    ),
    (
        "credential-assignment",
        re.compile(
            r"(?<![A-Za-z0-9_])((?:"
            r"(?:APIKEY|API_?KEY|ACCESS_?KEY|SECRET|PASSWORD|PASSWD|TOKEN|"
            r"CREDENTIAL)(?![A-Za-z])[A-Za-z0-9_]*"
            r"|[a-z][a-z0-9]*(?:[._][a-z0-9]+)*[._](?:api_?key|access_?key|"
            r"secret|password|passwd|token|credential)[a-z0-9_]*)"
            r")([\"']?\s*[:=]\s*[\"']?)(?!\[\[REDACTED:)"
            r"([A-Za-z0-9_\-+/=]{12,})([\"']?)",
            re.IGNORECASE,
        ),
    ),
)

_MAX_DEPTH = 24


@dataclass(frozen=True)
class RedactionHit:
    """One rule firing, at one location. Never carries the value itself."""

    rule: str
    location: str


def is_enabled() -> bool:
    """Whether outbound redaction is on. On unless explicitly disabled."""

    return os.environ.get(REDACT_ENV_VAR, "").strip().lower() not in {
        "0",
        "false",
        "off",
        "no",
    }


def _marker(rule: str, value: str) -> str:
    """A stable, irreversible stand-in for a redacted value.

    The digest keeps the placeholder *correlatable* — the same secret yields
    the same marker across turns, so a conversation stays coherent and an
    operator can tell "this is all one credential" without being handed the
    credential. It is a plain sha256 prefix, not a keyed hash, which is fine:
    the input is already high-entropy, and the marker is never used as a
    security boundary.
    """

    digest = hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:8]
    # Deliberately ASCII. This string ends up in request bodies, log files, and
    # Windows consoles running a legacy code page, and a redaction marker that
    # itself raises UnicodeEncodeError would be an unusually annoying bug.
    return f"[[REDACTED:{rule}:{digest}]]"


def _redact_assignment(match: re.Match[str]) -> str:
    """Keep the variable *name*, its separator, and any surrounding quotes.

    Keeping the name is the difference between a debuggable turn and an
    unreadable one: the model still learns that a variable exists and is
    called ``GITHUB_PERSONAL_ACCESS_TOKEN``, which is usually all it needed.

    The separator and the closing quote are re-emitted verbatim so a JSON or
    YAML fragment containing the secret stays parseable: a rule that turned
    ``{"api_key": "…"}`` into ``{"api_key: …"}`` would be a redaction that
    corrupts the very payload it was protecting.

    The negative lookahead in the pattern keeps this rule from re-wrapping a
    marker an earlier rule already wrote — otherwise the most specific rule's
    attribution would be lost behind the generic one.
    """

    return (
        f"{match.group(1)}{match.group(2)}"
        f"{_marker('credential-assignment', match.group(3))}{match.group(4)}"
    )


def redact_text(
    text: str,
    *,
    location: str = "",
) -> tuple[str, list[RedactionHit]]:
    """Redact every recognised credential shape in ``text``.

    Returns the rewritten text and the hits. When nothing matches the original
    object is returned untouched, so the common case costs one pass and no
    allocation.
    """

    if not text:
        return text, []

    hits: list[RedactionHit] = []
    result = text
    for rule, pattern in _RULES:
        if rule == "credential-assignment":
            rewritten, count = pattern.subn(_redact_assignment, result)
        else:
            rewritten, count = pattern.subn(
                lambda match, _rule=rule: _marker(_rule, match.group(0)),
                result,
            )
        if count:
            hits.append(RedactionHit(rule=rule, location=location))
            result = rewritten
    return result, hits


def _redact_value(
    value: Any,
    location: str,
    hits: list[RedactionHit],
    depth: int = 0,
) -> Any:
    if depth > _MAX_DEPTH:
        return value
    if isinstance(value, str):
        redacted, found = redact_text(value, location=location)
        hits.extend(found)
        return redacted
    if isinstance(value, dict):
        return {
            key: _redact_value(item, f"{location}.{key}", hits, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _redact_value(item, f"{location}[{index}]", hits, depth + 1)
            for index, item in enumerate(value)
        ]
    if isinstance(value, tuple):
        return tuple(
            _redact_value(item, f"{location}[{index}]", hits, depth + 1)
            for index, item in enumerate(value)
        )
    return value


def redact_messages(
    messages: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[RedactionHit]]:
    """Redact credentials from a message list about to be sent.

    Always returns **new** containers, never mutating the input: the caller's
    list is the session transcript, and the transcript must keep the real
    values. Copy-on-write would be cheaper, but a partially-shared structure
    that sometimes aliases the transcript is exactly the kind of thing that
    turns into a data-loss bug later.
    """

    if not is_enabled() or not messages:
        return messages, []

    hits: list[RedactionHit] = []
    redacted = _redact_value(messages, "messages", hits)
    return redacted, hits
