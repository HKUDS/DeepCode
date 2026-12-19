"""Image and PDF reading through the native read tool (Claude-Code parity)."""

from __future__ import annotations

import base64
import io

import pytest
from PIL import Image

from core.agent_runtime.runner import AgentRunner, AgentRunSpec, _TurnMedia
from core.agent_runtime.tools.base import ToolResult
from core.agent_runtime.tools.registry import ToolRegistry
from core.harness.tools.files import ReadTool
from core.harness.tools.media import (
    MAX_IMAGE_EDGE,
    parse_page_selection,
    read_image,
)


def _pymupdf():
    return pytest.importorskip("pymupdf")


def _png_bytes(width: int = 64, height: int = 32, color=(200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _image_block_payload(block: dict) -> tuple[str, bytes]:
    url = block["image_url"]["url"]
    mime, _, data = url.partition(";base64,")
    return mime.removeprefix("data:"), base64.b64decode(data)


def test_read_image_attaches_pixels_with_metadata(tmp_path):
    path = tmp_path / "shot.png"
    path.write_bytes(_png_bytes())

    result = read_image(path, display_path="shot.png")

    assert isinstance(result, ToolResult)
    assert "shot.png" in result and "PNG" in result
    assert len(result.attachments) == 1
    mime, payload = _image_block_payload(result.attachments[0])
    assert mime == "image/png"
    with Image.open(io.BytesIO(payload)) as image:
        assert image.size == (64, 32)
    assert result.metadata["width"] == 64
    assert result.metadata["height"] == 32


def test_read_image_downscales_to_edge_cap(tmp_path):
    path = tmp_path / "wide.png"
    path.write_bytes(_png_bytes(3000, 1000))

    result = read_image(path, display_path="wide.png")

    _mime, payload = _image_block_payload(result.attachments[0])
    with Image.open(io.BytesIO(payload)) as image:
        assert max(image.size) == MAX_IMAGE_EDGE
        assert image.size[0] > image.size[1]
    assert "scaled to" in result


def test_read_image_keeps_transparency_as_png(tmp_path):
    buffer = io.BytesIO()
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(buffer, format="PNG")
    path = tmp_path / "alpha.png"
    path.write_bytes(buffer.getvalue())

    result = read_image(path, display_path="alpha.png")

    mime, _ = _image_block_payload(result.attachments[0])
    assert mime == "image/png"


def test_broken_image_is_an_error_result(tmp_path):
    path = tmp_path / "broken.png"
    path.write_bytes(b"not really a png")

    result = read_image(path, display_path="broken.png")

    assert result.is_error
    assert result.attachments == ()


def test_read_tool_sniffs_image_without_an_extension(tmp_path):
    path = tmp_path / "picture.dat"
    path.write_bytes(_png_bytes())
    tool = ReadTool(str(tmp_path))

    result = tool._read("picture.dat", 1, 2000)

    assert isinstance(result, ToolResult)
    assert result.is_error is False
    assert len(result.attachments) == 1


def test_read_tool_still_reads_text_files_as_text(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("hello\nworld\n", encoding="utf-8")
    tool = ReadTool(str(tmp_path))

    result = tool._read("notes.txt", 1, 2000)

    assert isinstance(result, str) and not isinstance(result, ToolResult)
    assert "1: hello" in result


def test_parse_page_selection_forms():
    assert parse_page_selection(None, 3) == [1, 2, 3]
    assert parse_page_selection("2", 5) == [2]
    assert parse_page_selection("1-3", 5) == [1, 2, 3]
    assert parse_page_selection("5,1-2", 5) == [1, 2, 5]
    assert parse_page_selection("3-1", 5) == [1, 2, 3]
    assert parse_page_selection("1-99", 3) == [1, 2, 3]
    with pytest.raises(ValueError):
        parse_page_selection("9", 3)
    with pytest.raises(ValueError):
        parse_page_selection("abc", 3)


def _text_pdf(path, pages: int = 2) -> None:
    pymupdf = _pymupdf()
    document = pymupdf.open()
    for number in range(1, pages + 1):
        page = document.new_page()
        page.insert_text((72, 72), f"Page {number} content marker")
    document.save(path)
    document.close()


def test_read_tool_extracts_pdf_text_and_honours_pages(tmp_path):
    path = tmp_path / "doc.pdf"
    _text_pdf(path, pages=3)
    tool = ReadTool(str(tmp_path))

    result = tool._read("doc.pdf", 1, 2000, "2")

    assert isinstance(result, ToolResult)
    assert not result.is_error
    assert "Page 2 content marker" in result
    assert "Page 1 content marker" not in result
    assert result.metadata["pages"] == [2]
    assert result.metadata["page_count"] == 3


def test_read_tool_renders_textless_pdf_page_as_image(tmp_path):
    pymupdf = _pymupdf()
    image_path = tmp_path / "plate.png"
    image_path.write_bytes(_png_bytes(200, 100))
    path = tmp_path / "scan.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_image(pymupdf.Rect(48, 48, 448, 648), filename=str(image_path))
    document.save(path)
    document.close()
    tool = ReadTool(str(tmp_path))

    result = tool._read("scan.pdf", 1, 2000)

    assert isinstance(result, ToolResult)
    assert not result.is_error
    assert len(result.attachments) == 1
    mime, payload = _image_block_payload(result.attachments[0])
    assert mime == "image/png"
    assert payload.startswith(b"\x89PNG")


def test_read_tool_reports_encrypted_pdf(tmp_path):
    pymupdf = _pymupdf()
    path = tmp_path / "locked.pdf"
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "secret")
    document.save(
        path,
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="hunter2",
        owner_pw="hunter2",
    )
    document.close()
    tool = ReadTool(str(tmp_path))

    result = tool._read("locked.pdf", 1, 2000)

    assert isinstance(result, ToolResult)
    assert result.is_error
    assert "password-protected" in result


def test_invalid_page_selection_is_an_error_result(tmp_path):
    path = tmp_path / "doc.pdf"
    _text_pdf(path, pages=2)
    tool = ReadTool(str(tmp_path))

    result = tool._read("doc.pdf", 1, 2000, "7")

    assert isinstance(result, ToolResult)
    assert result.is_error


def _image_attachment(size: int = 100) -> dict:
    return {
        "type": "image_url",
        "image_url": {"url": f"data:image/png;base64,{'A' * size}"},
    }


def test_turn_media_builds_one_user_message_and_evicts_oldest():
    media = _TurnMedia()
    for index in range(10):
        media.add([ToolResult("ok", attachments=[_image_attachment()])])

    message = media.message()

    assert message is not None
    assert message["role"] == "user"
    assert message["content"][0]["type"] == "text"
    images = [block for block in message["content"][1:] if block["type"] == "image_url"]
    assert len(images) == 8
    assert "2 earlier image(s)" in message["content"][0]["text"]


def test_turn_media_is_empty_without_attachments():
    media = _TurnMedia()
    media.add([ToolResult("plain text")])

    assert media.message() is None


def test_turn_media_omits_images_for_a_text_only_model_and_says_so():
    # A tool returning a screenshot must not abort an otherwise valid turn on
    # a text-only model; the model gets the textual result plus a note.
    media = _TurnMedia(accepts_images=False)
    media.add([ToolResult("Read image shot.png", attachments=[_image_attachment()])])

    message = media.message()

    assert message is not None
    assert [block["type"] for block in message["content"]] == ["text"]
    assert "not attached" in message["content"][0]["text"]
    assert "1 image(s)" in message["content"][0]["text"]


def test_turn_media_text_only_models_ignore_plain_results():
    media = _TurnMedia(accepts_images=False)
    media.add([ToolResult("plain text")])

    assert media.message() is None


def _stub_provider(**attributes):
    from core.providers.base import LLMProvider

    class _StubProvider(LLMProvider):
        async def chat(self, messages, tools=None, **kwargs):
            raise AssertionError("not called")

        def get_default_model(self) -> str:
            return "stub"

    provider = _StubProvider()
    for name, value in attributes.items():
        setattr(provider, name, value)
    return provider


def test_provider_without_a_modality_claim_keeps_old_behaviour():
    provider = _stub_provider()
    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,AAAA"},
                }
            ],
        }
    ]

    provider.validate_request_capabilities(messages, None)  # no raise


