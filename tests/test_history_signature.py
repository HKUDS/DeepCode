"""History signatures must see through content blocks and ignore cache markers."""

from __future__ import annotations

from core.agent_runtime import helpers as helpers_module
from core.agent_runtime.helpers import history_signature


def _shape(messages):
    return history_signature(messages)


def test_plain_string_content_is_measured():
    signature = _shape([{"role": "user", "content": "hello"}])

    assert signature == (("user", 5),)


def test_block_content_is_measured_by_its_text():
    as_string = _shape([{"role": "user", "content": "hello"}])
    as_blocks = _shape(
        [{"role": "user", "content": [{"type": "text", "text": "hello"}]}]
    )

    # A provider that rewrites a string into blocks must not look like a
    # rewrite of the conversation.
    assert as_blocks == as_string


def test_cache_control_does_not_change_the_signature():
    plain = _shape([{"role": "user", "content": [{"type": "text", "text": "hello"}]}])
    marked = _shape(
        [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "hello",
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
            }
        ]
    )

    assert marked == plain


def test_moving_a_cache_breakpoint_does_not_change_the_signature():
    first = _shape(
        [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "a",
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
            },
            {"role": "user", "content": [{"type": "text", "text": "b"}]},
        ]
    )
    second = _shape(
        [
            {"role": "user", "content": [{"type": "text", "text": "a"}]},
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "b",
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
            },
        ]
    )

    assert first == second


def test_changing_text_inside_a_block_changes_the_signature():
    before = _shape([{"role": "user", "content": [{"type": "text", "text": "a"}]}])
    after = _shape([{"role": "user", "content": [{"type": "text", "text": "abc"}]}])

    assert before != after


def test_image_blocks_contribute_their_size():
    small = _shape(
        [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "look"},
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/png;base64,AA"},
                    },
                ],
            }
        ]
    )
    large = _shape(
        [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "look"},
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/png;base64," + "A" * 500},
                    },
                ],
            }
        ]
    )

    assert small != large


def test_system_messages_are_excluded():
    with_system = _shape(
        [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hi"},
        ]
    )

    assert with_system == (("user", 2),)


def test_append_is_visible_as_a_longer_signature():
    base = [{"role": "user", "content": "one"}]
    extended = [*base, {"role": "assistant", "content": "two"}]

    assert _shape(extended)[:1] == _shape(base)
    assert len(_shape(extended)) == len(_shape(base)) + 1


def test_an_image_block_is_measured_without_serializing_it(monkeypatch):
    # The signature runs on every request, and inline images are large. Summing
    # string lengths keeps this cheap; a json.dumps round-trip per image would
    # spend real time rebuilding data that is already in memory.
    class NoSerialization:
        def __getattr__(self, name):
            raise AssertionError(f"history_signature serialized via json.{name}")

    monkeypatch.setattr(helpers_module, "json", NoSerialization())

    signature = _shape(
        [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "look"},
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/png;base64,AAAA"},
                    },
                ],
            }
        ]
    )

    assert signature[0][0] == "user"
    assert signature[0][1] > len("look")


def test_a_same_size_replacement_keeps_the_signature():
    # Documented limitation: this is a length, not a fingerprint. Pinning it
    # here keeps a later "fix" from turning the hot path into a hash of every
    # message without the trade-off being reconsidered.
    before = _shape([{"role": "user", "content": [{"type": "text", "text": "abc"}]}])
    after = _shape([{"role": "user", "content": [{"type": "text", "text": "xyz"}]}])

    assert before == after


def test_non_string_values_contribute_nothing():
    with_numbers = _shape(
        [
            {
                "role": "user",
                "content": [{"type": "text", "text": "hi", "cache_hit": 7}],
            }
        ]
    )

    assert with_numbers == (("user", 2),)
