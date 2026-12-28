"""LLM-based structured invoice field extraction using LangChain.

Important design choice:
- The LLM's ONLY job is reading invoice text and returning structured fields.
- It NEVER checks math, POs, prices, or approval status.
- Numeric fields are asked for as strings in ``RawInvoiceSchema`` so providers
  do not hit JSON-schema ``Decimal`` bugs or float rounding issues. Pydantic
  then converts them to exact ``Decimal`` values inside ``ExtractedInvoice``.
"""

from __future__ import annotations

from typing import Any, Optional

from langchain.chat_models import init_chat_model
from pydantic import BaseModel, Field

from src.config import Settings, load_settings
from src.models import ExtractedInvoice, InvoiceItem


SYSTEM_PROMPT = """You extract structured data from typed invoice text.
Rules:
- Copy values faithfully from the invoice text. Do NOT do math or fix mistakes.
- Return null (None) for any field that is blank, missing, or unreadable.
- For quantity, unit_price, and total, return the exact number text shown (no '$' symbol needed).
- Extract every line item with its name, quantity, and unit_price.
"""


class RawInvoiceItem(BaseModel):
    """Schema passed to the LLM for one line item."""

    name: Optional[str] = Field(default=None, description="Product or service description")
    quantity: Optional[str] = Field(default=None, description="Quantity billed, as text")
    unit_price: Optional[str] = Field(default=None, description="Unit price shown on invoice, as text")


class RawInvoiceSchema(BaseModel):
    """Schema passed to LangChain's with_structured_output()."""

    supplier: Optional[str] = Field(default=None, description="Supplier or vendor name")
    invoice_number: Optional[str] = Field(default=None, description="Invoice number, or null if blank")
    po_number: Optional[str] = Field(default=None, description="Purchase order number, or null if blank")
    items: list[RawInvoiceItem] = Field(default_factory=list, description="All billed line items")
    total: Optional[str] = Field(default=None, description="Printed grand total shown on the invoice")


class ExtractionError(Exception):
    """Raised when the LLM cannot be configured or fails to extract fields."""


def raw_to_extracted(raw: RawInvoiceSchema) -> ExtractedInvoice:
    """Convert raw string-typed LLM output into a Decimal-safe ExtractedInvoice."""
    items = [
        InvoiceItem(name=item.name, quantity=item.quantity, unit_price=item.unit_price)
        for item in raw.items
    ]
    return ExtractedInvoice(
        supplier=raw.supplier,
        invoice_number=raw.invoice_number,
        po_number=raw.po_number,
        items=items,
        total=raw.total,
    )


def build_chat_model(settings: Optional[Settings] = None) -> Any:
    """Initialize a LangChain chat model from .env settings."""
    cfg = settings or load_settings()
    if not cfg.has_api_key:
        raise ExtractionError(
            "No API key found. Please copy .env.example to .env and add your MODEL_NAME and API_KEY."
        )
    return init_chat_model(
        cfg.model_name,
        temperature=0,
        api_key=cfg.api_key,
    )


def extract_invoice_fields(
    invoice_text: str,
    model: Optional[Any] = None,
    settings: Optional[Settings] = None,
) -> ExtractedInvoice:
    """Extract structured invoice data from plain text using an LLM.

    Args:
        invoice_text: Plain text read from the PDF by ``pdfplumber``.
        model: Optional LangChain chat model (or fake model for unit tests).
               Must support ``with_structured_output(schema)``.
        settings: Optional Settings object (defaults to loading ``.env``).
    """
    if not invoice_text.strip():
        raise ExtractionError("Cannot extract fields from empty invoice text.")

    chat_model = model if model is not None else build_chat_model(settings)
    try:
        structured = chat_model.with_structured_output(RawInvoiceSchema)
        result = structured.invoke(
            [
                ("system", SYSTEM_PROMPT),
                ("human", f"Extract the structured fields from this invoice:\n\n{invoice_text}"),
            ]
        )
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"LLM extraction failed: {exc}") from exc

    if isinstance(result, ExtractedInvoice):
        return result
    if isinstance(result, RawInvoiceSchema):
        return raw_to_extracted(result)
    if isinstance(result, dict):
        return raw_to_extracted(RawInvoiceSchema.model_validate(result))
    raise ExtractionError(f"Unexpected structured output type: {type(result).__name__}")
