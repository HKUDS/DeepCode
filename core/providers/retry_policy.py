"""Retry policy for transient provider failures.

Two behaviours here were reconstructed from the shipped coding-agent CLI's
retry loop (its bundle exposes the constants and the arithmetic):

* **Exponential backoff with jitter.** ``min(500ms * 2^(attempt-1), 32s)``
  plus up to 25% jitter. Jitter matters on a shared provider: without it every
  client that failed at the same moment retries at the same moment.
* **A refusal to sleep for an unreasonable ``Retry-After``.** A server may ask
  for an hour. Sleeping that silently looks like a hang, so the delay is
  honoured only up to a cap; beyond it the failure is surfaced to the user.
  Persistent (long-running) mode keeps the cap but does not give up.

It also carries the **context-overflow adjustment**. Providers reject a
request whose ``input + max_tokens`` exceeds the window with a message naming
the three numbers. Retrying unchanged fails forever; the right move is to
shrink ``max_tokens`` to what actually fits and retry once. Without this an
agent with a large history cannot answer at all, even though there is room
for a short reply.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass

__all__ = [
    "BackoffDecision",
    "compute_backoff",
    "context_overflow_adjustment",
    "decide_delay",
]

# The shipped CLI's constants: 500 ms base, 32 s ceiling, 25% jitter.
_BASE_DELAY_S = 0.5
_CEILING_S = 32.0
_JITTER = 0.25

# An output budget below this is not worth a round-trip: the reply would be
# truncated at the first sentence.
_MIN_OUTPUT_TOKENS = 3_000
# Leave room for whatever the provider wraps around the message list.
_TOKEN_SAFETY_MARGIN = 3

# Anthropic: "input length and `max_tokens` exceed context limit: 180000 + 4096 > 200000"
_ANTHROPIC_OVERFLOW = re.compile(
    r"input length and [`'\"]?max_tokens[`'\"]? exceed context limit:\s*"
    r"(\d+)\s*\+\s*(\d+)\s*>\s*(\d+)",
    re.IGNORECASE,
)
# OpenAI-compatible: "maximum context length is N tokens ... you requested M
# tokens ... K tokens in the messages".
_OPENAI_OVERFLOW = re.compile(
    r"maximum context length is\s*(\d+)\s*tokens.*?"
    r"(?:requested|you requested)\s*(\d+)\s*tokens.*?"
    r"(\d+)\s*(?:in the messages|tokens in the messages)",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True, slots=True)
class BackoffDecision:
    """What to do before the next attempt."""

    wait_s: float
    give_up: bool = False
    message: str = ""


def compute_backoff(
    attempt: int,
    *,
    retry_after: float | None = None,
    base: float = _BASE_DELAY_S,
    ceiling: float = _CEILING_S,
    jitter: float = _JITTER,
    rng: random.Random | None = None,
) -> float:
    """Delay before attempt ``attempt`` (1-based), honouring ``retry_after``.

    A server-supplied delay wins over the computed one, but never shortens it:
    the server knows its own load, and the computed value is the floor.
    """
    step = max(1, int(attempt))
    computed = min(base * (2 ** (step - 1)), ceiling)
    random_source = rng or random
    jittered = computed + random_source.random() * jitter * computed
    if retry_after is not None and retry_after > 0:
        return max(float(retry_after), jittered)
    return jittered


def decide_delay(
    delay: float,
    *,
    persistent: bool,
    cap: float = 60.0,
) -> BackoffDecision:
    """Honour ``delay`` up to ``cap``; beyond it, surface rather than sleep.

    In persistent mode the wait is clamped and the retry continues: the caller
    asked for a long-running loop, so a long wait is expected. Otherwise a
    wait beyond the cap is reported, because a silent hour looks like a hang.
    """
    if delay <= cap:
        return BackoffDecision(wait_s=max(0.0, delay))
    if persistent:
        return BackoffDecision(wait_s=cap)
    return BackoffDecision(
        wait_s=0.0,
        give_up=True,
        message=(
            f"The provider asked to retry after {int(round(delay))}s, beyond the "
            f"{int(cap)}s limit this client will wait silently. "
            "Retry later, or switch models."
        ),
    )


def context_overflow_adjustment(
    error_text: str | None,
    *,
    thinking_budget: int = 0,
) -> int | None:
    """The ``max_tokens`` that would fit, or ``None`` when the error is not one.

    Returns ``None`` both when the message does not describe an overflow and
    when the window is too small to hold a useful reply: retrying with a
    handful of tokens is worse than reporting the failure.
    """
    if not error_text:
        return None
    text = str(error_text)

    match = _ANTHROPIC_OVERFLOW.search(text)
    if match is not None:
        input_tokens, _requested, limit = (int(group) for group in match.groups())
    else:
        match = _OPENAI_OVERFLOW.search(text)
        if match is None:
            return None
        limit, _requested, input_tokens = (int(group) for group in match.groups())

    available = limit - input_tokens - _TOKEN_SAFETY_MARGIN
    if available < _MIN_OUTPUT_TOKENS:
        return None
    # A thinking budget is spent before the visible reply, so the budget has
    # to fit inside the same window.
    return max(_MIN_OUTPUT_TOKENS, available, thinking_budget + 1)
