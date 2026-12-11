"""Head+tail previews keep both ends and count the omission."""

from __future__ import annotations

import re

from core.agent_runtime.helpers import head_tail_preview, truncate_text


def test_small_text_is_unchanged():
    assert head_tail_preview("short", 100) == "short"


def test_both_ends_survive_and_the_byte_count_is_exact():
    head = "HEAD-MARKER\n"
    tail = "\nTAIL-MARKER"
    body = "x" * 100_000
    text = head + body + tail
    cap = 1_000

    preview = head_tail_preview(text, cap)

    assert len(preview) <= cap
    assert preview.startswith("HEAD-MARKER")
    assert preview.endswith("TAIL-MARKER")
    match = re.search(r"\((\d+) bytes omitted\)", preview)
    assert match is not None
    omitted = int(match.group(1))
    head_part, rest = preview.split("\n... (", 1)
    _, tail_part = rest.split(") ...\n", 1)
    kept_bytes = len(head_part.encode("utf-8")) + len(tail_part.encode("utf-8"))
    assert omitted == len(text.encode("utf-8")) - kept_bytes
    assert omitted > 0


def test_truncate_text_uses_the_same_preview():
    text = "A" * 500 + "B" * 500
    rendered = truncate_text(text, 100)
    assert rendered.startswith("A")
    assert rendered.endswith("B")
    assert "bytes omitted" in rendered
