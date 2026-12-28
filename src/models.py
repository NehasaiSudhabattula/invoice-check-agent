"""Pydantic data models shared across extraction, checking, storage, and UI.

Money rule:
- Always use ``Decimal`` (never ``float``) for unit prices and totals.
- Helper ``to_decimal`` parses strings like "$1,250.00" or numbers cleanly
  and rounds to 2 decimal places for currency consistency.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


MONEY_QUANT = Decimal("0.01")


def to_decimal(value: object) -> Optional[Decimal]:
    """Convert a money or quantity value into a Decimal, or None if blank/invalid."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    text = str(value).strip()
    if not text:
        return None
    # Remove common currency symbols and thousands separators.
    cleaned = text.replace("$", "").replace(",", "").strip()
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def quantize_money(amount: Decimal) -> Decimal:
    """Round a Decimal to 2 decimal places using standard half-up rounding."""
    return amount.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


class InvoiceItem(BaseModel):
    """A single line item extracted from an invoice PDF."""

    name: Optional[str] = Field(default=None, description="Product or service name")
    quantity: Optional[Decimal] = Field(default=None, description="Quantity billed")
    unit_price: Optional[Decimal] = Field(default=None, description="Price per unit")

    @field_validator("quantity", "unit_price", mode="before")
    @classmethod
    def parse_decimal(cls, value: object) -> Optional[Decimal]:
        return to_decimal(value)

    @property
    def line_total(self) -> Optional[Decimal]:
        """Compute quantity * unit_price using Decimal, if both are present."""
        if self.quantity is None or self.unit_price is None:
            return None
        return quantize_money(self.quantity * self.unit_price)


class ExtractedInvoice(BaseModel):
    """Structured invoice fields extracted by the LLM."""

    supplier: Optional[str] = Field(default=None, description="Supplier or vendor name")
    invoice_number: Optional[str] = Field(default=None, description="Unique invoice ID")
    po_number: Optional[str] = Field(default=None, description="Purchase order number")
    items: list[InvoiceItem] = Field(default_factory=list, description="Billed line items")
    total: Optional[Decimal] = Field(default=None, description="Invoice grand total")

    @field_validator("supplier", "invoice_number", "po_number", mode="before")
    @classmethod
    def normalize_blank_str(cls, value: object) -> Optional[str]:
        if value is None:
            return None
        text = str(value).strip()
        return text if text else None

    @field_validator("total", mode="before")
    @classmethod
    def parse_total(cls, value: object) -> Optional[Decimal]:
        parsed = to_decimal(value)
        return quantize_money(parsed) if parsed is not None else None


class POItem(BaseModel):
    """A single line item from a Purchase Order stored in SQLite."""

    item_name: str
    ordered_qty: Decimal
    unit_price: Decimal


class PurchaseOrder(BaseModel):
    """A Purchase Order record with its ordered items."""

    po_number: str
    supplier: str
    items: list[POItem]


class DeliveryRecord(BaseModel):
    """A delivery record showing how many units of an item actually arrived."""

    po_number: str
    item_name: str
    delivered_qty: Decimal
    delivered_date: str


# Every possible hold reason code produced by the rule checker.
ReasonCode = Literal[
    "missing_field",
    "po_not_found",
    "supplier_mismatch",
    "item_not_on_po",
    "price_mismatch",
    "qty_exceeds_delivered",
    "wrong_total",
    "duplicate_invoice",
]


class CheckIssue(BaseModel):
    """A single rule failure explaining why an invoice must be held."""

    code: ReasonCode
    message: str
    item_name: Optional[str] = None
    expected: Optional[str] = None
    actual: Optional[str] = None


class LineComparison(BaseModel):
    """Side-by-side comparison row for one line item in the UI."""

    item_name: str
    billed_qty: Optional[Decimal] = None
    delivered_qty: Optional[Decimal] = None
    ordered_qty: Optional[Decimal] = None
    billed_price: Optional[Decimal] = None
    po_price: Optional[Decimal] = None
    status: Literal["ok", "mismatch"] = "ok"
    note: str = ""


class CheckResult(BaseModel):
    """Outcome of running pure Python 3-way matching on an invoice."""

    status: Literal["READY", "HELD"]
    issues: list[CheckIssue] = Field(default_factory=list)
    calculated_total: Optional[Decimal] = None
    line_comparisons: list[LineComparison] = Field(default_factory=list)

    @property
    def reason_codes(self) -> list[str]:
        """Return unique issue codes in order for easy testing and display."""
        seen: list[str] = []
        for issue in self.issues:
            if issue.code not in seen:
                seen.append(issue.code)
        return seen
