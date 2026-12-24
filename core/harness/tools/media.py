"""Image and PDF reading for the native ``read`` tool.

A coding agent is routinely handed screenshots, design mockups, diagrams, and
PDFs. Claude-Code-style agents read those files with the *same* ``read`` tool
and let the model see the pixels; this module supplies the conversion half:

- images become an OpenAI-style ``image_url`` content block (base64 data URL),
  downscaled so one screenshot cannot flood the context window;
- PDFs become per-page text plus page images for pages that carry no text
  layer (scans) — a digital page stays cheap text, a scanned page still works.

The text returned alongside is the tool result proper, so a text-only model,
a provider that rejects images, or a model whose image stripping retry fires
still learns the file's identity and dimensions.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

from core.agent_runtime.tools.base import ToolResult

#: Image files the read tool treats as pictures rather than text.
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"})

#: Source bytes above this are always re-encoded (a 12 MB PNG is not a model
#: input). Under it, a JPEG/PNG within the edge cap can pass through unchanged.
MAX_SOURCE_BYTES = 5 * 1024 * 1024
#: Longest edge after downscaling; matches the vision-model sweet spot and
#: keeps one screenshot near 1-2k image tokens instead of tens of thousands.
MAX_IMAGE_EDGE = 1568
#: Hard cap on one encoded image's base64 payload (~3.3 MB).
MAX_ENCODED_BYTES = 3_500_000
#: Per-call image cap for multi-page PDFs.
MAX_PDF_IMAGES = 6
#: Per-call PDF page cap.
MAX_PDF_PAGES = 20
#: Extracted PDF text budget (characters, roughly tokens/3).
MAX_PDF_TEXT_CHARS = 40_000
#: A page with less extractable text than this is rendered as an image too —
#: scans, figure plates, and pages whose "text" is only a watermark.
_SCANNED_PAGE_CHARS = 200

_MIME_BY_FORMAT = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "GIF": "image/gif",
    "WEBP": "image/webp",
    "BMP": "image/bmp",
}

_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"RIFF", "webp"),  # refined below (WEBPxxxx)
    (b"BM", "bmp"),
)


def is_image_path(path: Path | str) -> bool:
    return Path(path).suffix.lower() in IMAGE_SUFFIXES


def is_pdf_path(path: Path | str) -> bool:
    return Path(path).suffix.lower() == ".pdf"


def sniff_media_kind(path: Path) -> str | None:
    """Classify by leading bytes, for files whose extension lies or is absent.

    Returns ``"image"``, ``"pdf"``, or ``None``. Only a small header is read,
    so this is safe on large binaries. A text-looking header never classifies
    as an image: BMP's ``BM`` magic is otherwise indistinguishable from a
    source file whose first line starts with those letters.
    """
    try:
        with path.open("rb") as handle:
            head = handle.read(16)
    except OSError:
        return None
    if head.startswith(b"%PDF-"):
        return "pdf"
    if all(byte in (9, 10, 13) or 32 <= byte < 127 for byte in head):
        return None
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image"
    if any(head.startswith(prefix) for prefix, _ in _MAGIC if prefix != b"RIFF"):
        return "image"
    return None


def _image_block(mime: str, payload: bytes) -> dict[str, Any]:
    data = base64.b64encode(payload).decode("ascii")
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{mime};base64,{data}"},
    }


def _human_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _sniff_image_mime(payload: bytes) -> str | None:
    for prefix, name in _MAGIC:
        if name == "webp":
            if payload.startswith(b"RIFF") and payload[8:12] == b"WEBP":
                return "image/webp"
            continue
        if payload.startswith(prefix):
            return _MIME_BY_FORMAT[name.upper()]
    return None


def _shrink(image: Any, fmt: str, payload: bytes) -> tuple[str, bytes]:
    """Return ``(mime, bytes)`` within the size and edge caps.

    PNG stays PNG while it fits (screenshots and diagrams lose legibility in
    JPEG); anything over budget falls back to JPEG at progressively smaller
    edges. Alpha images always have a PNG first attempt for the same reason.
    """
    from PIL import Image

    while True:
        wide, high = image.size
        buffer = io.BytesIO()
        if fmt == "PNG":
            image.save(buffer, format="PNG", optimize=True)
        else:
            rgb = image if image.mode in ("RGB", "L") else image.convert("RGB")
            rgb.save(buffer, format="JPEG", quality=85, optimize=True)
        payload = buffer.getvalue()
        if len(payload) <= MAX_ENCODED_BYTES:
            return _MIME_BY_FORMAT[fmt], payload
        if fmt == "PNG":
            fmt = "JPEG"
            continue
        if max(wide, high) <= 800:
            return _MIME_BY_FORMAT["JPEG"], payload  # best effort
        scale = 0.75
        image = image.resize(
            (max(1, int(wide * scale)), max(1, int(high * scale))),
            Image.LANCZOS,
        )


def read_image(path: Path, *, display_path: str) -> ToolResult:
    """Read one image file into a text summary plus an image attachment."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return ToolResult(
            f"Error: could not read image {display_path}: {exc}", is_error=True
        )
    if not raw:
        return ToolResult(f"Error: image {display_path} is empty.", is_error=True)

    try:
        from PIL import Image, ImageOps
    except ImportError:  # pragma: no cover - Pillow ships with this install
        mime = _sniff_image_mime(raw)
        if mime is None:
            return ToolResult(
                f"Error: {display_path} is not a recognizable image.", is_error=True
            )
        if len(raw) > MAX_ENCODED_BYTES:
            return ToolResult(
                f"Error: {display_path} is too large to read without Pillow "
                f"({_human_bytes(len(raw))}); install Pillow to downscale it.",
                is_error=True,
            )
        return ToolResult(
            f"Read image {display_path} ({mime}, {_human_bytes(len(raw))}). "
            "The image is attached to the model context.",
            metadata={"media_type": mime, "path": display_path},
            attachments=(_image_block(mime, raw),),
        )

    try:
        with Image.open(io.BytesIO(raw)) as opened:
            opened.load()
            image = ImageOps.exif_transpose(opened)
            if getattr(image, "is_animated", False):
                image.seek(0)
            width, height = image.size
            source_format = (opened.format or "").upper()
            transparent = image.mode in ("RGBA", "LA", "P") or "transparency" in (
                opened.info or {}
            )
            # Work on a detached copy: the ``with`` block closes the source.
            image = image.copy()
    except Exception as exc:  # noqa: BLE001 - a broken image is tool data
        return ToolResult(
            f"Error: could not decode image {display_path}: {exc}", is_error=True
        )

    resized = False
    if max(width, height) > MAX_IMAGE_EDGE:
        scale = MAX_IMAGE_EDGE / float(max(width, height))
        image = image.resize(
            (
                min(MAX_IMAGE_EDGE, max(1, round(width * scale))),
                min(MAX_IMAGE_EDGE, max(1, round(height * scale))),
            ),
            Image.LANCZOS,
        )
        width, height = image.size
        resized = True

    if (
        not resized
        and len(raw) <= MAX_SOURCE_BYTES
        and source_format in ("PNG", "JPEG")
    ):
        mime = _MIME_BY_FORMAT[source_format]
        payload = raw
        if len(payload) > MAX_ENCODED_BYTES:
            fmt = "JPEG" if source_format == "JPEG" or not transparent else "PNG"
            mime, payload = _shrink(image, fmt, payload)
            resized = True
    else:
        fmt = "PNG" if transparent else "JPEG"
        mime, payload = _shrink(image, fmt, raw)
        resized = True

    note = f", scaled to {width}x{height}" if resized else ""
    return ToolResult(
        f"Read image {display_path} ({source_format or mime}, {width}x{height}, "
        f"{_human_bytes(len(payload))}{note}). The image is attached to the "
        "model context for you to view.",
        metadata={
            "media_type": mime,
            "path": display_path,
            "width": width,
            "height": height,
            "bytes": len(payload),
        },
        attachments=(_image_block(mime, payload),),
    )


