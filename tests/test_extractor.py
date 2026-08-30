"""Tests for the PDF extraction engine."""

from __future__ import annotations

import fitz
import pytest

from src.ocr_engine.pdf_extractor import PdfExtractor


def _make_pdf(path: str, text: str) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(path)
    doc.close()


def test_extract_embedded_text(tmp_path):
    pdf_path = tmp_path / "sample.pdf"
    _make_pdf(
        str(pdf_path),
        "INV-2024-001 Tax Invoice 1000.00 Supplier Co Ltd 123 Tax Road Bangkok",
    )
    extractor = PdfExtractor()
    text = extractor.extract_embedded_text(pdf_path)
    assert "INV-2024-001" in text
    assert extractor.has_meaningful_text(pdf_path)


def test_render_pages_returns_images(tmp_path):
    pdf_path = tmp_path / "sample.pdf"
    _make_pdf(str(pdf_path), "Hello World Invoice")
    extractor = PdfExtractor()
    images = extractor.render_pages(pdf_path, dpi=150)
    assert len(images) == 1
    assert images[0].size[0] > 0


def test_extract_prefers_embedded_text(tmp_path):
    pdf_path = tmp_path / "sample.pdf"
    _make_pdf(
        str(pdf_path),
        "Invoice content for embedding test with enough characters to exceed threshold",
    )
    extractor = PdfExtractor()
    text, images = extractor.extract(pdf_path)
    assert "embedding test" in text
    assert images is None
