"""Model-neutral timeout policy for LLM requests and streaming activity."""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from collections.abc import AsyncIterator, Awaitable, Iterable
from typing import TypeVar

from loguru import logger


DEFAULT_LLM_REQUEST_TIMEOUT_S = 300.0
# Five minutes between stream events: the shipped coding-agent CLI floors its
# equivalent env override at 300000 ms. A long reasoning pause or a slow first
# token is not a failure, and aborting at 90 s throws away a large prompt for
# a request that was about to answer.
DEFAULT_STREAM_IDLE_TIMEOUT_S = 300.0
# A slow *start* is worth reporting long before it is worth aborting: the
# first event may legitimately take tens of seconds on a cold provider.
DEFAULT_SLOW_FIRST_BYTE_S = 30.0

_T = TypeVar("_T")


class StreamIdleTimeoutError(TimeoutError):
    """Raised when a provider stream produces no event before its deadline."""

    def __init__(self, timeout_s: float) -> None:
        self.timeout_s = timeout_s
        super().__init__(f"stream idle for more than {timeout_s:g} seconds")


def resolve_request_timeout_s(explicit: float | None = None) -> float | None:
    """Return the non-streaming wall-clock deadline.

    ``DEEPCODE_LLM_TIMEOUT_S`` retains its historical meaning for regular
    requests. A non-positive explicit/environment value disables the limit.
    """

    if explicit is not None:
        return _normalize_optional_timeout(explicit)
    return _timeout_from_env(
        ("DEEPCODE_LLM_TIMEOUT_S", "NANOBOT_LLM_TIMEOUT_S"),
        default=DEFAULT_LLM_REQUEST_TIMEOUT_S,
        label="LLM request timeout",
        non_positive_disables=True,
    )


def resolve_stream_max_runtime_s(explicit: float | None = None) -> float | None:
    """Return an optional total runtime cap for active streams.

    Streams are bounded by inactivity rather than a short fixed wall clock.
    Operators that need an additional safety ceiling can set
    ``DEEPCODE_LLM_STREAM_MAX_RUNTIME_S``. An explicitly supplied legacy
    ``llm_timeout_s`` still acts as a hard cap for backwards compatibility.
    """

    if explicit is not None:
        return _normalize_optional_timeout(explicit)
    return _timeout_from_env(
        (
            "DEEPCODE_LLM_STREAM_MAX_RUNTIME_S",
            "NANOBOT_LLM_STREAM_MAX_RUNTIME_S",
        ),
        default=None,
        label="LLM stream maximum runtime",
        non_positive_disables=True,
    )


def resolve_stream_idle_timeout_s() -> float:
    """Return the maximum gap allowed between any two provider stream events."""

    timeout = _timeout_from_env(
        ("DEEPCODE_STREAM_IDLE_TIMEOUT_S", "NANOBOT_STREAM_IDLE_TIMEOUT_S"),
        default=DEFAULT_STREAM_IDLE_TIMEOUT_S,
        label="LLM stream idle timeout",
        non_positive_disables=False,
    )
    return timeout if timeout is not None else DEFAULT_STREAM_IDLE_TIMEOUT_S


def resolve_slow_first_byte_s() -> float:
    """Return the threshold for logging a slow first stream event.

    This is a warning, not a deadline: the idle timeout is what aborts. The
    shipped CLI uses 30 s for the same message, so a cold start is visible in
    the log without changing the outcome. A non-positive
    ``DEEPCODE_SLOW_FIRST_BYTE_S`` disables the warning; ``0.0`` is returned
    in that case so the caller can skip the timer.
    """

    timeout = _timeout_from_env(
        ("DEEPCODE_SLOW_FIRST_BYTE_S",),
        default=DEFAULT_SLOW_FIRST_BYTE_S,
        label="slow first byte threshold",
        non_positive_disables=True,
    )
    return timeout if timeout is not None else 0.0


async def wait_for_stream_activity(awaitable: Awaitable[_T], *, timeout_s: float) -> _T:
    """Wait for one stream operation and expose an unambiguous idle error."""

    try:
        return await asyncio.wait_for(awaitable, timeout=timeout_s)
    except asyncio.TimeoutError as exc:
        raise StreamIdleTimeoutError(timeout_s) from exc


