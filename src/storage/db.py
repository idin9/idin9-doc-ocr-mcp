"""SQLite storage layer with WAL mode and full CRUD operations."""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from loguru import logger

from ..config import settings
from ..models.schema import ExtractionResult, TaxInvoiceData


class Database:
    """Thin SQLite wrapper used by the OCR pipeline and MCP tools."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path or settings.DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            str(self.db_path), check_same_thread=False, timeout=30.0
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._init_schema()
        logger.debug("Database initialised at {}", self.db_path)

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS tax_invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_number TEXT,
                invoice_date TEXT,
                supplier_name TEXT,
                supplier_tax_id TEXT,
                buyer_name TEXT,
                buyer_tax_id TEXT,
                currency TEXT,
                capture_rate REAL,
                status TEXT,
                source_path TEXT,
                file_path TEXT,
                raw_text TEXT,
                extracted_json TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tax_id TEXT UNIQUE NOT NULL,
                company_name_th TEXT,
                company_name_en TEXT,
                default_expense_account TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            )
            """
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_inv_number ON tax_invoices(invoice_number)"
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_inv_status ON tax_invoices(status)"
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_contact_tax ON contacts(tax_id)"
        )
        self._conn.commit()
        self._migrate()

    def _migrate(self) -> None:
        cur = self._conn.cursor()
        cur.execute("PRAGMA table_info(tax_invoices)")
        existing = {row[1] for row in cur.fetchall()}
        for column, ddl in (
            ("review_status", "TEXT"),
            ("reviewer", "TEXT"),
            ("reviewed_at", "TEXT"),
            ("review_notes", "TEXT"),
        ):
            if column not in existing:
                cur.execute(
                    f"ALTER TABLE tax_invoices ADD COLUMN {column} {ddl}"
                )
        self._conn.commit()

    def list_reviews(self, limit: int = 50) -> list[dict]:
        cur = self._conn.cursor()
        cur.execute(
            "SELECT * FROM tax_invoices WHERE status = 'need_train' "
            "AND (review_status IS NULL OR review_status = 'pending') "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(row) for row in cur.fetchall()]

    def _move_reviewed_file(
        self, file_path: Optional[str], new_status: str
    ) -> Optional[str]:
        if not file_path:
            return None
        source = Path(file_path)
        if not source.exists():
            return file_path
        if new_status == "success":
            target_dir = settings.PROCESSED_DIR / datetime.now().strftime("%Y-%m")
        else:
            target_dir = settings.FAILED_DIR
        target_dir.mkdir(parents=True, exist_ok=True)
        destination = target_dir / source.name
        try:
            shutil.move(str(source), str(destination))
        except shutil.Error:
            destination = target_dir / f"{datetime.now().timestamp()}_{source.name}"
            shutil.move(str(source), str(destination))
        return str(destination)

    def apply_review(
        self,
        invoice_id: int,
        action: str,
        reviewer: str,
        notes: Optional[str] = None,
        corrected: Optional[dict] = None,
    ) -> Optional[dict]:
        row = self.get_record(invoice_id=invoice_id)
        if row is None:
            return None
        action = (action or "").lower()
        if action == "confirm":
            new_status = "success"
            review_status = "confirmed"
            if corrected:
                existing = (
                    json.loads(row["extracted_json"])
                    if row["extracted_json"]
                    else {}
                )
                existing.update(
                    {k: v for k, v in corrected.items() if v is not None}
                )
                payload = json.dumps(existing, ensure_ascii=False)
                self._conn.execute(
                    "UPDATE tax_invoices SET extracted_json = ? WHERE id = ?",
                    (payload, invoice_id),
                )
                self._conn.execute(
                    """
                    UPDATE tax_invoices SET
                        invoice_number = ?,
                        supplier_name = ?,
                        supplier_tax_id = ?,
                        buyer_name = ?,
                        buyer_tax_id = ?,
                        currency = ?,
                        capture_rate = ?
                    WHERE id = ?
                    """,
                    (
                        corrected.get("invoiceNumber"),
                        corrected.get("supplier_name"),
                        corrected.get("supplier_taxId"),
                        corrected.get("buyer_name"),
                        corrected.get("buyer_taxId"),
                        corrected.get("currency"),
                        corrected.get("capture_rate", 100.0),
                        invoice_id,
                    ),
                )
        elif action == "reject":
            new_status = "failed"
            review_status = "rejected"
        else:
            return None

        new_path = self._move_reviewed_file(row.get("file_path"), new_status)
        self._conn.execute(
            """
            UPDATE tax_invoices SET
                status = ?, review_status = ?, reviewer = ?, reviewed_at = datetime('now'),
                review_notes = ?, file_path = ?
            WHERE id = ?
            """,
            (new_status, review_status, reviewer, notes, new_path, invoice_id),
        )
        self._conn.commit()
        return self.get_record(invoice_id=invoice_id)

    def close(self) -> None:
        self._conn.close()

    def insert_invoice(
        self, result: ExtractionResult, file_path: str | None = None
    ) -> int:
        data: Optional[TaxInvoiceData] = result.taxinvoice
        payload = data.model_dump_json() if data else None
        cur = self._conn.cursor()
        cur.execute(
            """
            INSERT INTO tax_invoices (
                invoice_number, invoice_date, supplier_name, supplier_tax_id,
                buyer_name, buyer_tax_id, currency, capture_rate, status,
                source_path, file_path, raw_text, extracted_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.invoiceNumber if data else None,
                data.invoiceDate if data else None,
                data.supplier.name if data else None,
                data.supplier.taxId if data else None,
                data.buyer.name if data else None,
                data.buyer.taxId if data else None,
                data.currency if data else None,
                result.capture_rate,
                result.status.value,
                result.source_path,
                file_path,
                result.raw_text,
                payload,
            ),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def get_record(
        self,
        invoice_id: int | None = None,
        invoice_number: str | None = None,
    ) -> Optional[dict]:
        if invoice_id is None and invoice_number is None:
            raise ValueError("invoice_id or invoice_number is required")
        cur = self._conn.cursor()
        if invoice_id is not None:
            cur.execute("SELECT * FROM tax_invoices WHERE id = ?", (invoice_id,))
        else:
            cur.execute(
                "SELECT * FROM tax_invoices WHERE invoice_number = ? "
                "ORDER BY id DESC LIMIT 1",
                (invoice_number,),
            )
        row = cur.fetchone()
        return dict(row) if row else None

    def list_records(
        self, status: str | None = None, limit: int = 50
    ) -> list[dict]:
        cur = self._conn.cursor()
        if status:
            cur.execute(
                "SELECT * FROM tax_invoices WHERE status = ? "
                "ORDER BY id DESC LIMIT ?",
                (status, limit),
            )
        else:
            cur.execute(
                "SELECT * FROM tax_invoices ORDER BY id DESC LIMIT ?", (limit,)
            )
        return [dict(row) for row in cur.fetchall()]

    def add_contact(
        self,
        tax_id: str,
        company_name_th: str | None = None,
        company_name_en: str | None = None,
        default_expense_account: str | None = None,
    ) -> int:
        cur = self._conn.cursor()
        cur.execute(
            """
            INSERT INTO contacts
                (tax_id, company_name_th, company_name_en, default_expense_account)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(tax_id) DO UPDATE SET
                company_name_th = excluded.company_name_th,
                company_name_en = excluded.company_name_en,
                default_expense_account = excluded.default_expense_account
            """,
            (tax_id, company_name_th, company_name_en, default_expense_account),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def get_contact(self, tax_id: str) -> Optional[dict]:
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM contacts WHERE tax_id = ?", (tax_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def list_contacts(self, limit: int = 500) -> list[dict]:
        cur = self._conn.cursor()
        cur.execute(
            "SELECT * FROM contacts ORDER BY company_name_th LIMIT ?", (limit,)
        )
        return [dict(row) for row in cur.fetchall()]

    def delete_contact(self, tax_id: str) -> bool:
        cur = self._conn.cursor()
        cur.execute("DELETE FROM contacts WHERE tax_id = ?", (tax_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def health(self) -> dict:
        cur = self._conn.cursor()
        cur.execute("SELECT COUNT(*) AS c FROM tax_invoices")
        invoices = int(cur.fetchone()["c"])
        cur.execute("SELECT COUNT(*) AS c FROM contacts")
        contacts = int(cur.fetchone()["c"])
        mode = cur.execute("PRAGMA journal_mode").fetchone()[0]
        return {
            "db_path": str(self.db_path),
            "journal_mode": mode,
            "invoice_count": invoices,
            "contact_count": contacts,
            "ok": True,
        }
