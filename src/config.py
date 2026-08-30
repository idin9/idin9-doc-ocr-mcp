"""Application settings and environment configuration for idin9-doc-ocr-mcp."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


def _env(key: str, default: str | None = None) -> str | None:
    value = os.getenv(key)
    if value is None or value.strip() == "":
        return default
    return value


def _as_path(value: str | None, fallback: Path) -> Path:
    return Path(value).expanduser().resolve() if value else fallback


class Settings:
    """Centralised, typed access to runtime configuration."""

    def __init__(self) -> None:
        self.SCAN_DROP_DIR: Path = _as_path(
            _env("SCAN_DROP_DIR"), BASE_DIR / "data" / "drop"
        )
        self.STAGING_DIR: Path = _as_path(
            _env("STAGING_DIR"), BASE_DIR / "data" / "staging"
        )
        self.PROCESSED_DIR: Path = _as_path(
            _env("PROCESSED_DIR"), BASE_DIR / "data" / "processed"
        )
        self.NEED_TRAIN_DIR: Path = _as_path(
            _env("NEED_TRAIN_DIR"), BASE_DIR / "data" / "Need-Train"
        )
        self.FAILED_DIR: Path = _as_path(
            _env("FAILED_DIR"), BASE_DIR / "data" / "failed"
        )
        self.DB_PATH: Path = _as_path(
            _env("DB_PATH"), BASE_DIR / "data" / "idin9_doc_ocr.db"
        )

        self.SMB_HOST: str | None = _env("SMB_HOST")
        self.SMB_SHARE: str | None = _env("SMB_SHARE")
        self.SMB_USER: str | None = _env("SMB_USER")
        self.SMB_PASSWORD: str | None = _env("SMB_PASSWORD")
        self.SMB_DOMAIN: str = _env("SMB_DOMAIN", "")
        self.SMB_PORT: int = int(_env("SMB_PORT", "445"))
        self.SMB_ARCHIVE_DIR: str = _env("SMB_ARCHIVE_DIR", "archive")
        self.SMB_REMOTE_SUBDIR: str | None = _env("SMB_REMOTE_SUBDIR")

        self.TESSERACT_CMD: str = _env("TESSERACT_CMD", "tesseract")
        self.OCR_LANGUAGES: str = _env("OCR_LANGUAGES", "tha+eng")
        self.OCR_DPI: int = int(_env("OCR_DPI", "300"))
        self.MIN_EMBEDDED_TEXT_CHARS: int = int(
            _env("MIN_EMBEDDED_TEXT_CHARS", "50")
        )

        self.LOG_LEVEL: str = _env("LOG_LEVEL", "INFO")
        self.LOG_DIR: Path = _as_path(_env("LOG_DIR"), BASE_DIR / "logs")

    @property
    def smb_enabled(self) -> bool:
        return bool(self.SMB_HOST and self.SMB_SHARE)

    def ensure_dirs(self) -> None:
        for directory in (
            self.SCAN_DROP_DIR,
            self.STAGING_DIR,
            self.PROCESSED_DIR,
            self.NEED_TRAIN_DIR,
            self.FAILED_DIR,
            self.LOG_DIR,
            self.DB_PATH.parent,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def setup_logging() -> None:
    logger.remove()
    settings.LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger.add(
        settings.LOG_DIR / "idin9_doc_ocr.log",
        rotation="10 MB",
        retention="14 days",
        level=settings.LOG_LEVEL.upper(),
        enqueue=True,
        backtrace=True,
        diagnose=False,
    )
    logger.add(sys.stderr, level=settings.LOG_LEVEL.upper())


settings = Settings()
settings.ensure_dirs()
setup_logging()
