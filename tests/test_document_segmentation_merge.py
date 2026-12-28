"""Regression cover for block merging in the algorithm-preserving strategy.

``_merge_related_content_blocks`` sorts blocks by start position only, so a
block can be nested inside the one before it (an ``Algorithm 1`` block that
runs to the end of the paper contains the concept and formula blocks found
inside it). Merging used to take the *next* block's end position, which cut
the merged block short and dropped the rest of the paper from every segment.
"""

from __future__ import annotations

import asyncio
import json

import tools.document_segmentation_server as dss

_FILLER = (
    "The encoder maps each token to a hidden state and the decoder attends over them. "
) * 6

_PAPER = f"""# Abstract

{_FILLER}

# Method

{_FILLER}

Algorithm 1: Training loop
Input: dataset D, learning rate eta
for each epoch e in 1..E do
    sample a minibatch B from D
    compute loss L on B
    update parameters with eta
end for
Output: trained parameters

We define the score as the dot product of query and key, scaled by the dimension.

# Experiments

{_FILLER}

{_FILLER}

We train with AdamW, learning rate 3e-4, batch size 256, weight decay 0.1.

{_FILLER}
"""


def _block(start: int, end: int, content_type: str, text: str) -> dict:
    return {
        "start_pos": start,
        "end_pos": end,
        "content": text[start:end],
        "title": content_type,
        "importance_score": 0.9,
        "content_type": content_type,
    }


def test_merge_keeps_end_of_enclosing_block() -> None:
    text = "x" * 2000
    segmenter = dss.DocumentSegmenter()
    outer = _block(100, 2000, "algorithm", text)
    inner = _block(200, 600, "concept", text)

    merged = segmenter._merge_related_content_blocks([outer], [inner], [], text)

    assert len(merged) == 1
    assert merged[0]["start_pos"] == 100
    assert merged[0]["end_pos"] == 2000
    assert merged[0]["content"] == text[100:2000]


def test_merged_blocks_cover_every_input_block() -> None:
    segmenter = dss.DocumentSegmenter()
    blocks = (
        segmenter._identify_algorithm_blocks(_PAPER)
        + segmenter._identify_concept_groups(_PAPER)
        + segmenter._identify_formula_chains(_PAPER)
    )
    assert blocks, "fixture must produce candidate blocks"

    merged = segmenter._merge_related_content_blocks(
        segmenter._identify_algorithm_blocks(_PAPER),
        segmenter._identify_concept_groups(_PAPER),
        segmenter._identify_formula_chains(_PAPER),
        _PAPER,
    )

    for block in blocks:
        assert any(
            m["start_pos"] <= block["start_pos"] and block["end_pos"] <= m["end_pos"]
            for m in merged
        ), f"block {block['start_pos']}-{block['end_pos']} lost by merging"


def test_algorithm_strategy_keeps_text_after_algorithm(tmp_path) -> None:
    (tmp_path / "paper.md").write_text(_PAPER, encoding="utf-8")

    result = json.loads(
        asyncio.run(dss.analyze_and_segment_document(str(tmp_path), force_refresh=True))
    )
    assert result["status"] == "success"
    assert result["segmentation_strategy"] == "algorithm_preserve_integrity"

    index = json.loads(
        (tmp_path / "document_segments" / "document_index.json").read_text(
            encoding="utf-8"
        )
    )
    joined = "\n".join(segment["content"] for segment in index["segments"])
    assert "Algorithm 1: Training loop" in joined
    assert "batch size 256, weight decay 0.1" in joined
