"""Unit tests for the LLM extractor using a fake model (no API key needed)."""

from decimal import Decimal

import pytest

from src.config import Settings
from src.extractor import (
    ExtractionError,
    RawInvoiceItem,
    RawInvoiceSchema,
    extract_invoice_fields,
)


class FakeStructuredRunnable:
    def __init__(self, response) -> None:
        self._response = response
        self.last_messages = None

    def invoke(self, messages):
        self.last_messages = messages
        return self._response


class FakeChatModel:
    def __init__(self, response) -> None:
        self.runnable = FakeStructuredRunnable(response)
        self.requested_schema = None

    def with_structured_output(self, schema):
        self.requested_schema = schema
        return self.runnable


def test_extract_invoice_fields_converts_strings_to_decimal() -> None:
    fake_raw = RawInvoiceSchema(
        supplier="Acme Office Supplies",
        invoice_number="INV-2001",
        po_number="PO-1001",
        items=[
            RawInvoiceItem(name="A4 Paper Box", quantity="10", unit_price="$25.00"),
            RawInvoiceItem(name="Laser Toner", quantity="2", unit_price="80.00"),
        ],
        total="$410.00",
    )
    fake_model = FakeChatModel(fake_raw)

    result = extract_invoice_fields("INVOICE INV-2001 ...", model=fake_model)

    assert fake_model.requested_schema is RawInvoiceSchema
    assert result.supplier == "Acme Office Supplies"
    assert result.invoice_number == "INV-2001"
    assert result.po_number == "PO-1001"
    assert result.items[0].unit_price == Decimal("25.00")
    assert result.items[1].quantity == Decimal("2")
    assert result.total == Decimal("410.00")


def test_extract_invoice_fields_handles_missing_values() -> None:
    fake_raw = RawInvoiceSchema(
        supplier="Acme Office Supplies",
        invoice_number="INV-2017",
        po_number=None,
        items=[RawInvoiceItem(name="A4 Paper Box", quantity="2", unit_price="25.00")],
        total="50.00",
    )
    result = extract_invoice_fields("INVOICE INV-2017", model=FakeChatModel(fake_raw))
    assert result.po_number is None


def test_extract_invoice_fields_rejects_empty_text() -> None:
    with pytest.raises(ExtractionError, match="empty"):
        extract_invoice_fields("   ", model=FakeChatModel({}))


def test_extract_invoice_fields_requires_api_key_when_no_fake_model(tmp_path) -> None:
    settings = Settings(
        model_name="openai:gpt-4o-mini",
        api_key="",
        database_path=tmp_path / "a.db",
        checkpoint_db_path=tmp_path / "c.sqlite",
        sample_invoices_dir=tmp_path / "samples",
        expected_json_path=tmp_path / "expected.json",
        eval_results_path=tmp_path / "eval.json",
    )
    with pytest.raises(ExtractionError, match="No API key found"):
        extract_invoice_fields("INVOICE text", settings=settings)
