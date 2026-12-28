"""Unit tests for the pure Python rule checker across all 20 scenarios."""

from decimal import Decimal
import json
from pathlib import Path

from src.checker import check_invoice
from src.db import record_human_decision, save_invoice_record
from src.models import ExtractedInvoice
from src.seed import seed_database


EXPECTED_PATH = Path(__file__).resolve().parent.parent / "expected.json"


def test_all_20_expected_scenarios_in_fixed_order(tmp_path) -> None:
    """Feed the ground-truth extracted data for all 20 samples through check_invoice.

    This proves our Python rule checker matches expected.json on every single
    case — including cumulative earlier billing (cases 12 and 20) and duplicate
    detection (case 16) — without calling a real LLM.
    """
    db_path = tmp_path / "eval_like.db"
    seed_database(db_path)

    expected_data = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    for idx, entry in enumerate(expected_data["invoices"], start=1):
        extracted = ExtractedInvoice.model_validate(entry["expected_extracted"])
        thread_id = f"test-{idx:02d}"

        result = check_invoice(extracted, db_path, exclude_thread_id=thread_id)
        assert result.status == entry["expected_status"], (
            f"{entry['filename']}: expected status {entry['expected_status']}, got {result.status} "
            f"with issues {result.reason_codes}"
        )
        assert set(result.reason_codes) == set(entry["expected_reasons"]), (
            f"{entry['filename']}: expected reasons {entry['expected_reasons']}, got {result.reason_codes}"
        )

        # Save each invoice so later cases see earlier non-rejected invoices.
        save_invoice_record(db_path, thread_id, entry["filename"], extracted, result)


def test_rejected_earlier_invoice_does_not_block_later_billing(tmp_path) -> None:
    """If an earlier invoice for 4 docks is REJECTED, billing 4 docks again is READY."""
    db_path = tmp_path / "reject_test.db"
    seed_database(db_path)

    first = ExtractedInvoice.model_validate(
        {
            "supplier": "Northstar Tech Hardware",
            "invoice_number": "INV-R1",
            "po_number": "PO-1002",
            "items": [{"name": "USB-C Dock", "quantity": "4", "unit_price": "120.00"}],
            "total": "480.00",
        }
    )
    res1 = check_invoice(first, db_path, exclude_thread_id="t1")
    assert res1.status == "READY"
    save_invoice_record(db_path, "t1", "first.pdf", first, res1)
    record_human_decision(db_path, "t1", "REJECTED", reason="Duplicate scan from vendor")

    second = ExtractedInvoice.model_validate(
        {
            "supplier": "Northstar Tech Hardware",
            "invoice_number": "INV-R2",
            "po_number": "PO-1002",
            "items": [{"name": "USB-C Dock", "quantity": "4", "unit_price": "120.00"}],
            "total": "480.00",
        }
    )
    res2 = check_invoice(second, db_path, exclude_thread_id="t2")
    assert res2.status == "READY"
    assert res2.reason_codes == []


def test_repeated_line_item_in_same_invoice_is_summed(tmp_path) -> None:
    """Two lines for Ergonomic Chair (3 + 2 = 5 > 4 delivered) must hold the invoice."""
    db_path = tmp_path / "repeat_line.db"
    seed_database(db_path)

    invoice = ExtractedInvoice.model_validate(
        {
            "supplier": "BrightDesk Furniture",
            "invoice_number": "INV-SPLIT",
            "po_number": "PO-1005",
            "items": [
                {"name": "Ergonomic Chair", "quantity": "3", "unit_price": "250.00"},
                {"name": "Ergonomic Chair", "quantity": "2", "unit_price": "250.00"},
            ],
            "total": "1250.00",
        }
    )
    res = check_invoice(invoice, db_path)
    assert res.status == "HELD"
    assert res.reason_codes == ["qty_exceeds_delivered"]
    assert res.calculated_total == Decimal("1250.00")


def test_empty_items_and_missing_total_trigger_missing_field(tmp_path) -> None:
    db_path = tmp_path / "missing.db"
    seed_database(db_path)

    invoice = ExtractedInvoice(
        supplier="Acme Office Supplies",
        invoice_number="INV-EMPTY",
        po_number="PO-1001",
        items=[],
        total=None,
    )
    res = check_invoice(invoice, db_path)
    assert res.status == "HELD"
    assert res.reason_codes == ["missing_field"]
    assert res.calculated_total is None


def test_pdf_reader_rejects_empty_bytes() -> None:
    import pytest
    from src.pdf_reader import PDFReadError, extract_text_from_pdf

    with pytest.raises(PDFReadError, match="empty"):
        extract_text_from_pdf(b"")
