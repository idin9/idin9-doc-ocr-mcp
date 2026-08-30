"""Image OCR via Tesseract (with optional local Vision API fallback)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import pytesseract
from loguru import logger
from PIL import Image

from ..config import settings
from .preprocessor import ImagePreprocessor

_VISION_API_URL = os.getenv("OCR_VISION_API_URL")


class ImageOCR:
    """Run OCR on images, preferring Tesseract and falling back to a Vision API."""

    def __init__(self) -> None:
        self.preprocessor = ImagePreprocessor()
        self.languages = settings.OCR_LANGUAGES
        if settings.TESSERACT_CMD:
            pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD

    def _ocr_tesseract(self, image: Image.Image) -> str:
        config = "--oem 1 --psm 6"
        return pytesseract.image_to_string(
            image, lang=self.languages, config=config
        )

    def _ocr_vision_api(self, image: Image.Image) -> str:
        if not _VISION_API_URL:
            raise RuntimeError("OCR_VISION_API_URL is not configured")
        import base64
        import io

        import requests

        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        payload = {
            "image": encoded,
            "languages": self.languages.split("+"),
        }
        response = requests.post(_VISION_API_URL, json=payload, timeout=60)
        response.raise_for_status()
        return response.json().get("text", "")

    def ocr_image(self, image: Image.Image, preprocess: bool = True) -> str:
        if preprocess:
            image = self.preprocessor.preprocess(image)
        try:
            return self._ocr_tesseract(image)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Tesseract OCR failed ({}); trying Vision API", exc)
            if _VISION_API_URL:
                return self._ocr_vision_api(image)
            raise

    def ocr_file(self, path: str | Path, preprocess: bool = True) -> str:
        with Image.open(path) as img:
            return self.ocr_image(img.copy(), preprocess=preprocess)

    def ocr_images(self, images: list[Image.Image], preprocess: bool = True) -> str:
        return "\n".join(
            self.ocr_image(img, preprocess=preprocess) for img in images
        )
