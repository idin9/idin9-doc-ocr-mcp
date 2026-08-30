"""FastMCP server exposing document OCR and tax invoice tools."""

from __future__ import annotations

import json
import shutil
import traceback
from datetime import datetime
from pathlib import Path
from typing import Optional

from loguru import logger
from mcp.server.fastmcp import FastMCP

from .config import settings
from .ingestion.queue_manager import QueueManager
from .ingestion.smb_client import SMBScannerClient
from .models.schema import ExtractionResult
from .ocr_engine.image_ocr import ImageOCR
from .ocr_engine.pdf_extractor import PdfExtractor
from .parsers.contacts_matcher import ContactsMatcher
from .parsers.tax_invoice_parser import TaxInvoiceParser
from .storage.db import Database

mcp = FastMCP("idin9-doc-ocr-mcp")

_queue = QueueManager()
_db = Database()
_parser = TaxInvoiceParser()
_ocr = ImageOCR()
_pdf = PdfExtractor()
_matcher = ContactsMatcher(_db)


def _route_file(source: Path, status_value: str) -> Path:
    if status_value == "success":
        target_dir = settings.PROCESSED_DIR / datetime.now().strftime("%Y-%m")
    elif status_value == "need_train":
        target_dir = settings.NEED_TRAIN_DIR
    else:
        target_dir = settings.FAILED_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    destination = target_dir / source.name
    try:
        shutil.move(str(source), str(destination))
    except shutil.Error:
        destination = target_dir / f"{datetime.now().timestamp()}_{source.name}"
        shutil.move(str(source), str(destination))
    return destination


def process_file(path: str | Path) -> ExtractionResult:
    source = Path(path)
    if not source.exists():
        return ExtractionResult(
            status="failed",
            capture_rate=0.0,
            source_path=str(source),
            errors=[f"File not found: {source}"],
        )

    if not _queue.acquire_file_lock(source):
        return ExtractionResult(
            status="failed",
            capture_rate=0.0,
            source_path=str(source),
            errors=["File is currently being processed"],
        )
    try:
        raw_text = ""
        if source.suffix.lower() == ".pdf":
            raw_text, images = _pdf.extract(source)
            if images:
                raw_text = _ocr.ocr_images(images)
        else:
            raw_text = _ocr.ocr_file(source)

        buyer_verified = True
        result = _parser.parse(raw_text, str(source), buyer_verified=buyer_verified)

        if result.taxinvoice:
            buyer_verified = _matcher.verify_buyer(result.taxinvoice.buyer)
            _matcher.ensure_supplier(result.taxinvoice.supplier)
            if not buyer_verified and result.status.value == "success":
                from .models.schema import ExtractionStatus

                result.status = ExtractionStatus.NEED_TRAIN
                result.warnings.append(
                    "Buyer tax id not found in contacts; downgraded to need_train"
                )

        routed = _route_file(source, result.status.value)
        _db.insert_invoice(result, file_path=str(routed))
        return result
    except Exception as exc:  # noqa: BLE001
        logger.error("Processing failed for {}: {}", source, exc)
        logger.debug(traceback.format_exc())
        return ExtractionResult(
            status="failed",
            capture_rate=0.0,
            source_path=str(source),
            errors=[str(exc)],
        )
    finally:
        _queue.release_file_lock(source)


@mcp.tool()
def ocr_extract_invoice(file_path: str) -> dict:
    """Extract a single PDF/image invoice and return structured JSON."""
    result = process_file(file_path)
    return result.model_dump()


@mcp.tool()
def ocr_batch_process(folder_path: str | None = None) -> dict:
    """Process all pending files in the drop/staging directory."""
    target = Path(folder_path) if folder_path else settings.SCAN_DROP_DIR
    target.mkdir(parents=True, exist_ok=True)
    processed = 0
    succeeded = 0
    for child in target.iterdir():
        if child.is_file() and child.suffix.lower() in {
            ".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".tif"
        }:
            result = process_file(child)
            processed += 1
            if result.status.value == "success":
                succeeded += 1
    return {
        "folder": str(target),
        "files_processed": processed,
        "successful": succeeded,
    }


@mcp.tool()
def ocr_poll_scanner_share() -> dict:
    """Connect to the configured SMB scanner share, pull and process new files."""
    client = SMBScannerClient()
    if not client.connect():
        return {"connected": False, "downloaded": 0, "processed": 0}
    remote_files = client.list_new_files()
    downloaded = 0
    processed = 0
    for remote in remote_files:
        local = client.download_file(remote, settings.STAGING_DIR)
        if local:
            downloaded += 1
            process_file(local)
            processed += 1
            client.archive_remote_file(remote, "done")
    return {
        "connected": True,
        "downloaded": downloaded,
        "processed": processed,
    }


@mcp.tool()
def ocr_get_record(
    invoice_id: int | None = None, invoice_number: str | None = None
) -> dict:
    """Retrieve a processed invoice record from the database."""
    record = _db.get_record(invoice_id=invoice_id, invoice_number=invoice_number)
    if record is None:
        return {"found": False}
    return {"found": True, "record": dict(record)}


@mcp.tool()
def ocr_list_records(status: str | None = None, limit: int = 50) -> list[dict]:
    """List invoice records with optional status filter."""
    rows = _db.list_records(status=status, limit=limit)
    return [dict(row) for row in rows]


@mcp.tool()
def ocr_review_queue(limit: int = 50) -> list[dict]:
    """List low-confidence (need_train) records awaiting human confirmation."""
    rows = _db.list_reviews(limit=limit)
    return [dict(row) for row in rows]


@mcp.tool()
def ocr_review_record(
    invoice_id: int,
    action: str,
    reviewer: str,
    notes: str | None = None,
    corrected: str | None = None,
) -> dict:
    """Confirm (as success) or reject (as failed) a low-confidence record.

    `corrected` is an optional JSON string of overridden fields (invoiceNumber,
    invoiceDate, currency, supplier_name, supplier_taxId, buyer_name,
    buyer_taxId, capture_rate).
    """
    corrected_obj = json.loads(corrected) if corrected else None
    record = _db.apply_review(
        invoice_id, action, reviewer, notes=notes, corrected=corrected_obj
    )
    if record is None:
        return {"ok": False, "error": "record not found or invalid action"}
    return {"ok": True, "record": dict(record)}


@mcp.tool()
def ocr_manage_contact(
    action: str,
    tax_id: str,
    company_name: str | None = None,
) -> dict:
    """Perform CRUD operations on the contacts database."""
    action = action.lower()
    if action == "add" or action == "update":
        contact_id = _db.add_contact(
            tax_id=tax_id, company_name_th=company_name
        )
        return {"action": action, "tax_id": tax_id, "id": contact_id}
    if action == "get":
        contact = _db.get_contact(tax_id)
        return {"action": action, "contact": contact}
    if action == "delete":
        removed = _db.delete_contact(tax_id)
        return {"action": action, "tax_id": tax_id, "deleted": removed}
    if action == "list":
        return {"action": action, "contacts": _db.list_contacts()}
    return {"action": action, "error": "unknown action"}


@mcp.tool()
def ocr_system_health() -> dict:
    """Report database status, SMB status, and queue depth."""
    db_health = _db.health()
    smb_health = SMBScannerClient().health()
    return {
        "database": db_health,
        "smb": smb_health,
        "queue_depth": _queue.depth(),
    }


def main() -> None:
    logger.info("Starting idin9-doc-ocr-mcp server")
    mcp.run()


if __name__ == "__main__":
    main()
