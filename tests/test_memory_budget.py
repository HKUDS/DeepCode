"""Instruction injection scales with the window instead of a flat 8k cap."""

from __future__ import annotations

from core.harness.memory import (
    _MAX_INJECT_CHARS,
    memory_dir,
    memory_index,
    memory_inject_budget,
    system_preamble,
)


def test_an_unknown_window_keeps_the_historical_cap():
    assert memory_inject_budget(None) == _MAX_INJECT_CHARS
    assert memory_inject_budget(0) == _MAX_INJECT_CHARS
    assert memory_inject_budget(-1) == _MAX_INJECT_CHARS


def test_a_200k_window_gets_forty_thousand_characters():
    # 200k tokens * 5% * 4 chars = 40k, which is also the floor.
    assert memory_inject_budget(200_000) == 40_000


def test_a_large_window_scales_beyond_the_floor():
    assert memory_inject_budget(1_000_000) == 200_000


def test_a_small_window_never_drops_below_the_floor():
    assert memory_inject_budget(32_000) == 40_000


def _write_index(workspace, body: str) -> None:
    root = memory_dir(workspace)
    root.mkdir(parents=True, exist_ok=True)
    (root / "MEMORY.md").write_text(body, encoding="utf-8")


def test_the_default_cap_still_truncates(tmp_path):
    _write_index(tmp_path, "x" * 20_000)

    injected = memory_index(tmp_path)

    assert "x" * 9_000 not in injected


def test_a_known_window_keeps_more_of_the_index(tmp_path):
    _write_index(tmp_path, "x" * 20_000)

    injected = memory_index(tmp_path, max_chars=40_000)

    assert "x" * 15_000 in injected


def test_the_preamble_threads_the_budget(tmp_path, monkeypatch):
    seen: list[int] = []
    from core.harness import memory as memory_module

    original = memory_module.memory_index

    def capture(workspace, *, max_chars=_MAX_INJECT_CHARS):
        seen.append(max_chars)
        return original(workspace, max_chars=max_chars)

    monkeypatch.setattr(memory_module, "memory_index", capture)

    system_preamble(tmp_path, context_window_tokens=200_000)
    system_preamble(tmp_path)

    assert seen == [40_000, _MAX_INJECT_CHARS]
