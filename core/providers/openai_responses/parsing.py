"""Parse Responses API SSE streams and SDK response objects."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, AsyncGenerator

import httpx
import json_repair
from loguru import logger

from core.providers.base import LLMResponse, ToolCallRequest
from core.providers.reasoning import OPENAI_RESPONSE_REASONING_ITEMS
from core.reasoning import ReasoningChannel

FINISH_REASON_MAP = {
    "completed": "stop",
    "incomplete": "length",
    "failed": "error",
    "cancelled": "error",
}


def map_finish_reason(status: str | None) -> str:
    """Map a Responses API status string to a Chat-Completions-style finish_reason."""
    return FINISH_REASON_MAP.get(status or "completed", "stop")


def _tool_call_id(call_id: str, item_id: Any) -> str:
    """Keep Responses item IDs when present; converters assign missing IDs uniquely."""
    return f"{call_id}|{item_id}" if item_id else call_id


async def iter_sse(response: httpx.Response) -> AsyncGenerator[dict[str, Any], None]:
    """Yield parsed JSON events from a Responses API SSE stream."""
    buffer: list[str] = []

    def _flush() -> dict[str, Any] | None:
        data_lines = [line[5:].strip() for line in buffer if line.startswith("data:")]
        buffer.clear()
        if not data_lines:
            return None
        data = "\n".join(data_lines).strip()
        if not data or data == "[DONE]":
            return None
        try:
            return json.loads(data)
        except Exception:
            logger.warning("Failed to parse SSE event JSON: {}", data[:200])
            return None

    async for line in response.aiter_lines():
        if line == "":
            if buffer:
                event = _flush()
                if event is not None:
                    yield event
            continue
        buffer.append(line)

    # Flush any remaining buffer at EOF (#10)
    if buffer:
        event = _flush()
        if event is not None:
            yield event


async def consume_sse(
    response: httpx.Response,
    on_content_delta: Callable[[str], Awaitable[None]] | None = None,
    on_reasoning_delta: (
        Callable[[str, ReasoningChannel], Awaitable[None]] | None
    ) = None,
) -> tuple[str, list[ToolCallRequest], str]:
    """Consume a Responses API SSE stream into ``(content, tool_calls, finish_reason)``."""
    content = ""
    tool_calls: list[ToolCallRequest] = []
    tool_call_buffers: dict[str, dict[str, Any]] = {}
    item_id_to_call_id: dict[str, str] = {}
    finish_reason = "stop"

    async for event in iter_sse(response):
        event_type = event.get("type")
        if event_type == "response.output_item.added":
            item = event.get("item") or {}
            if item.get("type") == "function_call":
                call_id = item.get("call_id")
                if not call_id:
                    continue
                item_id = item.get("id")
                if item_id:
                    item_id_to_call_id[str(item_id)] = call_id
                tool_call_buffers[call_id] = {
                    "id": item_id,
                    "name": item.get("name"),
                    "arguments": item.get("arguments") or "",
                }
        elif event_type in {"response.output_text.delta", "response.refusal.delta"}:
            delta_text = event.get("delta") or ""
            content += delta_text
            if on_content_delta and delta_text:
                await on_content_delta(delta_text)
        elif event_type == "response.reasoning_summary_text.delta":
            delta_text = event.get("delta") or ""
            if on_reasoning_delta and delta_text:
                await on_reasoning_delta(delta_text, ReasoningChannel.SUMMARY)
        elif event_type == "response.function_call_arguments.delta":
            call_id = event.get("call_id") or item_id_to_call_id.get(
                str(event.get("item_id") or "")
            )
            if call_id and call_id in tool_call_buffers:
                tool_call_buffers[call_id]["arguments"] += event.get("delta") or ""
        elif event_type == "response.function_call_arguments.done":
            call_id = event.get("call_id") or item_id_to_call_id.get(
                str(event.get("item_id") or "")
            )
            if call_id and call_id in tool_call_buffers:
                tool_call_buffers[call_id]["arguments"] = event.get("arguments") or ""
        elif event_type == "response.output_item.done":
            item = event.get("item") or {}
            if item.get("type") == "function_call":
                call_id = item.get("call_id")
                if not call_id:
                    continue
                buf = tool_call_buffers.get(call_id) or {}
                args_raw = buf.get("arguments") or item.get("arguments") or "{}"
                try:
                    args = json.loads(args_raw)
                except Exception:
                    logger.warning(
                        "Failed to parse tool call arguments for '{}': {}",
                        buf.get("name") or item.get("name"),
                        args_raw[:200],
                    )
                    args = json_repair.loads(args_raw)
                    if not isinstance(args, dict):
                        args = {"raw": args_raw}
                tool_calls.append(
                    ToolCallRequest(
                        id=_tool_call_id(call_id, buf.get("id") or item.get("id")),
                        name=buf.get("name") or item.get("name") or "",
                        arguments=args,
                    )
                )
        elif event_type == "response.completed":
            status = (event.get("response") or {}).get("status")
            finish_reason = map_finish_reason(status)
        elif event_type in {"error", "response.failed"}:
            detail = event.get("error") or event.get("message") or event
            raise RuntimeError(f"Response failed: {str(detail)[:500]}")

    return content, tool_calls, finish_reason


def _responses_usage(raw: Any) -> dict[str, int]:
    if not raw:
        return {}

    def field(obj: Any, key: str) -> Any:
        return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)

    usage = {
        "prompt_tokens": int(field(raw, "input_tokens") or 0),
        "completion_tokens": int(field(raw, "output_tokens") or 0),
        "total_tokens": int(field(raw, "total_tokens") or 0),
    }
    cached = field(field(raw, "input_tokens_details"), "cached_tokens")
    if isinstance(cached, int) and cached > 0:
        usage["cached_tokens"] = cached
    return usage


def parse_response_output(response: Any) -> LLMResponse:
    """Parse an SDK ``Response`` object into an ``LLMResponse``."""
    if not isinstance(response, dict):
        dump = getattr(response, "model_dump", None)
        response = dump() if callable(dump) else vars(response)

    output = response.get("output") or []
    content_parts: list[str] = []
    tool_calls: list[ToolCallRequest] = []
    reasoning_content: str | None = None
    reasoning_items: list[dict[str, Any]] = []

    for item in output:
        if not isinstance(item, dict):
            dump = getattr(item, "model_dump", None)
            item = dump() if callable(dump) else vars(item)

        item_type = item.get("type")
        if item_type == "message":
            for block in item.get("content") or []:
                if not isinstance(block, dict):
                    dump = getattr(block, "model_dump", None)
                    block = dump() if callable(dump) else vars(block)
                if block.get("type") == "output_text":
                    content_parts.append(block.get("text") or "")
                elif block.get("type") == "refusal":
                    content_parts.append(block.get("refusal") or "")
        elif item_type == "reasoning":
            reasoning_items.append(dict(item))
            for s in item.get("summary") or []:
                if not isinstance(s, dict):
                    dump = getattr(s, "model_dump", None)
                    s = dump() if callable(dump) else vars(s)
                if s.get("type") == "summary_text" and s.get("text"):
                    reasoning_content = (reasoning_content or "") + s["text"]
        elif item_type == "function_call":
            call_id = item.get("call_id") or ""
            item_id = item.get("id")
            args_raw = item.get("arguments") or "{}"
            try:
                args = json.loads(args_raw) if isinstance(args_raw, str) else args_raw
            except Exception:
                logger.warning(
                    "Failed to parse tool call arguments for '{}': {}",
                    item.get("name"),
                    str(args_raw)[:200],
                )
                args = (
                    json_repair.loads(args_raw)
                    if isinstance(args_raw, str)
                    else args_raw
                )
                if not isinstance(args, dict):
                    args = {"raw": args_raw}
            tool_calls.append(
                ToolCallRequest(
                    id=_tool_call_id(call_id, item_id),
                    name=item.get("name") or "",
                    arguments=args if isinstance(args, dict) else {},
                )
            )

    usage = _responses_usage(response.get("usage"))

    status = response.get("status")
    finish_reason = map_finish_reason(status)

    return LLMResponse(
        content="".join(content_parts) or None,
        tool_calls=tool_calls,
        finish_reason=finish_reason,
        usage=usage,
        reasoning_summary=(
            reasoning_content if isinstance(reasoning_content, str) else None
        ),
        provider_state=(
            {OPENAI_RESPONSE_REASONING_ITEMS: reasoning_items}
            if reasoning_items
            else None
        ),
    )


async def consume_sdk_stream(
    stream: Any,
    on_content_delta: Callable[[str], Awaitable[None]] | None = None,
    on_reasoning_delta: (
        Callable[[str, ReasoningChannel], Awaitable[None]] | None
    ) = None,
) -> tuple[
    str,
    list[ToolCallRequest],
    str,
    dict[str, int],
    str | None,
    dict[str, Any] | None,
]:
    """Consume an SDK async stream from ``client.responses.create(stream=True)``."""
    content = ""
    tool_calls: list[ToolCallRequest] = []
    tool_call_buffers: dict[str, dict[str, Any]] = {}
    item_id_to_call_id: dict[str, str] = {}
    finish_reason = "stop"
    terminal_seen = False
    usage: dict[str, int] = {}
    reasoning_content: str | None = None
    reasoning_items: list[dict[str, Any]] = []

    async for event in stream:
        event_type = getattr(event, "type", None)
        if event_type == "response.output_item.added":
            item = getattr(event, "item", None)
            if item and getattr(item, "type", None) == "function_call":
                call_id = getattr(item, "call_id", None)
                if not call_id:
                    continue
                item_id = getattr(item, "id", None)
                if item_id:
                    item_id_to_call_id[str(item_id)] = call_id
                tool_call_buffers[call_id] = {
                    "id": item_id,
                    "name": getattr(item, "name", None),
                    "arguments": getattr(item, "arguments", None) or "",
                }
        elif event_type in {"response.output_text.delta", "response.refusal.delta"}:
            delta_text = getattr(event, "delta", "") or ""
            content += delta_text
            if on_content_delta and delta_text:
                await on_content_delta(delta_text)
        elif event_type == "response.reasoning_summary_text.delta":
            delta_text = getattr(event, "delta", "") or ""
            if on_reasoning_delta and delta_text:
                await on_reasoning_delta(delta_text, ReasoningChannel.SUMMARY)
        elif event_type == "response.function_call_arguments.delta":
            call_id = getattr(event, "call_id", None) or item_id_to_call_id.get(
                str(getattr(event, "item_id", None) or "")
            )
            if call_id and call_id in tool_call_buffers:
                tool_call_buffers[call_id]["arguments"] += (
                    getattr(event, "delta", "") or ""
                )
        elif event_type == "response.function_call_arguments.done":
            call_id = getattr(event, "call_id", None) or item_id_to_call_id.get(
                str(getattr(event, "item_id", None) or "")
            )
            if call_id and call_id in tool_call_buffers:
                tool_call_buffers[call_id]["arguments"] = (
                    getattr(event, "arguments", "") or ""
                )
        elif event_type == "response.output_item.done":
            item = getattr(event, "item", None)
            if item and getattr(item, "type", None) == "function_call":
                call_id = getattr(item, "call_id", None)
                if not call_id:
                    continue
                buf = tool_call_buffers.get(call_id) or {}
                args_raw = (
                    buf.get("arguments") or getattr(item, "arguments", None) or "{}"
                )
                try:
                    args = json.loads(args_raw)
                except Exception:
                    logger.warning(
                        "Failed to parse tool call arguments for '{}': {}",
                        buf.get("name") or getattr(item, "name", None),
                        str(args_raw)[:200],
                    )
                    args = json_repair.loads(args_raw)
                    if not isinstance(args, dict):
                        args = {"raw": args_raw}
                tool_calls.append(
                    ToolCallRequest(
                        id=_tool_call_id(
                            call_id, buf.get("id") or getattr(item, "id", None)
                        ),
                        name=buf.get("name") or getattr(item, "name", None) or "",
                        arguments=args,
                    )
                )
        elif event_type in {"response.completed", "response.incomplete"}:
            terminal_seen = True
            resp = getattr(event, "response", None)
            status = getattr(resp, "status", None) if resp else None
            finish_reason = map_finish_reason(status)
            if resp:
                usage = _responses_usage(getattr(resp, "usage", None))
                for out_item in getattr(resp, "output", None) or []:
                    if getattr(out_item, "type", None) == "reasoning":
                        dump = getattr(out_item, "model_dump", None)
                        item_map = dump() if callable(dump) else None
                        if isinstance(item_map, dict):
                            reasoning_items.append(item_map)
                        for s in getattr(out_item, "summary", None) or []:
                            if getattr(s, "type", None) == "summary_text":
                                text = getattr(s, "text", None)
                                if text:
                                    reasoning_content = (reasoning_content or "") + text
        elif event_type in {"error", "response.failed"}:
            detail = (
                getattr(event, "error", None)
                or getattr(event, "message", None)
                or event
            )
            raise RuntimeError(f"Response failed: {str(detail)[:500]}")

    if not terminal_seen:
        raise RuntimeError("Responses stream ended before its terminal event")
    provider_state = (
        {OPENAI_RESPONSE_REASONING_ITEMS: reasoning_items} if reasoning_items else None
    )
    return (
        content,
        tool_calls,
        finish_reason,
        usage,
        reasoning_content,
        provider_state,
    )
