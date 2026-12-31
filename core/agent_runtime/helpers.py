"""Runner helper utilities (subset of nanobot.utils.helpers).

Pulled in only the helpers actually used by :mod:`core.providers.base` and
:mod:`core.agent_runtime.runner`. Tool-result persistence to disk is kept
since the runner threads ``workspace`` / ``session_key`` through ``AgentRunSpec``.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

from loguru import logger

try:  # tiktoken is optional; we degrade to a length-based estimate when missing.
    import tiktoken  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - import guarded
    tiktoken = None  # type: ignore[assignment]


def strip_think(text: str) -> str:
    """Remove thinking blocks and any unclosed trailing tag."""
    text = re.sub(r"<think>[\s\S]*?</think>", "", text)
    text = re.sub(r"^\s*<think>[\s\S]*$", "", text)
    text = re.sub(r"<thought>[\s\S]*?</thought>", "", text)
    text = re.sub(r"^\s*<thought>[\s\S]*$", "", text)
    return text.strip()


def image_placeholder_text(path: str | None, *, empty: str = "[image]") -> str:
    return f"[image: {path}]" if path else empty


def truncate_text(text: str, max_chars: int) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n... (truncated)"


_UNSAFE_CHARS = re.compile(r'[<>:"/\\|?*]')
_TOOL_RESULT_PREVIEW_CHARS = 1200
_TOOL_RESULTS_DIR = ".deepcode/tool-results"
_TOOL_RESULT_REFERENCE_HEAD = "[tool output persisted]\nFull output saved to: "
# A spilled result is referenced by the session history that produced it, so
# it has to outlive anything a user might resume. Deleting by RANK (a "keep
# the newest N sessions" cap) broke exactly that: in a workspace with more
# sessions than the cap, an older session's locators went dangling while its
# history still pointed at them. Age is the only honest signal available at
# this layer — the kernel cannot see which sessions still exist — so the
# horizon is long enough that a file only disappears once no run has
# referenced it for a full quarter (each run renews what its history cites).
_TOOL_RESULT_RETENTION_SECS = 90 * 24 * 60 * 60
# The service is a long-lived process; sweeping only once per process would
# leave its spills unbounded for as long as it runs.
_TOOL_RESULT_SWEEP_INTERVAL_SECS = 24 * 60 * 60


def safe_filename(name: str) -> str:
    return _UNSAFE_CHARS.sub("_", name).strip()


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def find_legal_message_start(messages: list[dict[str, Any]]) -> int:
    """Find the first index whose tool results have matching assistant calls."""
    declared: set[str] = set()
    start = 0
    for i, msg in enumerate(messages):
        role = msg.get("role")
        if role == "assistant":
            for tc in msg.get("tool_calls") or []:
                if isinstance(tc, dict) and tc.get("id"):
                    declared.add(str(tc["id"]))
        elif role == "tool":
            tid = msg.get("tool_call_id")
            if tid and str(tid) not in declared:
                start = i + 1
                declared.clear()
                for prev in messages[start : i + 1]:
                    if prev.get("role") == "assistant":
                        for tc in prev.get("tool_calls") or []:
                            if isinstance(tc, dict) and tc.get("id"):
                                declared.add(str(tc["id"]))
    return start


def stringify_text_blocks(content: list[dict[str, Any]]) -> str | None:
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            return None
        if block.get("type") != "text":
            return None
        text = block.get("text")
        if not isinstance(text, str):
            return None
        parts.append(text)
    return "\n".join(parts)


def _render_tool_result_reference(
    filepath: Path,
    *,
    original_size: int,
    preview: str,
    truncated_preview: bool,
) -> str:
    result = (
        f"{_TOOL_RESULT_REFERENCE_HEAD}{filepath}\n"
        f"Original size: {original_size} chars\n"
        f"Preview:\n{preview}"
    )
    if truncated_preview:
        result += "\n...\n(Read the saved file if you need the full output.)"
    return result


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


_SWEPT_TOOL_RESULT_ROOTS: dict[str, float] = {}


def _cleanup_tool_result_buckets(root: Path, current_bucket: Path) -> None:
    """Drop spilled results no run has touched inside the retention horizon.

    Swept at most once a day per root per process: this used to run on every
    oversized tool result, scanning and stat-ing the whole directory on a hot
    path.
    """
    key = str(root)
    now = time.time()
    if now - _SWEPT_TOOL_RESULT_ROOTS.get(key, 0.0) < _TOOL_RESULT_SWEEP_INTERVAL_SECS:
        return
    _SWEPT_TOOL_RESULT_ROOTS[key] = now
    cutoff = now - _TOOL_RESULT_RETENTION_SECS
    for bucket in root.iterdir():
        if not bucket.is_dir():
            continue
        # File by file: every interactive session spills into the one
        # "default" bucket, which is always current and so never ages out.
        for path in bucket.iterdir():
            if path.is_file() and _mtime(path) < cutoff:
                path.unlink(missing_ok=True)
        if bucket != current_bucket:
            with contextlib.suppress(OSError):  # not empty: still in use
                bucket.rmdir()


def renew_tool_result_references(
    workspace: Path | None,
    messages: list[dict[str, Any]],
) -> None:
    """Mark the spilled results ``messages`` still point at as in use.

    Retention is by age, so without this a session resumed after a long
    pause would lose files its history still cites at the next sweep.
    """
    if workspace is None:
        return
    root = workspace / _TOOL_RESULTS_DIR
    for message in messages:
        content = message.get("content")
        if message.get("role") != "tool" or not isinstance(content, str):
            continue
        if not content.startswith(_TOOL_RESULT_REFERENCE_HEAD):
            continue
        path = Path(content[len(_TOOL_RESULT_REFERENCE_HEAD) :].split("\n", 1)[0])
        # Only our own spill files: tool output can imitate the reference.
        if path.parent.parent != root or ".." in path.parts:
            continue
        with contextlib.suppress(OSError):
            os.utime(path)


def _write_text_atomic(path: Path, content: str) -> None:
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def maybe_persist_tool_result(
    workspace: Path | None,
    session_key: str | None,
    tool_call_id: str,
    content: Any,
    *,
    max_chars: int,
) -> Any:
    """Persist oversized tool output and replace it with a stable reference string."""
    if workspace is None or max_chars <= 0:
        return content

    text_payload: str | None = None
    suffix = "txt"
    if isinstance(content, str):
        text_payload = content
    elif isinstance(content, list):
        text_payload = stringify_text_blocks(content)
        if text_payload is None:
            return content
        suffix = "json"
    else:
        return content

    if len(text_payload) <= max_chars:
        return content

    root = ensure_dir(workspace / _TOOL_RESULTS_DIR)
    bucket = ensure_dir(root / safe_filename(session_key or "default"))
    try:
        _cleanup_tool_result_buckets(root, bucket)
    except Exception as exc:
        logger.warning("Failed to clean stale tool result buckets in {}: {}", root, exc)
    path = bucket / f"{safe_filename(tool_call_id)}.{suffix}"
    if not path.exists():
        if suffix == "json" and isinstance(content, list):
            _write_text_atomic(path, json.dumps(content, ensure_ascii=False, indent=2))
        else:
            _write_text_atomic(path, text_payload)

    preview = text_payload[:_TOOL_RESULT_PREVIEW_CHARS]
    return _render_tool_result_reference(
        path,
        original_size=len(text_payload),
        preview=preview,
        truncated_preview=len(text_payload) > _TOOL_RESULT_PREVIEW_CHARS,
    )


def history_signature(
    messages: list[dict[str, Any]],
) -> tuple[tuple[str, int], ...]:
    """A cheap positional signature of the model-visible conversation.

    Role plus content size per non-system message: enough to tell "the same
    history with more appended" from "a history that was rewritten", without
    serializing every message on a hot path. Shared by the token meter's
    anchor and the compaction memo so the two agree on what "unchanged"
    means.

    Block-list content counts by its text, and ``cache_control`` is excluded:
    that marker is placed and moved by the provider, so including it would
    make an unchanged conversation look rewritten every time a breakpoint
    shifted. The same rule the cache-key hash uses.

    This compares lengths only. Replacing a text or an image with another of
    the same size leaves the signature unchanged: the alternative is hashing
    (or re-serializing) every inline image on a hot path.
    """
    signature: list[tuple[str, int]] = []
    for message in messages:
        if message.get("role") == "system":
            continue
        content = message.get("content")
        length = _signature_length(content)
        calls = message.get("tool_calls") or ()
        signature.append((str(message.get("role")), length + 16 * len(calls)))
    return tuple(signature)


def _signature_block_length(value: Any) -> int:
    """Count the characters one block contributes, without rebuilding it.

    String values are what carry content, so only they are counted. A text
    block is measured by its text alone, which keeps a provider's string →
    block rewrite from looking like a changed history. ``cache_control`` is
    skipped because the provider places and moves it.
    """
    if isinstance(value, str):
        return len(value)
    if isinstance(value, dict):
        if value.get("type") == "text":
            return len(str(value.get("text") or ""))
        return sum(
            _signature_block_length(item)
            for key, item in value.items()
            if key != "cache_control"
        )
    if isinstance(value, (list, tuple)):
        return sum(_signature_block_length(item) for item in value)
    return 0


def _signature_length(content: Any) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, (list, tuple)):
        return sum(_signature_block_length(block) for block in content)
    if content is None:
        return 0
    return _signature_block_length(content)


def build_assistant_message(
    content: str | None,
    tool_calls: list[dict[str, Any]] | None = None,
    reasoning_content: str | None = None,
    reasoning_summary: str | None = None,
    provider_state: dict[str, Any] | None = None,
    thinking_blocks: list[dict] | None = None,
) -> dict[str, Any]:
    """Build a provider-safe assistant message with optional reasoning fields."""
    msg: dict[str, Any] = {"role": "assistant", "content": content or ""}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    if reasoning_content is not None or thinking_blocks:
        msg["reasoning_content"] = (
            reasoning_content if reasoning_content is not None else ""
        )
    if thinking_blocks:
        msg["thinking_blocks"] = thinking_blocks
    if reasoning_summary:
        msg["reasoning_summary"] = reasoning_summary
    if provider_state:
        msg["provider_state"] = provider_state
    return msg


def named_tool_calls(tool_calls: Any) -> list[dict[str, Any]]:
    """Keep only the tool calls that name the function to run.

    A call whose ``function.name`` is missing or blank names nothing: the model
    API rejects the whole request that carries one, and the records round-trip
    verbatim, so a single such entry poisons a session on every resume. A parser
    glitch that turns raw tool-call text into a ``tool_calls`` entry while
    dropping the name is enough to produce one.

    Shared by the transcript boundary, which drops them on save and on rebuild,
    and by the request path, which drops them from the provider-visible view so
    a live session heals without a restart.
    """
    if not isinstance(tool_calls, (list, tuple)):
        return []
    return [
        call
        for call in tool_calls
        if isinstance(call, dict)
        and isinstance(call.get("function"), dict)
        and isinstance(call["function"].get("name"), str)
        and call["function"]["name"].strip()
    ]


def estimate_prompt_tokens(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
) -> int:
    parts: list[str] = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    txt = part.get("text", "")
                    if txt:
                        parts.append(txt)

        tc = msg.get("tool_calls")
        if tc:
            parts.append(json.dumps(tc, ensure_ascii=False))

        rc = msg.get("reasoning_content")
        if isinstance(rc, str) and rc:
            parts.append(rc)

        for key in ("name", "tool_call_id"):
            value = msg.get(key)
            if isinstance(value, str) and value:
                parts.append(value)

    if tools:
        parts.append(json.dumps(tools, ensure_ascii=False))

    payload = "\n".join(parts)
    per_message_overhead = len(messages) * 4
    try:
        if tiktoken is None:
            raise RuntimeError("tiktoken unavailable")
        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(payload)) + per_message_overhead
    except Exception:
        # Context governance must remain active in minimal/offline installs
        # where the optional tokenizer is unavailable. Four characters per
        # token is deliberately conservative for typical source-code prompts.
        return max(per_message_overhead, len(payload) // 4 + per_message_overhead)


def estimate_message_tokens(message: dict[str, Any]) -> int:
    content = message.get("content")
    parts: list[str] = []
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                text = part.get("text", "")
                if text:
                    parts.append(text)
            else:
                parts.append(json.dumps(part, ensure_ascii=False))
    elif content is not None:
        parts.append(json.dumps(content, ensure_ascii=False))

    for key in ("name", "tool_call_id"):
        value = message.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    if message.get("tool_calls"):
        parts.append(json.dumps(message["tool_calls"], ensure_ascii=False))

    rc = message.get("reasoning_content")
    if isinstance(rc, str) and rc:
        parts.append(rc)

    payload = "\n".join(parts)
    if not payload:
        return 4
    try:
        if tiktoken is None:
            raise RuntimeError("tiktoken unavailable")
        enc = tiktoken.get_encoding("cl100k_base")
        return max(4, len(enc.encode(payload)) + 4)
    except Exception:
        return max(4, len(payload) // 4 + 4)


def estimate_prompt_tokens_chain(
    provider: Any,
    model: str | None,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
) -> tuple[int, str]:
    provider_counter = getattr(provider, "estimate_prompt_tokens", None)
    if callable(provider_counter):
        try:
            tokens, source = provider_counter(messages, tools, model)
            if isinstance(tokens, (int, float)) and tokens > 0:
                return int(tokens), str(source or "provider_counter")
        except Exception:
            pass

    estimated = estimate_prompt_tokens(messages, tools)
    if estimated > 0:
        return int(estimated), "estimated"
    return 0, "none"


# A user-role history entry the runtime wrote rather than a person: a runner
# note (repeat-guard reminder, stop-hook continuation, sub-agent result,
# PreCompact checkpoint …) or a Goal continuation prompt. Model-visible like any
# user message; providers send only the keys they know, so it never leaves the
# process. Anything that speaks of "what the user said" must skip it.
CONTEXT_NOTE_KEY = "context_note"


def user_message(text: str, *, context_note: str | None = None) -> dict[str, Any]:
    """A user-role history entry, marked when ``context_note`` names its source."""
    message: dict[str, Any] = {"role": "user", "content": text}
    if context_note:
        message[CONTEXT_NOTE_KEY] = context_note
    return message


def is_context_note_message(message: dict[str, Any]) -> bool:
    """Whether a user-role history entry was written by the runtime."""
    return message.get("role") == "user" and bool(message.get(CONTEXT_NOTE_KEY))
