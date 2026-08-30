"""PDF text extraction and page rasterisation using PyMuPDF."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import fitz
from PIL import Image

from ..config import settings
from .preprocessor import ImagePreprocessor


class PdfExtractor:
    """Extract embedded digital text or render pages to images for OCR."""

    def extract_embedded_text(self, path: str | Path) -> str:
        document = fitz.open(str(path))
        try:
            pages_text: list[str] = []
            for page in document:
                pages_text.append(page.get_text("text"))
            return "\n".join(pages_text).strip()
        finally:
            document.close()

    def has_meaningful_text(self, path: str | Path) -> bool:
        text = self.extract_embedded_text(path)
        return len(text) >= settings.MIN_EMBEDDED_TEXT_CHARS

    def render_pages(
        self, path: str | Path, dpi: int | None = None
    ) -> list[Image.Image]:
        dpi = dpi or settings.OCR_DPI
        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        document = fitz.open(str(path))
        try:
            images: list[Image.Image] = []
            for page in document:
                pixmap = page.get_pixmap(matrix=matrix, alpha=False)
                image = Image.frombytes(
                    "RGB", (pixmap.width, pixmap.height), pixmap.samples
                )
                images.append(image)
            return images
        finally:
            document.close()

    def extract(
        self, path: str | Path, force_ocr: bool = False
    ) -> tuple[str, Optional[list[Image.Image]]]:
        """Return (raw_text, images_or_none).

        If embedded text is sufficient it is returned and images is None.
        Otherwise images are returned for downstream OCR.
        """
        if not force_ocr and self.has_meaningful_text(path):
            return self.extract_embedded_text(path), None
        return "", self.render_pages(path)
