from __future__ import annotations

from pathlib import Path

import pytest

from tools import pdf_downloader


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://user:pass@example.com/paper.pdf",
        "http://127.0.0.1/paper.pdf",
        "http://[::1]/paper.pdf",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.1/internal.pdf",
        "http://１２７.0.0.1/paper.pdf",  # full-width digits name an address too
        "http://[v1.a:b.localhost]/paper.pdf",  # not an address, yet never resolved
        "http://0177.0.0.1/paper.pdf",  # 127 in octal to a proxy, 177 to macOS
        "http://%31%32%37.0.0.1/paper.pdf",
    ],
)
def test_rejects_non_http_credentials_and_private_literal_urls(url: str) -> None:
    with pytest.raises(ValueError):
        pdf_downloader._validate_public_url(url)


@pytest.mark.asyncio
async def test_download_fails_closed_before_connecting_to_loopback(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "paper.pdf"
    result = await pdf_downloader.download_file(
        "http://127.0.0.1:9/paper.pdf", str(destination)
    )
    assert result["success"] is False
    assert not destination.exists()
    assert not (tmp_path / "paper.pdf.part").exists()


@pytest.mark.asyncio
async def test_docling_is_preferred_over_pdf_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    source = tmp_path / "paper.pdf"
    source.write_bytes(b"%PDF-test")

    class FakeDoclingConverter:
        def is_supported_format(self, _path):
            return True

        def convert_to_markdown(self, path, *, extract_images):
            output = Path(path).with_suffix(".md")
            output.write_text("docling", encoding="utf-8")
            return {
                "success": True,
                "output_file": str(output),
                "duration": 0.01,
                "images_extracted": 2 if extract_images else 0,
            }

    class FailingFallback:
        def convert_pdf_to_markdown(self, _path):
            raise AssertionError("PyPDF fallback must not run after Docling succeeds")

    monkeypatch.setattr(pdf_downloader, "DOCLING_AVAILABLE", True)
    monkeypatch.setattr(pdf_downloader, "DoclingConverter", FakeDoclingConverter)
    monkeypatch.setattr(pdf_downloader, "SimplePdfConverter", FailingFallback)

    message = await pdf_downloader.perform_document_conversion(str(source))
    assert message is not None
    assert "Docling" in message
    assert "Images extracted: 2" in message


def test_a_small_pdf_cannot_keep_the_conversion_busy(tmp_path, monkeypatch) -> None:
    import pypdf
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    from tools import pdf_downloader

    writer = pypdf.PdfWriter()
    page, work = writer.add_blank_page(72, 72), DecodedStreamObject()
    work.set_data(b"BT /F 9 Tf (a) Tj ET\n" * 1_000)
    font = DictionaryObject({NameObject("/Subtype"): NameObject("/Type1")})
    fonts = DictionaryObject({NameObject("/F"): font})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
    page[NameObject("/Contents")] = writer._add_object(work)  # noqa: SLF001
    writer.write(tmp_path / "a.pdf")
    convert = pdf_downloader.SimplePdfConverter().convert_pdf_to_markdown
    assert convert(str(tmp_path / "a.pdf"))["success"]
    monkeypatch.setattr(pdf_downloader, "_MAX_PDF_SECONDS", 0)
    assert "took over 0 seconds" in convert(str(tmp_path / "a.pdf"))["error"]
    # A page that holds nothing to run never asks for the time by itself.
    empty = pypdf.PdfWriter()
    empty.add_blank_page(72, 72)
    empty.write(tmp_path / "b.pdf")
    assert "took over 0 seconds" in convert(str(tmp_path / "b.pdf"))["error"]