async def _wait_for_first_stream_event(
    awaitable: Awaitable[_T],
    *,
    timeout_s: float,
    slow_threshold_s: float,
) -> _T:
    """Wait for the first event, warning early when the provider is slow.

    The wait is split in two: up to the warning threshold, then the rest of
    the idle deadline. ``asyncio.wait`` is used rather than ``wait_for``
    because ``wait_for`` cancels the pending read when the warning window
    expires — which would abort a stream that is merely slow to start.
    """

    started = time.monotonic()
    task = asyncio.ensure_future(awaitable)
    try:
        if slow_threshold_s and slow_threshold_s < timeout_s:
            await asyncio.wait({task}, timeout=slow_threshold_s)
            if not task.done():
                logger.warning(
                    "Slow first stream event: no event {:.1f}s after the "
                    "request was dispatched (warning only; idle deadline is "
                    "{}s)",
                    time.monotonic() - started,
                    f"{timeout_s:g}",
                )
        remaining = timeout_s - (time.monotonic() - started)
        if remaining > 0:
            await asyncio.wait({task}, timeout=remaining)
        if not task.done():
            raise StreamIdleTimeoutError(timeout_s)
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            with contextlib.suppress(BaseException):
                await task


async def iter_with_stream_idle_timeout(
    stream: AsyncIterator[_T],
    *,
    timeout_s: float,
    slow_first_byte_s: float | None = None,
) -> AsyncIterator[_T]:
    """Yield every stream event, resetting the idle deadline after each one.

    The first event gets a separate, non-fatal threshold: a provider that is
    slow to start is logged once — before the event arrives — and then left
    to the idle deadline like any other gap. Failing the request on a slow
    start would turn a warm-up into an error.
    """

    iterator = stream.__aiter__()
    slow_threshold = (
        resolve_slow_first_byte_s() if slow_first_byte_s is None else slow_first_byte_s
    )
    try:
        first = await _wait_for_first_stream_event(
            iterator.__anext__(),
            timeout_s=timeout_s,
            slow_threshold_s=slow_threshold,
        )
    except StopAsyncIteration:
        return
    yield first
    while True:
        try:
            item = await wait_for_stream_activity(
                iterator.__anext__(), timeout_s=timeout_s
            )
        except StopAsyncIteration:
            return
        yield item


def _timeout_from_env(
    names: Iterable[str],
    *,
    default: float | None,
    label: str,
    non_positive_disables: bool,
) -> float | None:
    selected_name: str | None = None
    raw: str | None = None
    for name in names:
        value = os.environ.get(name)
        if value is not None:
            selected_name = name
            raw = value.strip()
            break
    if raw is None:
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        logger.warning(
            "Invalid {} in {}={!r}; using {}",
            label,
            selected_name,
            raw,
            _format_default(default),
        )
        return default
    if value <= 0:
        if non_positive_disables:
            return None
        logger.warning(
            "Non-positive {} in {}={!r}; using {}",
            label,
            selected_name,
            raw,
            _format_default(default),
        )
        return default
    return value


def _normalize_optional_timeout(value: float) -> float | None:
    try:
        normalized = float(value)
    except (TypeError, ValueError):
        return DEFAULT_LLM_REQUEST_TIMEOUT_S
    return normalized if normalized > 0 else None


def _format_default(value: float | None) -> str:
    return "disabled" if value is None else f"{value:g}s"


__all__ = [
    "DEFAULT_LLM_REQUEST_TIMEOUT_S",
    "DEFAULT_SLOW_FIRST_BYTE_S",
    "DEFAULT_STREAM_IDLE_TIMEOUT_S",
    "StreamIdleTimeoutError",
    "iter_with_stream_idle_timeout",
    "resolve_request_timeout_s",
    "resolve_slow_first_byte_s",
    "resolve_stream_idle_timeout_s",
    "resolve_stream_max_runtime_s",
    "wait_for_stream_activity",
]
