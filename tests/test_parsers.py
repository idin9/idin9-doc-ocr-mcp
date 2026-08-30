"""Tests for the Thai tax invoice parser and contacts matcher."""

from __future__ import annotations

from src.models.schema import ExtractionStatus
from src.parsers.contacts_matcher import ContactsMatcher
from src.parsers.tax_invoice_parser import TaxInvoiceParser
from src.storage.db import Database

SAMPLE = """
บริษัท ทดสอบ จำกัด
เลขที่ 1234567890123
ที่อยู่ 123 ถนนสุขุมวิท กรุงเทพฯ
ใบกำกับภาษีเลขที่ TAX-2024-0001
วันที่ 2024-05-20
ซื้อให้ บริษัท ลูกค้า จำกัด
เลขประจำตัวผู้เสียภาษี 9876543210987
รายการ    1   100.00   100.00
มูลค่าสินค้า 100.00
ภาษีมูลค่าเพิ่ม 7.00
รวมทั้งสิ้น 107.00
"""


def test_parser_extracts_core_fields():
    parser = TaxInvoiceParser()
    result = parser.parse(SAMPLE, "sample.txt", buyer_verified=True)
    assert result.taxinvoice is not None
    assert result.taxinvoice.invoiceNumber == "TAX-2024-0001"
    assert result.taxinvoice.invoiceDate == "2024-05-20"
    assert result.taxinvoice.supplier.taxId == "1234567890123"
    assert result.taxinvoice.buyer.taxId == "9876543210987"
    assert result.taxinvoice.summary.grandTotal == 107.0


def test_parser_capture_rate_high_for_full_sample():
    parser = TaxInvoiceParser()
    result = parser.parse(SAMPLE, "sample.txt", buyer_verified=True)
    assert result.capture_rate >= 80.0


def test_parser_routes_failed_for_sparse_text():
    parser = TaxInvoiceParser()
    result = parser.parse("Random note without invoice data", "x.txt")
    assert result.status == ExtractionStatus.FAILED
    assert result.capture_rate < 80.0


def test_contacts_matcher_verify(tmp_path):
    db = Database(tmp_path / "c.db")
    db.add_contact(tax_id="9876543210987", company_name_th="บริษัท ลูกค้า จำกัด")
    matcher = ContactsMatcher(db)
    verified = matcher.verify_buyer(
        __import__("src.models.schema", fromlist=["PartyInfo"]).PartyInfo(
            name="บริษัท ลูกค้า จำกัด", taxId="9876543210987"
        )
    )
    assert verified is True
    db.close()
