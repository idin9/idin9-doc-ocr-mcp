"""Cross-reference extracted supplier/buyer data against the contacts table."""

from __future__ import annotations

from typing import Optional

from loguru import logger

from ..models.schema import PartyInfo
from ..storage.db import Database


class ContactsMatcher:
    """Verify parties using the canonical contacts database."""

    def __init__(self, database: Database) -> None:
        self.db = database

    def match_supplier(self, tax_id: Optional[str]) -> Optional[str]:
        if not tax_id:
            return None
        contact = self.db.get_contact(tax_id)
        if contact:
            canonical = contact.get("company_name_th") or contact.get(
                "company_name_en"
            )
            logger.debug("Supplier {} matched to contact", tax_id)
            return canonical
        return None

    def verify_buyer(self, buyer: PartyInfo) -> bool:
        if not buyer.taxId:
            return False
        contact = self.db.get_contact(buyer.taxId)
        if not contact:
            return False
        stored_name = (contact.get("company_name_th") or "").strip()
        if stored_name and buyer.name and buyer.name != "UNKNOWN":
            if stored_name in buyer.name or buyer.name in stored_name:
                return True
            return False
        return True

    def ensure_supplier(self, party: PartyInfo) -> None:
        if party.taxId and not self.db.get_contact(party.taxId):
            self.db.add_contact(
                tax_id=party.taxId,
                company_name_th=party.name if party.name != "UNKNOWN" else None,
            )
            logger.info("Auto-registered supplier contact {}", party.taxId)
