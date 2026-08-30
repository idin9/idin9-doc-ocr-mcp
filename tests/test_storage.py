"""Tests for the SQLite storage layer."""

from __future__ import annotations

from src.models.schema import (
    ExtractionResult,
    ExtractionStatus,
    InvoiceSummary,
    LineItem,
    PartyInfo,
    TaxInvoiceData,
)
from src.storage.db import Database


def _sample_result() -> ExtractionResult:
    data = TaxInvoiceData(
        invoiceNumber="TAX-2024-0001",
        invoiceDate="2024-05-20",
        currency="THB",
        supplier=PartyInfo(name="Supplier Co", taxId="1234567890123"),
        buyer=PartyInfo(name="Buyer Co", taxId="9876543210987"),
        lineItems=[LineItem(description="Item", quantity=1, unitPrice=100, total=100)],
        summary=InvoiceSummary(subTotal=100, taxTotal=7, grandTotal=107),
    )
    return ExtractionResult(
        status=ExtractionStatus.SUCCESS,
        capture_rate=100.0,
        source_path="sample.pdf",
        taxinvoice=data,
    )


def test_insert_and_get(tmp_path):
    db = Database(tmp_path / "test.db")
    record_id = db.insert_invoice(_sample_result(), file_path="sample.pdf")
    record = db.get_record(invoice_id=record_id)
    assert record is not None
    assert record["invoice_number"] == "TAX-2024-0001"
    assert record["status"] == "success"
    assert record["supplier_tax_id"] == "1234567890123"
    db.close()


def test_get_by_number(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_invoice(_sample_result())
    record = db.get_record(invoice_number="TAX-2024-0001")
    assert record is not None
    db.close()


def test_list_filter(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_invoice(_sample_result())
    rows = db.list_records(status="success", limit=10)
    assert len(rows) == 1
    db.close()


def test_contact_crud(tmp_path):
    db = Database(tmp_path / "test.db")
    db.add_contact(tax_id="1234567890123", company_name_th="Supplier Co")
    contact = db.get_contact("1234567890123")
    assert contact is not None
    assert contact["company_name_th"] == "Supplier Co"
    assert db.delete_contact("1234567890123") is True
    assert db.get_contact("1234567890123") is None
    db.close()


def test_health(tmp_path):
    db = Database(tmp_path / "test.db")
    health = db.health()
    assert health["ok"] is True
    assert health["journal_mode"] == "wal"
    db.close()
