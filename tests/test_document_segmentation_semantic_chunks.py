"""Regression cover for the ``semantic_chunking_enhanced`` strategy.

Chunks are cut at the end of every paragraph longer than 100 characters, and a
chunk of 200 characters or less was skipped while the cursor still moved past
it. A standalone paragraph of 101-200 characters (a hyperparameter sentence,
an equation line, a short result) therefore ended up in no segment at all.
"""

from __future__ import annotations

import asyncio
import json

import tools.document_segmentation_server as dss

_BODY = (
    "This section discusses the observed behaviour of the system on the "
    "benchmark data in detail. "
) * 5
_SHORT = (
    "We use a batch size of 512, a learning rate of 2e-4, and train for 90 "
    "epochs on 8 GPUs with mixed precision."
)
_SHORT_TAIL = "Code and checkpoints will be released upon publication of this paper, together with all training logs."


def _paper(sections: int = 17) -> str:
    parts: list[str] = []
    for i in range(1, sections + 1):
        parts += [f"## {i} Discussion part {i}", _BODY, _BODY]
        if i == 4:
            parts.append(_SHORT)
    parts.append(_SHORT_TAIL)
    return "\n\n".join(parts)


def test_short_paragraphs_are_kept_in_some_chunk() -> None:
    content = _paper()
    assert 100 < len(_SHORT) <= 200
    assert 100 < len(_SHORT_TAIL) <= 200

    segments = dss.DocumentSegmenter()._segment_by_enhanced_semantic_chunks(content)

    joined = "\n".join(segment.content for segment in segments)
    for paragraph in content.split("\n\n"):
        assert paragraph.strip() in joined, f"dropped: {paragraph[:60]!r}"


def test_chunk_offsets_tile_the_document() -> None:
    content = _paper()
    segments = dss.DocumentSegmenter()._segment_by_enhanced_semantic_chunks(content)

    assert segments
    assert segments[0].char_start == 0
    assert segments[-1].char_end == len(content)
    for prev, nxt in zip(segments, segments[1:]):
        assert prev.char_end == nxt.char_start
    for segment in segments:
        assert segment.content == content[segment.char_start : segment.char_end]


def test_long_paper_index_keeps_short_paragraph(tmp_path) -> None:
    (tmp_path / "paper.md").write_text(_paper(), encoding="utf-8")

    result = json.loads(
        asyncio.run(dss.analyze_and_segment_document(str(tmp_path), force_refresh=True))
    )
    assert result["status"] == "success"
    assert result["segmentation_strategy"] == "semantic_chunking_enhanced"

    index = json.loads(
        (tmp_path / "document_segments" / "document_index.json").read_text(
            encoding="utf-8"
        )
    )
    assert any(_SHORT in segment["content"] for segment in index["segments"])
