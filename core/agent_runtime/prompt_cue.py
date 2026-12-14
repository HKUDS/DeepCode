"""An optional working-style section for the system prompt.

Some models wander less when they are told how to work in so many words:
take the task step by step, check a claim with a tool before making it, keep
the final answer short. DeepCode adds no such section unless
``DEEPCODE_PROMPT_CUE`` is switched on, so a request is the same as before
when the variable is not set.

The section belongs to the system prompt, which is assembled once when a
Session is built. That keeps it the same text in the same place on every
request that carries the system prompt, so nothing a provider could reuse
from its cache is displaced by it.

It is for Sessions whose answers are read. A caller that parses what the
model returns should leave it out: the section asks for prose about each step.
"""

from __future__ import annotations

import os

PROMPT_CUE_ENV_VAR = "DEEPCODE_PROMPT_CUE"

_TRUTHY = frozenset({"1", "true", "yes", "on"})

PROMPT_CUE_SECTION = (
    "## Stepwise work\n\n"
    "Work stepwise: say in one short line what each step is before you take "
    "it (a step, not every tool call), use the available tools to verify "
    "claims before asserting them, and keep the final answer tight — no "
    "restating the task, no filler. If you rely on a memory note or a tool "
    "result, say which one."
)


def prompt_cue_enabled() -> bool:
    """Whether ``DEEPCODE_PROMPT_CUE`` switches the section on (default off)."""
    return os.environ.get(PROMPT_CUE_ENV_VAR, "").strip().lower() in _TRUTHY


__all__ = [
    "PROMPT_CUE_ENV_VAR",
    "PROMPT_CUE_SECTION",
    "prompt_cue_enabled",
]
