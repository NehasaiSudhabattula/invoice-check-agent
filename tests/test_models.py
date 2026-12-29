"""Unit tests for configuration and Pydantic data models."""

from decimal import Decimal

from src.config import load_settings, verify_app_password
from src.models import (
    CheckIssue,
    CheckResult,
    ExtractedInvoice,
    InvoiceItem,
    quantize_money,
    to_decimal,
)


def test_to_decimal_handles_currency_strings_and_blanks() -> None:
    assert to_decimal("$1,250.50") == Decimal("1250.50")
    assert to_decimal(" 42.10 ") == Decimal("42.10")
    assert to_decimal(10) == Decimal("10")
    assert to_decimal("") is None
    assert to_decimal(None) is None
    assert to_decimal("N/A") is None
    assert to_decimal(True) is None


def test_quantize_money_avoids_float_errors() -> None:
    # Classic float trap: 0.1 + 0.2 == 0.30000000000000004
    total = Decimal("0.10") + Decimal("0.20")
    assert quantize_money(total) == Decimal("0.30")


def test_invoice_item_line_total_uses_decimal() -> None:
    item = InvoiceItem(name="Paper Box", quantity="3", unit_price="$19.99")
    assert item.quantity == Decimal("3")
    assert item.unit_price == Decimal("19.99")
    assert item.line_total == Decimal("59.97")


def test_invoice_item_line_total_none_when_incomplete() -> None:
    item = InvoiceItem(name="Paper Box", quantity=None, unit_price="10.00")
    assert item.line_total is None


def test_extracted_invoice_normalizes_blank_strings() -> None:
    inv = ExtractedInvoice(
        supplier="  ",
        invoice_number="INV-100",
        po_number="",
        items=[],
        total="$100",
    )
    assert inv.supplier is None
    assert inv.invoice_number == "INV-100"
    assert inv.po_number is None
    assert inv.total == Decimal("100.00")


def test_check_result_reason_codes_are_unique_and_ordered() -> None:
    res = CheckResult(
        status="HELD",
        issues=[
            CheckIssue(code="price_mismatch", message="Price differs for A"),
            CheckIssue(code="price_mismatch", message="Price differs for B"),
            CheckIssue(code="wrong_total", message="Total does not match"),
        ],
    )
    assert res.reason_codes == ["price_mismatch", "wrong_total"]


def test_load_settings_defaults_without_api_key(monkeypatch) -> None:
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("MODEL_NAME", "openai:gpt-4o-mini")
    settings = load_settings()
    assert settings.model_name == "openai:gpt-4o-mini"
    assert settings.model_provider == "openai"
    assert settings.has_api_key is False


def test_load_settings_reads_from_streamlit_secrets(monkeypatch) -> None:
    import streamlit as st

    monkeypatch.delenv("MODEL_NAME", raising=False)
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.setattr(
        st,
        "secrets",
        {
            "MODEL_NAME": "groq:openai/gpt-oss-120b",
            "API_KEY": "fake-secret-for-test",
            "APP_PASSWORD": "test-access-password",
        },
    )
    settings = load_settings()
    assert settings.model_name == "groq:openai/gpt-oss-120b"
    assert settings.api_key == "fake-secret-for-test"
    assert settings.app_password == "test-access-password"
    assert settings.has_api_key is True
    assert settings.has_app_password is True


def test_verify_app_password_fails_closed_and_matches_exact() -> None:
    assert verify_app_password("", "") is False
    assert verify_app_password("anything", "") is False
    assert verify_app_password("", "correct-pass") is False
    assert verify_app_password("wrong-pass", "correct-pass") is False
    assert verify_app_password("correct-pass", "correct-pass") is True
