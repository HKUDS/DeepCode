#!/usr/bin/env python3
"""Turn one failed Session transcript into a redacted pytest fixture.

Direction A of issue #310: a failed run should produce a durable regression
case instead of being observed and forgotten. This script is deliberately an
offline converter, not a runtime hook: it reads one ``session.jsonl``, keeps
the turn that first failed, redacts credentials and personal paths, and writes
a small JSON trace plus a README next to it.

The fixture goes to a local folder outside the repository by default, so a
person reads it before anything is committed. The trace contains tool inputs
and error signatures, not a model conversation, so a future test can replay
the calls against the current registry and compare the failure signature.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
MAX_TOOL_CHARS = 2_000
MAX_TEXT_CHARS = 1_200
MAX_SIGNATURE_CHARS = 200

_FAILED_EXIT = re.compile(r"^\[exit\s+(\d+)\]\s*(.*)$", re.DOTALL)
_ERROR_CLASS = re.compile(r"\b([A-Za-z_][A-Za-z0-9_.]*Error)\s*:")
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
    re.DOTALL,
)
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b")
_SLACK_TOKEN = re.compile(
    r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b|\bxapp-\d-[A-Za-z0-9-]{10,}\b"
)
_SLACK_WEBHOOK = re.compile(r"(https://hooks\.slack\.com/services/)[A-Za-z0-9/]+")
_OPENAI_KEY = re.compile(r"\b(?:sk|rk)-[A-Za-z0-9_-]{12,}\b")
_GITHUB_TOKEN = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"
)
_AWS_KEY = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_OTHER_KEYS = re.compile(
    r"\bAIza[0-9A-Za-z_-]{30,}\b"
    r"|\bnpm_[A-Za-z0-9]{20,}\b"
    r"|\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}\b"
    r"|\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}\b"
)
_BEARER = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{10,}")
_AUTH_HEADER = re.compile(
    r"(?i)\b(Authorization\s*:\s*)(?:(?:Bearer|Basic|Token)\s+)?[^\s]+"
)
_URL_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@")
_ENV_SECRET = re.compile(
    r"(?i)\b([A-Za-z0-9_]*(?:API_KEY|APIKEY|ACCESS_KEY|SECRET_KEY|PRIVATE_KEY|"
    r"SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIALS?|AUTH)\s*=\s*)"
    r"(['\"]?)(?!<redacted>)([^\s'\"]+)\2"
)
_YAML_SECRET = re.compile(
    r"(?i)\b((?:password|passwd|secret|token|api[_-]?key|apikey|"
    r"access[_-]?token|refresh[_-]?token|client[_-]?secret|auth[_-]?token|"
    r"private[_-]?key)\"?\s*:\s*)(['\"]?)(?!<redacted>)([^\s\"',}\]]+)\2"
)
_CLI_FLAG = re.compile(
    r"(?i)(--(?:token|password|passwd|secret|api-key|apikey|access-token|"
    r"auth-token|client-secret)(?:=|(?:[ \t]+)))(?![<\s])(\S+)"
)
_WINDOWS_USER_PATH = re.compile(r"(?i)\b[A-Z]:\\Users\\[^\\\s]+")
_WINDOWS_PATH = re.compile(r"(?i)\b[A-Z]:\\(?!Users\\)[^\s\"'<>|,;]+")
_UNC_PATH = re.compile(r"\\\\[A-Za-z0-9._-]+\\[^\s\"'<>|,;]+")
_POSIX_PATH = re.compile(
    r"(?<![\w:/])/(?:home|Users|root|srv|opt|mnt|media|data|var|private|"
    r"projects|workspace|workspaces|repos)/[^\s\"'`,;:)\]]+"
)
_EMAIL = re.compile(
    r"\b[A-Za-z0-9._%+-]+@(?:[A-Za-z][A-Za-z0-9-]*\.)+[A-Za-z]{2,}\b(?!:)"
)

# ``(pattern, replacement)`` in the order they are applied. Specific formats
# run before the generic ones that would otherwise eat part of them.
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (_PRIVATE_KEY, "<redacted>"),
    (_JWT, "<redacted>"),
    (_SLACK_TOKEN, "<redacted>"),
    (_SLACK_WEBHOOK, r"\1<redacted>"),
    (_OPENAI_KEY, "<redacted>"),
    (_GITHUB_TOKEN, "<redacted>"),
    (_AWS_KEY, "<redacted>"),
    (_OTHER_KEYS, "<redacted>"),
    (_BEARER, r"\1<redacted>"),
    (_AUTH_HEADER, r"\1<redacted>"),
    (_URL_CREDENTIALS, r"\1<redacted>@"),
    (_ENV_SECRET, r"\1\2<redacted>\2"),
    (_YAML_SECRET, r"\1\2<redacted>\2"),
    (_CLI_FLAG, r"\1<redacted>"),
    (_WINDOWS_USER_PATH, "<redacted>"),
    (_WINDOWS_PATH, "<path>"),
    (_UNC_PATH, "<path>"),
    (_POSIX_PATH, "<path>"),
    (_EMAIL, "<redacted>"),
)
_SECRET_KEY = re.compile(
    r"(?i)(key|token|secret|password|passwd|credential|authorization)$"
)


class Redactor:
    """Replace configured roots, then the credential/PII patterns."""

    def __init__(self, replacements: dict[str, str]) -> None:
        # Longest first so a workspace inside the home directory wins.
        self.replacements = sorted(
            ((old, new) for old, new in replacements.items() if old),
            key=lambda item: len(item[0]),
            reverse=True,
        )
        self.count = 0

    def text(self, value: str) -> str:
        for old, new in self.replacements:
            if old in value:
                value = value.replace(old, new)
                self.count += 1
        for pattern, replacement in _SECRET_PATTERNS:
            value, hits = pattern.subn(replacement, value)
            self.count += hits
        return value

    def value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.value(item) for item in value]
        if isinstance(value, dict):
            return {
                key: "<redacted>" if _SECRET_KEY.search(str(key)) else self.value(item)
                for key, item in value.items()
            }
        return value


def _load_session(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                rows.append(payload)
    if not rows or rows[0].get("_type") != "metadata":
        raise ValueError(f"{path} is not a Session transcript (missing metadata)")
    return rows[0], rows[1:]


def _tool_calls(message: dict[str, Any]) -> list[dict[str, Any]]:
    metadata = message.get("metadata") or {}
    calls: list[dict[str, Any]] = []
    for raw in metadata.get("toolCalls") or []:
        if not isinstance(raw, dict):
            continue
        function = raw.get("function") or {}
        name = function.get("name") or raw.get("name") or ""
        arguments = function.get("arguments")
        if arguments is None:
            arguments = raw.get("arguments", "")
        calls.append(
            {
                "id": str(raw.get("id") or ""),
                "name": str(name),
                "arguments": arguments,
            }
        )
    return calls


def _failure_signature(message: dict[str, Any]) -> str | None:
    """A stable signature for a failed tool result, else ``None``."""

    if message.get("role") != "tool":
        return None
    metadata = message.get("metadata") or {}
    if message.get("is_error") or metadata.get("isError"):
        pass
    else:
        content = str(message.get("content") or "").lstrip()
        if not content:
            return None
        exit_match = _FAILED_EXIT.match(content)
        if exit_match:
            if int(exit_match.group(1)) == 0:
                return None
            return f"exit {exit_match.group(1)}"
        if not content.startswith("Error:"):
            return None

    text = str(message.get("content") or "").strip()
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    error_class = _ERROR_CLASS.search(text)
    signature = first_line or "tool error"
    if error_class and error_class.group(1) not in signature:
        signature = f"{error_class.group(1)}: {first_line}"
    return signature[:MAX_SIGNATURE_CHARS]


def _turn_window(
    messages: list[dict[str, Any]], failure_index: int
) -> list[dict[str, Any]]:
    """The messages from the start of the failed turn through the failure."""

    turn_id = (messages[failure_index].get("metadata") or {}).get("turnId")
    start = failure_index
    while start > 0:
        previous = messages[start - 1]
        previous_turn = (previous.get("metadata") or {}).get("turnId")
        if turn_id:
            if previous_turn != turn_id:
                break
        elif previous.get("role") == "user":
            break
        start -= 1
    return messages[start : failure_index + 1]


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n… [{len(text) - limit} characters truncated]"


def _redacted_arguments(value: Any, redactor: Redactor) -> Any:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return redactor.text(value)
        return _redacted_arguments(parsed, redactor)
    return redactor.value(value)


def _fingerprint(context: dict[str, Any]) -> str:
    payload = json.dumps(context, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def build_trace(
    metadata: dict[str, Any],
    messages: list[dict[str, Any]],
    *,
    include_user_text: bool = False,
) -> dict[str, Any]:
    """Build the redacted trace for the first failed tool result."""

    failure_index = next(
        (
            index
            for index, message in enumerate(messages)
            if _failure_signature(message) is not None
        ),
        None,
    )
    if failure_index is None:
        raise ValueError("no failed tool result found in this Session")

    workspace = str((metadata.get("metadata") or {}).get("workspace") or "")
    home = str(Path.home())
    replacements = {
        home: "<home>",
        home.replace("\\", "/"): "<home>",
        workspace: "<workspace>",
        workspace.replace("\\", "/"): "<workspace>",
    }
    redactor = Redactor(replacements)
    window = _turn_window(messages, failure_index)
    failure_message = messages[failure_index]
    failure_metadata = failure_message.get("metadata") or {}

    steps: list[dict[str, Any]] = []
    call_names: set[str] = set()
    for message in window:
        role = message.get("role")
        if role == "user":
            if not include_user_text:
                continue
            steps.append(
                {
                    "role": "user",
                    "content": _truncate(
                        redactor.text(str(message.get("content") or "")),
                        MAX_TEXT_CHARS,
                    ),
                }
            )
            continue
        if role == "assistant":
            content = redactor.text(str(message.get("content") or ""))
            calls = _tool_calls(message)
            call_names.update(call["name"] for call in calls)
            step: dict[str, Any] = {"role": "assistant"}
            if content.strip():
                step["content"] = _truncate(content, MAX_TEXT_CHARS)
            if calls:
                step["tool_calls"] = [
                    {
                        "id": call["id"],
                        "name": call["name"],
                        "arguments": _redacted_arguments(call["arguments"], redactor),
                    }
                    for call in calls
                ]
            if len(step) > 1:
                steps.append(step)
            continue
        if role == "tool":
            content = redactor.text(str(message.get("content") or ""))
            signature = _failure_signature(message)
            tool_name = str((message.get("metadata") or {}).get("name") or "tool")
            call_names.add(tool_name)
            steps.append(
                {
                    "role": "tool",
                    "name": tool_name,
                    "call_id": str(failure_metadata.get("toolCallId") or ""),
                    "content": _truncate(content, MAX_TOOL_CHARS),
                    "error": signature is not None,
                    **({"signature": signature} if signature else {}),
                }
            )

    source_meta = metadata.get("metadata") or {}
    context = {
        "model": source_meta.get("model"),
        "mode": source_meta.get("mode"),
        "connection_id": source_meta.get("connection_id"),
        "reasoning_effort": source_meta.get("reasoning_effort"),
        "context_window": source_meta.get("context_window"),
        "tool_names": sorted(name for name in call_names if name),
        "workspace": "<workspace>",
    }
    trace = {
        "schema_version": SCHEMA_VERSION,
        "source": {
            "session_id": str(metadata.get("session_id") or ""),
            "title": _truncate(
                redactor.text(str(metadata.get("title") or "")), MAX_TEXT_CHARS
            ),
            "created_at": metadata.get("created_at"),
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "messages": len(messages),
        },
        "context": {**context, "fingerprint": _fingerprint(context)},
        "failure": {
            "tool": str(failure_metadata.get("name") or "tool"),
            "call_id": str(failure_metadata.get("toolCallId") or ""),
            "signature": _failure_signature(failure_message),
            "step": len(steps),
        },
        "steps": steps,
        "redactions": redactor.count,
    }
    return trace


def render_readme(trace: dict[str, Any], filename: str) -> str:
    failure = trace["failure"]
    context = trace["context"]
    source = trace["source"]
    return (
        f"# Session failure fixture: {source['session_id']}\n\n"
        "Captured from a failed DeepCode Session. The trace is redacted and\n"
        "truncated; review it before committing.\n\n"
        f"- **Failure:** `{failure['tool']}` returned `{failure['signature']}`\n"
        f"- **Model / mode:** `{context['model']}` / `{context['mode']}`\n"
        f"- **Context fingerprint:** `{context['fingerprint']}`\n"
        f"- **Steps:** {len(trace['steps'])}\n\n"
        "## Replay\n\n"
        f"Load `{filename}` and feed each assistant `tool_calls` entry to the same\n"
        "tool registry in order. The failing call should still produce the recorded\n"
        "signature; a changed signature is the regression signal.\n\n"
        "What the trace does not carry: the project files the command ran against,\n"
        "and the real paths. `<workspace>` and `<home>` are placeholders and other\n"
        "paths are replaced, so a command such as `cd <workspace> && pytest` cannot\n"
        "run as written; place it in a project of your own first. Read the recorded\n"
        "arguments as the shape of the failing call, not as a runnable script.\n\n"
        "## Review before committing\n\n"
        "- No credentials, tokens, emails, private paths, or customer data.\n"
        "- Tool arguments are still meaningful enough to reproduce the failure.\n"
        "- Fixtures are written outside the repository by default; read the JSON\n"
        "  first, then copy it into `tests/fixtures/session_failures` yourself.\n"
        "- If the trace contains anything you cannot share, keep it local and do not\n"
        "  add it to the repository.\n"
    )


def write_fixture(
    trace: dict[str, Any], out_dir: Path, *, force: bool = False
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", trace["source"]["session_id"] or "session")
    json_path = out_dir / f"{stem}.json"
    readme_path = out_dir / f"{stem}.md"
    if not force and (json_path.exists() or readme_path.exists()):
        raise FileExistsError(f"{json_path} already exists (pass --force to replace)")
    with json_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(trace, ensure_ascii=False, indent=2) + "\n")
    with readme_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(render_readme(trace, json_path.name))
    return json_path, readme_path


def _default_out_dir() -> Path:
    """A local folder outside the repository, under DeepCode's home."""

    home = Path(os.environ.get("DEEPCODE_HOME") or Path.home() / ".deepcode")
    return home / "session_failures"