class _DummyProvider:
    def __init__(self) -> None:
        self.calls = []


def test_anthropic_conversion_turns_data_url_into_an_image_block():
    pytest.importorskip("anthropic")
    from core.providers.anthropic import AnthropicProvider

    # Static conversion: no client needed (and constructing one wants network
    # credentials this test has no business using).
    block = AnthropicProvider._convert_image_block(_image_attachment())

    assert block == {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/png",
            "data": "A" * 100,
        },
    }


@pytest.mark.asyncio
async def test_runner_attaches_tool_media_to_the_next_request():
    from core.agent_runtime.tools.base import Tool, tool_parameters
    from core.providers.base import LLMResponse, ToolCallRequest

    @tool_parameters({"type": "object", "properties": {}, "required": []})
    class _ShotTool(Tool):
        @property
        def name(self) -> str:
            return "shot"

        @property
        def description(self) -> str:
            return "Return a screenshot."

        async def execute(self, **kwargs):
            return ToolResult("shot taken", attachments=[_image_attachment()])

    class _Provider:
        def __init__(self) -> None:
            self.requests: list[list[dict]] = []

        def get_default_model(self) -> str:
            return "test-model"

        async def chat_with_retry(self, **kwargs):
            self.requests.append(kwargs["messages"])
            if len(self.requests) == 1:
                return LLMResponse(
                    content="",
                    tool_calls=[
                        ToolCallRequest(id="call-1", name="shot", arguments={})
                    ],
                    finish_reason="tool_calls",
                )
            return LLMResponse(content="done", finish_reason="stop")

    registry = ToolRegistry()
    registry.register(_ShotTool())
    provider = _Provider()
    spec = AgentRunSpec(
        initial_messages=[{"role": "user", "content": "look"}],
        tools=registry,
        model="test-model",
        max_iterations=3,
        max_tool_result_chars=10_000,
    )

    result = await AgentRunner(provider).run(spec)

    assert result.final_content == "done"
    assert len(provider.requests) == 2
    last = provider.requests[1][-1]
    assert last["role"] == "user"
    assert any(
        isinstance(block, dict) and block.get("type") == "image_url"
        for block in last["content"]
    )
    # The image rides the request only; the stored history stays text.
    assert not any(
        isinstance(message.get("content"), list)
        for message in result.messages
        if message.get("role") == "tool"
    )
