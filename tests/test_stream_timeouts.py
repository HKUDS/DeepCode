"""Stream timing: a 5-minute idle floor and a non-fatal slow-start warning."""

from __future__ import annotations

import asyncio
import time

import pytest

from core.providers import timeouts
from core.providers.timeouts import (
    DEFAULT_SLOW_FIRST_BYTE_S,
    DEFAULT_STREAM_IDLE_TIMEOUT_S,
    iter_with_stream_idle_timeout,
    resolve_slow_first_byte_s,
    resolve_stream_idle_timeout_s,
)


def test_idle_default_matches_the_five_minute_floor():
    # The shipped CLI floors its override at 300000 ms; a 90 s default aborts
    # requests that were merely thinking.
    assert DEFAULT_STREAM_IDLE_TIMEOUT_S == 300.0


def test_idle_env_override_and_default():
    assert resolve_stream_idle_timeout_s() == DEFAULT_STREAM_IDLE_TIMEOUT_S


def test_slow_first_byte_default_is_thirty_seconds():
    assert DEFAULT_SLOW_FIRST_BYTE_S == 30.0
    assert resolve_slow_first_byte_s() == 30.0


def test_slow_first_byte_env_override(monkeypatch):
    monkeypatch.setenv("DEEPCODE_SLOW_FIRST_BYTE_S", "5")
    assert resolve_slow_first_byte_s() == 5.0

    monkeypatch.setenv("DEEPCODE_SLOW_FIRST_BYTE_S", "0")
    # A non-positive value disables the warning rather than the stream; 0.0 is
    # what lets the caller skip the timer instead of falling back to 30 s.
    assert resolve_slow_first_byte_s() == 0.0


@pytest.mark.asyncio
async def test_all_events_are_yielded():
    async def stream():
        for index in range(3):
            yield index

    seen = [
        item async for item in iter_with_stream_idle_timeout(stream(), timeout_s=5.0)
    ]

    assert seen == [0, 1, 2]


@pytest.mark.asyncio
async def test_a_slow_first_event_warns_but_does_not_abort(monkeypatch):
    warnings: list[str] = []

    def capture(message, *args):
        warnings.append(message.format(*args))

    monkeypatch.setattr(timeouts.logger, "warning", capture)

    async def slow_stream():
        await asyncio.sleep(0.05)
        yield "first"
        yield "second"

    seen = [
        item
        async for item in iter_with_stream_idle_timeout(
            slow_stream(), timeout_s=5.0, slow_first_byte_s=0.01
        )
    ]

    assert seen == ["first", "second"]
    assert warnings and "Slow first stream event" in warnings[0]


@pytest.mark.asyncio
async def test_a_slow_start_is_warned_before_the_first_event_arrives(monkeypatch):
    events: list[tuple[str, float]] = []
    started = time.monotonic()

    def capture(message, *args):
        events.append(("warning", time.monotonic() - started))

    monkeypatch.setattr(timeouts.logger, "warning", capture)

    async def slow_stream():
        await asyncio.sleep(0.4)
        yield "first"

    async for _ in iter_with_stream_idle_timeout(
        slow_stream(), timeout_s=5.0, slow_first_byte_s=0.05
    ):
        events.append(("event", time.monotonic() - started))

    kinds = [kind for kind, _ in events]
    assert kinds == ["warning", "event"]
    # The point of the change: the warning lands while the request is still
    # waiting, not after the slow answer finally shows up.
    assert events[0][1] < 0.3
    assert events[1][1] >= 0.35


@pytest.mark.asyncio
async def test_a_stream_that_never_starts_warns_before_the_idle_error(monkeypatch):
    warnings: list[str] = []
    monkeypatch.setattr(
        timeouts.logger, "warning", lambda message, *args: warnings.append(message)
    )

    async def stalled():
        await asyncio.sleep(5)
        yield 1

    with pytest.raises(timeouts.StreamIdleTimeoutError):
        async for _ in iter_with_stream_idle_timeout(
            stalled(), timeout_s=0.2, slow_first_byte_s=0.05
        ):
            pass

    # Previously the warning only ran after the first item arrived, so this
    # stream died silently.
    assert warnings and "Slow first stream event" in warnings[0]


@pytest.mark.asyncio
async def test_the_env_var_can_disable_the_warning_end_to_end(monkeypatch):
    warnings: list[str] = []
    monkeypatch.setattr(
        timeouts.logger, "warning", lambda message, *args: warnings.append(message)
    )
    monkeypatch.setenv("DEEPCODE_SLOW_FIRST_BYTE_S", "0")

    async def stream():
        await asyncio.sleep(0.08)
        yield "first"

    seen = [
        item async for item in iter_with_stream_idle_timeout(stream(), timeout_s=5.0)
    ]

    assert seen == ["first"]
    assert warnings == []


@pytest.mark.asyncio
async def test_a_fast_first_event_does_not_warn(monkeypatch):
    warnings: list[str] = []
    monkeypatch.setattr(
        timeouts.logger, "warning", lambda *args, **kwargs: warnings.append(args)
    )

    async def stream():
        yield 1

    _ = [item async for item in iter_with_stream_idle_timeout(stream(), timeout_s=5.0)]

    assert warnings == []


@pytest.mark.asyncio
async def test_a_disabled_warning_never_logs(monkeypatch):
    warnings: list[str] = []
    monkeypatch.setattr(
        timeouts.logger, "warning", lambda *args, **kwargs: warnings.append(args)
    )

    async def stream():
        await asyncio.sleep(0.02)
        yield 1

    _ = [
        item
        async for item in iter_with_stream_idle_timeout(
            stream(), timeout_s=5.0, slow_first_byte_s=0
        )
    ]

    assert warnings == []


@pytest.mark.asyncio
async def test_the_idle_deadline_still_aborts():
    async def stalled():
        await asyncio.sleep(1)
        yield 1

    with pytest.raises(timeouts.StreamIdleTimeoutError):
        async for _ in iter_with_stream_idle_timeout(
            stalled(), timeout_s=0.05, slow_first_byte_s=0
        ):
            pass