def parse_page_selection(spec: str | None, page_count: int) -> list[int]:
    """Turn ``"1-5"`` / ``"3"`` / ``"1,3,5"`` into sorted 1-based page numbers.

    ``None`` selects the first :data:`MAX_PDF_PAGES` pages. Out-of-range
    numbers are dropped (a footer page number off by one should not fail the
    read); an empty selection raises ``ValueError``.
    """
    if page_count <= 0:
        return []
    if spec is None or not str(spec).strip():
        return list(range(1, min(page_count, MAX_PDF_PAGES) + 1))
    selected: set[int] = set()
    for chunk in str(spec).replace(" ", "").split(","):
        if not chunk:
            continue
        if "-" in chunk:
            start_text, _, end_text = chunk.partition("-")
            try:
                start, end = int(start_text), int(end_text)
            except ValueError as exc:
                raise ValueError(f"invalid page range {chunk!r}") from exc
            if start > end:
                start, end = end, start
            selected.update(range(start, end + 1))
        else:
            try:
                selected.add(int(chunk))
            except ValueError as exc:
                raise ValueError(f"invalid page number {chunk!r}") from exc
    chosen = sorted(page for page in selected if 1 <= page <= page_count)
    if not chosen:
        raise ValueError(f"no pages in {spec!r}; the PDF has {page_count}")
    return chosen[:MAX_PDF_PAGES]


def read_pdf(path: Path, *, display_path: str, pages: str | None = None) -> ToolResult:
    """Read a PDF as per-page text, with images for text-less pages."""
    try:
        import pymupdf  # type: ignore[import-not-found]
    except ImportError:  # pragma: no cover - pypdf fallback is exercised in tests
        pymupdf = None

    if pymupdf is not None:
        return _read_pdf_pymupdf(pymupdf, path, display_path, pages)
    return _read_pdf_pypdf(path, display_path, pages)


