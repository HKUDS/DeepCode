"""Retry policy: backoff shape, delay refusal, context-overflow adjustment."""

from __future__ import annotations

import random

import pytest

from core.providers.retry_policy import (
    compute_backoff,
    context_overflow_adjustment,
    decide_delay,
)


def _rng():
    # Deterministic jitter: always the maximum (0.25).
    class _Fixed(random.Random):
        def random(self) -> float:
            return 1.0

    return _Fixed()


def test_backoff_doubles_and_caps():
    delays = [compute_backoff(n, rng=_rng()) for n in range(1, 9)]

    assert delays[0] == pytest.approx(0.625)  # 500ms + 25%
    assert delays[1] == pytest.approx(1.25)
    assert delays[2] == pytest.approx(2.5)
    assert delays[3] == pytest.approx(5.0)
    assert all(delay <= 40.0 for delay in delays)
    assert delays[-1] == pytest.approx(40.0)  # 32s ceiling + 25%


def test_retry_after_wins_but_never_shortens_the_computed_floor():
    assert compute_backoff(5, retry_after=30.0, rng=_rng()) == pytest.approx(30.0)
    assert compute_backoff(1, retry_after=0.1, rng=_rng()) == pytest.approx(0.625)


def test_zero_or_negative_retry_after_is_ignored():
    assert compute_backoff(1, retry_after=0.0, rng=_rng()) == pytest.approx(0.625)
    assert compute_backoff(1, retry_after=-5.0, rng=_rng()) == pytest.approx(0.625)


def test_jitter_stays_within_the_band():
    values = {compute_backoff(1) for _ in range(50)}
    assert all(0.5 <= value <= 0.625 + 1e-9 for value in values)
    assert len(values) > 1, "jitter must actually vary between attempts"


def test_short_delays_are_waited_for():
    decision = decide_delay(5.0, persistent=False)
    assert decision.give_up is False
    assert decision.wait_s == 5.0


def test_an_hour_long_retry_after_is_surfaced_not_slept():
    decision = decide_delay(3600.0, persistent=False)

    assert decision.give_up is True
    assert "3600s" in decision.message
    assert "switch models" in decision.message


def test_persistent_mode_clamps_instead_of_giving_up():
    decision = decide_delay(3600.0, persistent=True, cap=60.0)

    assert decision.give_up is False
    assert decision.wait_s == 60.0


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        # input 180000 + requested 4096 > limit 200000 -> 200000-180000-3
        (
            "input length and `max_tokens` exceed context limit: 180000 + 4096 > 200000",
            19_997,
        ),
        # A small window: 10000 - 8500 - 3 = 1497 < 3000 floor -> refuse.
        (
            "input length and `max_tokens` exceed context limit: 8500 + 4096 > 10000",
            None,
        ),
        (
            "This model's maximum context length is 128000 tokens. However, "
            "you requested 4096 tokens and 120000 tokens in the messages.",
            128000 - 120000 - 3,
        ),
        ("some unrelated error", None),
        ("", None),
        (None, None),
    ],
)
def test_context_overflow_parsing(message, expected):
    assert context_overflow_adjustment(message) == expected


def test_context_overflow_never_returns_less_than_the_floor():
    # 200000 - 199000 - 3 = 997 < 3000 -> None (not worth a round-trip)
    assert (
        context_overflow_adjustment(
            "input length and `max_tokens` exceed context limit: 199000 + 4096 > 200000"
        )
        is None
    )


def test_thinking_budget_must_fit_inside_the_window():
    adjusted = context_overflow_adjustment(
        "input length and `max_tokens` exceed context limit: 100000 + 4096 > 200000",
        thinking_budget=120_000,
    )
    assert adjusted == 120_001


def test_accounting_for_tool_protocol_overhead():
    # The safety margin is what keeps the retried request just inside the
    # window instead of tripping the same error again.
    adjusted = context_overflow_adjustment(
        "input length and `max_tokens` exceed context limit: 100000 + 4096 > 200000"
    )
    assert adjusted is not None
    assert 100000 + adjusted <= 200000
