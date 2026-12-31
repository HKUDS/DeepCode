"""``sleep`` — wait without holding a shell or a subprocess.

``Bash(sleep 30)`` burns a shell process, a sandbox slot, and on some hosts a
visible terminal. A tool that simply awaits is interruptible, costs nothing,
and can run alongside other read-only calls. The description states the real
trade-off: each wake-up still costs an API call, and a provider's prefix cache
expires after a few minutes of inactivity, so sleeping past that point makes
the next request pay full price.
"""

from __future__ import annotations

import asyncio
from typing import Any

from core.agent_runtime.tools.base import Tool, tool_parameters

_MAX_SLEEP_S = 300.0


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "duration_s": {
                "type": "number",
                "description": (
                    "Seconds to wait (default 5, max "
                    f"{int(_MAX_SLEEP_S)}). The user can interrupt it."
                ),
            },
            "reason": {
                "type": "string",
                "description": "Optional one-line reason shown to the user.",
            },
        },
        "required": [],
    }
)
class SleepTool(Tool):
    """Wait for a bounded duration without spawning a process."""

    @property
    def name(self) -> str:
        return "sleep"

    @property
    def description(self) -> str:
        return (
            "Wait for a specified duration. The user can interrupt the sleep "
            "at any time. Use this when you are waiting for something (a "
            "build, a background shell, a rate limit) or when told to rest. "
            "Prefer this over `bash` with `sleep`: it does not hold a shell "
            "process and can run alongside other read-only tools. Each "
            "wake-up costs an API call, and the provider's prompt cache "
            "expires after a few minutes of inactivity — balance accordingly."
        )

    @property
    def read_only(self) -> bool:
        return True

    async def execute(self, **kwargs: Any) -> Any:
        try:
            duration = float(kwargs.get("duration_s") or 5)
        except (TypeError, ValueError):
            duration = 5.0
        duration = max(0.0, min(duration, _MAX_SLEEP_S))
        reason = str(kwargs.get("reason") or "").strip()
        if duration == 0:
            return "Slept 0s."
        await asyncio.sleep(duration)
        suffix = f" ({reason})" if reason else ""
        return f"Slept {duration:g}s{suffix}."


__all__ = ["SleepTool"]
