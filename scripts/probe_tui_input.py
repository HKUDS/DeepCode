"""Check the interactive DeepCode prompt without a service or saved history.

Run `python -m scripts.probe_tui_input` in the affected terminal. Commit 中文
with the IME, append z, press Backspace twice, then Ctrl+U. Repeat with paste.
Compare the visible line with the counters below it. Enter ends the probe.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from unittest.mock import patch

from prompt_toolkit.history import DummyHistory
from prompt_toolkit.keys import Keys

from cli.tui import input as tui_input


async def probe() -> str:
    counts = Counter()

    def status() -> str:
        doc = session.default_buffer.document
        controls = sum(ord(c) < 32 or ord(c) == 127 for c in doc.text)
        return (
            f"chars={len(doc.text)} cursor={doc.cursor_position} "
            f"backspace={counts[Keys.Backspace]} ctrl-u={counts[Keys.ControlU]} "
            f"paste={counts[Keys.BracketedPaste]} controls={controls}"
        )

    with patch.object(tui_input, "_open_history", return_value=DummyHistory()):
        reader = tui_input.InputReader(".", status_provider=status)
    session = reader._prompt_session
    if session is None:
        raise SystemExit("Run this probe at an interactive prompt.")
    session.app.erase_when_done = True
    source = session.app.input
    read_keys = source.read_keys

    def observe():
        # Count only the edit and paste events. Never retain printable keys.
        keys = read_keys()
        for event in keys:
            if event.key in (Keys.Backspace, Keys.ControlU, Keys.BracketedPaste):
                counts[event.key] += 1
        return keys

    with patch.object(source, "read_keys", observe):
        await reader.read()
    return status()


if __name__ == "__main__":
    print("Use sample text only. Press Enter to finish without sending it.")
    try:
        print(asyncio.run(probe()))
    except tui_input.InputInterrupted:
        pass
