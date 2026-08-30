"""Thai tax invoice parser with three-tier routing logic."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from loguru import logger

from ..models.schema import (
    ExtractionResult,
    ExtractionStatus,
    InvoiceSummary,
    LineItem,
    PartyInfo,
    TaxInvoiceData,
)

THAI_MONTHS = {
    "ม.ค.": 1, "ก.ค.": 7, "มกราคม": 1, "กรกฎาคม": 7,
    "ก.พ.": 2, "ส.ค.": 8, "กุมภาพันธ์": 2, "สิงหาคม": 8,
    "มี.ค.": 3, "ก.ย.": 9, "มีนาคม": 3, "กันยายน": 9,
    "เม.ย.": 4, "ต.ค.": 10, "เมษายน": 4, "ตุลาคม": 10,
    "พ.ค.": 5, "พ.ย.": 11, "พฤษภาคม": 5, "พฤศจิกายน": 11,
    "มิ.ย.": 6, "ธ.ค.": 12, "มิถุนายน": 6, "ธันวาคม": 12,
}

TAX_ID_RE = re.compile(r"\b\d{13}\b")
AMOUNT_RE = re.compile(r"-?\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?")
INVOICE_NO_RE = re.compile(
    r"(?:ใบกำกับภาษีเลขที่|INV(?:OICE)?\s*(?:NO|เลขที่)?\.?\s*[:#]?\s*|"
    r"NO\.?\s*[:#]?\s*|เลขที่ใบเสร็จ)\s*([A-Za-z0-9\-/]+)",
    re.IGNORECASE,
)
INVOICE_NO_GENERIC = re.compile(
    r"เลขที่\s*(?![\d]{13}\b)([A-Za-z0-9\-/]+)", re.IGNORECASE
)
DATE_RE = re.compile(
    r"(\d{4}[-/]\d{1,2}[-/]\d{1,2})|(\d{1,2}[-/]\d{1,2}[-/]\d{4})|"
    r"(\d{1,2}\s+\S+\s+\d{4})"
)


def parse_amount(text: str) -> Optional[float]:
    matches = AMOUNT_RE.findall(text)
    if not matches:
        return None
    last = matches[-1].replace(",", "")
    try:
        return float(last)
    except ValueError:
        return None


def normalize_date(raw: str) -> Optional[str]:
    raw = raw.strip()
    m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", raw)
    if m:
        y, mo, d = m.groups()
    else:
        m = re.match(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})", raw)
        if m:
            d, mo, y = m.groups()
        else:
            m = re.match(r"(\d{1,2})\s+(\S+)\s+(\d{4})", raw)
            if not m:
                return None
            d, mon, y = m.groups()
            mo = THAI_MONTHS.get(mon)
            if not mo:
                return None
    try:
        return datetime(int(y), int(mo), int(d)).strftime("%Y-%m-%d")
    except ValueError:
        return None


def _find_labeled_value(text: str, labels: list[str]) -> Optional[str]:
    for label in labels:
        pattern = re.compile(
            rf"{label}\s*[:#]?\s*([^\n]+)", re.IGNORECASE
        )
        match = pattern.search(text)
        if match:
            return match.group(1).strip()
    return None


class TaxInvoiceParser:
    """Extract tax invoice fields and compute capture rate + routing status."""

    def __init__(self) -> None:
        self.capture_fields = [
            "invoiceNumber", "invoiceDate", "currency",
            "supplier.name", "supplier.address", "supplier.taxId",
            "buyer.name", "buyer.address", "buyer.taxId",
            "lineItems", "summary.subTotal", "summary.taxTotal",
            "summary.grandTotal",
        ]

    @staticmethod
    def _looks_like_invoice_no(value: Optional[str]) -> bool:
        if not value:
            return False
        if not any(ch.isdigit() for ch in value):
            return False
        if value.lower() in {"number", "no", "num", "inv", "invoice", "tax", "no."}:
            return False
        return True

    def _extract_invoice_number(self, text: str) -> Optional[str]:
        for match in INVOICE_NO_RE.finditer(text):
            candidate = match.group(1).strip()
            if self._looks_like_invoice_no(candidate):
                return candidate
        generic = INVOICE_NO_GENERIC.search(text)
        if generic and self._looks_like_invoice_no(generic.group(1).strip()):
            return generic.group(1).strip()
        fallback = re.search(
            r"\b((?:INV|TAX)[-\w]*\d+)\b", text, re.IGNORECASE
        )
        if fallback:
            return fallback.group(1)
        return None

    def _extract_date(self, text: str) -> Optional[str]:
        for label in ("วันที่", "date", "ลงวันที่", "issued"):
            value = _find_labeled_value(text, [label])
            if value:
                norm = normalize_date(value)
                if norm:
                    return norm
        match = DATE_RE.search(text)
        if match:
            raw = next(g for g in match.groups() if g)
            return normalize_date(raw)
        return None

    def _extract_currency(self, text: str) -> str:
        if re.search(r"\bUSD\b", text):
            return "USD"
        if re.search(r"(฿|THB|บาท)", text, re.IGNORECASE):
            return "THB"
        return "THB"

    def _extract_tax_ids(self, text: str) -> list[str]:
        return TAX_ID_RE.findall(text)

    def _party_around(self, text: str, tax_id: str) -> PartyInfo:
        idx = text.find(tax_id)
        window = text[max(0, idx - 400): idx + 200]
        name = _find_labeled_value(
            window, ["บริษัท", "ห้างหุ้นส่วน", "นาย", "นาง", "ชื่อ", "name", "company"]
        )
        if not name:
            lines = [ln.strip() for ln in window.splitlines() if ln.strip()]
            name = lines[0] if lines else "UNKNOWN"
        address = _find_labeled_value(
            window, ["ที่อยู่", "เลขที่", "address", "ถนน", "ตำบล"]
        )
        return PartyInfo(name=name, address=address, taxId=tax_id)

    def _extract_line_items(self, text: str) -> list[LineItem]:
        items: list[LineItem] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            nums = AMOUNT_RE.findall(line)
            nums = [float(n.replace(",", "")) for n in nums]
            if len(nums) < 2:
                continue
            if not re.search(r"[A-Za-zก-๙]", line):
                continue
            quantity = nums[0]
            unit_price = nums[1]
            total = nums[-1] if len(nums) >= 3 else quantity * unit_price
            description = re.sub(AMOUNT_RE, "", line).strip(" -\t")
            if not description:
                continue
            tax_rate = 7.0
            tax_amount = round(total - (total / (1 + tax_rate / 100.0)), 2)
            items.append(
                LineItem(
                    description=description[:120],
                    quantity=quantity,
                    unitPrice=unit_price,
                    discount=0.0,
                    taxRate=tax_rate,
                    taxAmount=tax_amount,
                    total=total,
                )
            )
        return items

    def _extract_summary(self, text: str) -> InvoiceSummary:
        sub_total = parse_amount(
            _find_labeled_value(text, ["มูลค่าสินค้า", "sub total", "subtotal", "จำนวนเงิน"])
            or ""
        ) or 0.0
        tax_total = parse_amount(
            _find_labeled_value(text, ["vat", "ภาษีมูลค่าเพิ่ม", "tax", "ภาษี"])
            or ""
        ) or 0.0
        grand_total = parse_amount(
            _find_labeled_value(text, ["รวมทั้งสิ้น", "grand total", "total", "จำนวนเงินทั้งหมด"])
            or ""
        ) or 0.0
        discount = parse_amount(
            _find_labeled_value(text, ["ส่วนลด", "discount", "หักส่วนลด"]) or ""
        ) or 0.0
        if grand_total == 0.0 and (sub_total or tax_total):
            grand_total = round(sub_total - discount + tax_total, 2)
        return InvoiceSummary(
            subTotal=sub_total,
            totalDiscount=discount,
            taxTotal=tax_total,
            grandTotal=grand_total,
        )

    def _validate_totals(self, summary: InvoiceSummary) -> bool:
        if summary.subTotal == 0.0 and summary.grandTotal == 0.0:
            return False
        computed = round(
            summary.subTotal - summary.totalDiscount + summary.taxTotal, 2
        )
        return abs(computed - summary.grandTotal) <= max(1.0, summary.grandTotal * 0.02)

    def parse(
        self,
        raw_text: str,
        source_path: str,
        buyer_verified: bool = True,
    ) -> ExtractionResult:
        errors: list[str] = []
        warnings: list[str] = []

        invoice_number = self._extract_invoice_number(raw_text)
        invoice_date = self._extract_date(raw_text)
        currency = self._extract_currency(raw_text)
        tax_ids = self._extract_tax_ids(raw_text)

        supplier = None
        buyer = None
        if tax_ids:
            supplier = self._party_around(raw_text, tax_ids[0])
            if len(tax_ids) > 1:
                buyer = self._party_around(raw_text, tax_ids[1])
            else:
                buyer_name = _find_labeled_value(
                    raw_text, ["ซื้อให้", "ผู้ซื้อ", "customer", "buyer", "ออกให้"]
                )
                buyer = PartyInfo(name=buyer_name or "UNKNOWN", taxId=None)

        line_items = self._extract_line_items(raw_text)
        summary = self._extract_summary(raw_text)

        captured = {
            "invoiceNumber": bool(invoice_number),
            "invoiceDate": bool(invoice_date),
            "currency": bool(currency),
            "supplier.name": bool(supplier and supplier.name != "UNKNOWN"),
            "supplier.address": bool(supplier and supplier.address),
            "supplier.taxId": bool(supplier and supplier.taxId),
            "buyer.name": bool(buyer and buyer.name != "UNKNOWN"),
            "buyer.address": bool(buyer and buyer.address),
            "buyer.taxId": bool(buyer and buyer.taxId),
            "lineItems": bool(line_items),
            "summary.subTotal": summary.subTotal > 0,
            "summary.taxTotal": summary.taxTotal >= 0 and (summary.taxTotal > 0 or summary.subTotal == 0),
            "summary.grandTotal": summary.grandTotal > 0,
        }

        captured_count = sum(1 for v in captured.values() if v)
        capture_rate = round(100.0 * captured_count / len(self.capture_fields), 1)

        is_tax_invoice = bool(tax_ids) or summary.grandTotal > 0
        if not is_tax_invoice:
            warnings.append("No tax id or total found; treated as non-tax document")

        totals_valid = self._validate_totals(summary)
        if not totals_valid and capture_rate >= 80:
            warnings.append("Totals could not be validated against line/summary values")

        taxinvoice = None
        if supplier and invoice_number and invoice_date:
            taxinvoice = TaxInvoiceData(
                invoiceNumber=invoice_number,
                invoiceDate=invoice_date,
                dueDate=None,
                currency=currency,
                supplier=supplier,
                buyer=buyer or PartyInfo(name="UNKNOWN"),
                lineItems=line_items,
                summary=summary,
            )

        if not is_tax_invoice or capture_rate < 80.0:
            status = ExtractionStatus.FAILED
        elif capture_rate >= 100.0 and totals_valid and buyer_verified:
            status = ExtractionStatus.SUCCESS
        else:
            status = ExtractionStatus.NEED_TRAIN

        if status == ExtractionStatus.FAILED and is_tax_invoice:
            warnings.append("Capture rate below 80%; routed to failed queue")

        logger.info(
            "Parsed {}: capture_rate={} status={}",
            source_path, capture_rate, status.value,
        )

        return ExtractionResult(
            status=status,
            capture_rate=capture_rate,
            source_path=source_path,
            taxinvoice=taxinvoice,
            raw_text=raw_text,
            errors=errors,
            warnings=warnings,
        )
