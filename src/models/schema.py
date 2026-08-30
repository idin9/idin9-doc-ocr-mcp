"""Pydantic V2 data models for the canonical Sora-Note tax invoice shape."""

from __future__ import annotations

import re
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class ExtractionStatus(str, Enum):
    SUCCESS = "success"
    NEED_TRAIN = "need_train"
    FAILED = "failed"


class PartyInfo(BaseModel):
    name: str
    address: Optional[str] = None
    taxId: Optional[str] = Field(default=None, description="13-digit Thai tax id")

    @field_validator("taxId")
    @classmethod
    def _validate_tax_id(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        digits = re.sub(r"\D", "", value)
        if len(digits) != 13:
            raise ValueError("taxId must contain exactly 13 digits")
        return digits


class LineItem(BaseModel):
    description: str
    quantity: float
    unitPrice: float
    discount: float = 0.0
    taxRate: float = 7.0
    taxAmount: float = 0.0
    total: float


class InvoiceSummary(BaseModel):
    subTotal: float
    totalDiscount: float = 0.0
    taxTotal: float = 0.0
    grandTotal: float


class TaxInvoiceData(BaseModel):
    invoiceNumber: str
    invoiceDate: str
    dueDate: Optional[str] = None
    currency: str = "THB"
    supplier: PartyInfo
    buyer: PartyInfo
    lineItems: list[LineItem] = Field(default_factory=list)
    summary: InvoiceSummary


class ExtractionResult(BaseModel):
    status: ExtractionStatus
    capture_rate: float = Field(ge=0.0, le=100.0)
    source_path: str
    taxinvoice: Optional[TaxInvoiceData] = None
    raw_text: str = ""
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