def _read_pdf_pymupdf(
    pymupdf: Any, path: Path, display_path: str, pages: str | None
) -> ToolResult:
    try:
        document = pymupdf.open(str(path))
    except Exception as exc:  # noqa: BLE001 - a broken PDF is tool data
        return ToolResult(
            f"Error: could not open PDF {display_path}: {exc}", is_error=True
        )
    try:
        if document.needs_pass:
            return ToolResult(
                f"Error: PDF {display_path} is password-protected.", is_error=True
            )
        page_count = document.page_count
        if page_count == 0:
            return ToolResult(f"Error: PDF {display_path} has no pages.", is_error=True)
        try:
            selected = parse_page_selection(pages, page_count)
        except ValueError as exc:
            return ToolResult(f"Error: {exc} (1-{page_count}).", is_error=True)

        chunks: list[str] = []
        attachments: list[dict[str, Any]] = []
        rendered: list[int] = []
        used = 0
        for number in selected:
            page = document.load_page(number - 1)
            text = (page.get_text("text") or "").strip()
            heading = f"--- Page {number} ---"
            if text:
                if len(text) > 8_000:
                    text = text[:8_000] + "\n… [page text truncated]"
                block = f"{heading}\n{text}"
                if len(chunks) and used + len(block) > MAX_PDF_TEXT_CHARS:
                    chunks.append(
                        f"{heading}\n… [text budget reached; later pages omitted]"
                    )
                    break
                chunks.append(block)
                used += len(block)
            else:
                chunks.append(
                    f"{heading}\n(no extractable text; page attached as an image)"
                )

            if len(text) < _SCANNED_PAGE_CHARS and len(attachments) < MAX_PDF_IMAGES:
                payload = _render_page(pymupdf, page)
                if payload is not None:
                    mime, data = payload
                    attachments.append(_image_block(mime, data))
                    rendered.append(number)

        if not chunks and not attachments:
            return ToolResult(
                f"Error: no text or pages could be read from {display_path}.",
                is_error=True,
            )
        summary = [
            (
                f"Read PDF {display_path} ({page_count} pages; showing "
                f"{len(selected)}: {_page_span(selected)})."
            )
        ]
        if rendered:
            summary.append(
                "Pages with little or no text layer are attached as images: "
                + ", ".join(str(page) for page in rendered)
                + "."
            )
        body = "\n\n".join(chunks)
        return ToolResult(
            "\n".join(summary) + "\n\n" + body,
            metadata={
                "media_type": "application/pdf",
                "path": display_path,
                "pages": selected,
                "page_count": page_count,
            },
            attachments=tuple(attachments),
        )
    finally:
        document.close()


def _page_span(selected: list[int]) -> str:
    if not selected:
        return "none"
    if selected == list(range(selected[0], selected[-1] + 1)):
        return f"pages {selected[0]}-{selected[-1]}"
    return "pages " + ", ".join(str(page) for page in selected)


def _render_page(pymupdf: Any, page: Any) -> tuple[str, bytes] | None:
    """Render one PDF page as a PNG within the encoded-size cap."""
    for scale in (2.0, 1.5, 1.0):
        try:
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            payload = pixmap.tobytes("png")
        except Exception:  # noqa: BLE001 - a page that will not render is skipped
            return None
        if len(payload) <= MAX_ENCODED_BYTES:
            return "image/png", payload
    return None


def _read_pdf_pypdf(path: Path, display_path: str, pages: str | None) -> ToolResult:
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except ImportError:
        return ToolResult(
            "Error: reading PDFs needs pymupdf or pypdf installed.", is_error=True
        )
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            return ToolResult(
                f"Error: PDF {display_path} is password-protected.", is_error=True
            )
        page_count = len(reader.pages)
        try:
            selected = parse_page_selection(pages, page_count)
        except ValueError as exc:
            return ToolResult(f"Error: {exc} (1-{page_count}).", is_error=True)
        chunks: list[str] = []
        used = 0
        for number in selected:
            try:
                text = (reader.pages[number - 1].extract_text() or "").strip()
            except Exception as exc:  # noqa: BLE001 - one bad page is data
                text = f"(page could not be extracted: {exc})"
            heading = f"--- Page {number} ---"
            block = f"{heading}\n{text or '(no extractable text; this may be a scan)'}"
            if used + len(block) > MAX_PDF_TEXT_CHARS:
                chunks.append(
                    f"{heading}\n… [text budget reached; later pages omitted]"
                )
                break
            chunks.append(block)
            used += len(block)
        summary = (
            f"Read PDF {display_path} ({page_count} pages; showing "
            f"{len(selected)}: {_page_span(selected)}). Text extracted locally; "
            "install pymupdf to also see scanned/figure pages as images."
        )
        return ToolResult(
            summary + "\n\n" + "\n\n".join(chunks),
            metadata={
                "media_type": "application/pdf",
                "path": display_path,
                "pages": selected,
                "page_count": page_count,
            },
        )
    except Exception as exc:  # noqa: BLE001 - a broken PDF is tool data
        return ToolResult(
            f"Error: could not read PDF {display_path}: {exc}", is_error=True
        )
