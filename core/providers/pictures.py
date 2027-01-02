"""Pictures that a tool shows the model.

A tool result stays text and carries its picture in ``ToolResult.metadata`` under
``TOOL_PICTURE``, as a data URL. Only ``LLMProvider`` reads it, when it builds a
request, so the bytes never reach a log, a session file or a screen.
"""

from __future__ import annotations

import base64

TOOL_PICTURE = "picture"
# 5 MB once in base64, the least a provider takes for one picture.
MAX_PICTURE_BYTES = 5_000_000 * 3 // 4
# What such a result says when the model does not get the picture.
PICTURE_NOT_SHOWN = (
    "You cannot see this picture. If it came through the code tool, ask for it "
    "directly. Otherwise this model most likely takes no pictures: say that, and "
    "that another model can be chosen. If it does take them, this one may be "
    "damaged, or too large: a smaller copy may help. Never describe the picture or guess what it "
    "shows. What was said about it after seeing it still stands."
)
# What a request says instead, with the picture.
PICTURE_SHOWN = "The picture is attached to this result."
# What the session file says instead. It is read back when a Session is opened
# again or its model is changed.
PICTURE_SEEN_BEFORE = (
    "A reopened Session keeps only this text, not the picture. If you said what it "
    "shows after this, you had seen it. Ask for it again before you say anything "
    "new about it."
)


def picture_type(data: bytes) -> str | None:
    """The media type of a picture models take, told by how the file starts."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def picture_url(media_type: str, data: bytes) -> str:
    return f"data:{media_type};base64,{base64.b64encode(data).decode('ascii')}"