def _inside_git_tree(path: Path) -> bool:
    resolved = path.resolve()
    return any((parent / ".git").exists() for parent in (resolved, *resolved.parents))


def _resolve_session(value: str) -> Path:
    candidate = Path(value).expanduser()
    if candidate.is_dir():
        candidate = candidate / "session.jsonl"
    if candidate.is_file():
        return candidate
    looks_like_path = any(separator in value for separator in ("/", "\\"))
    if looks_like_path:
        return candidate
    home = Path(os.environ.get("DEEPCODE_HOME") or Path.home() / ".deepcode")
    return home / "sessions" / value / "session.jsonl"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Convert one failed Session into a redacted pytest fixture."
    )
    parser.add_argument(
        "--session",
        required=True,
        help="Session id, Session directory, or path to session.jsonl",
    )
    parser.add_argument(
        "--out",
        default=None,
        help=(
            "Fixture directory (default: session_failures under $DEEPCODE_HOME "
            "or ~/.deepcode, outside the repository)"
        ),
    )
    parser.add_argument(
        "--include-user-text",
        action="store_true",
        help="Include the user's messages, redacted and truncated",
    )
    parser.add_argument(
        "--force", action="store_true", help="Replace an existing fixture"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the trace to stdout instead of writing files",
    )
    args = parser.parse_args(argv)

    path = _resolve_session(args.session)
    if not path.is_file():
        print(f"error: Session transcript not found: {path}", file=sys.stderr)
        return 2
    try:
        metadata, messages = _load_session(path)
        trace = build_trace(
            metadata, messages, include_user_text=args.include_user_text
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(trace, ensure_ascii=False, indent=2))
        return 0
    out_dir = Path(args.out) if args.out else _default_out_dir()
    if _inside_git_tree(out_dir):
        print(
            f"note: {out_dir} is inside a git repository; "
            "review the files before committing them.",
            file=sys.stderr,
        )
    try:
        json_path, readme_path = write_fixture(trace, out_dir, force=args.force)
    except FileExistsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {json_path}")
    print(f"wrote {readme_path}")
    print(f"failure: {trace['failure']['tool']} -> {trace['failure']['signature']}")
    print(f"redactions: {trace['redactions']}; steps: {len(trace['steps'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
