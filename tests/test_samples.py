"""Tests verifying the 20 sample PDF invoices and expected.json."""

import json
from pathlib import Path

import pdfplumber


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = PROJECT_ROOT / "sample_invoices"
EXPECTED_PATH = PROJECT_ROOT / "expected.json"

ALL_REASON_CODES = {
    "missing_field",
    "po_not_found",
    "supplier_mismatch",
    "item_not_on_po",
    "price_mismatch",
    "qty_exceeds_delivered",
    "wrong_total",
    "duplicate_invoice",
}


def _load_expected() -> list[dict]:
    data = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    return data["invoices"]


def test_exactly_20_sample_pdfs_match_expected_json() -> None:
    expected = _load_expected()
    assert len(expected) == 20

    pdf_files = sorted(p.name for p in SAMPLE_DIR.glob("*.pdf"))
    expected_files = [item["filename"] for item in expected]
    assert pdf_files == sorted(expected_files)
    # Also confirm expected.json itself is already in fixed sorted order.
    assert expected_files == sorted(expected_files)


def test_expected_json_covers_all_eight_hold_reasons() -> None:
    expected = _load_expected()
    seen_reasons = set()
    ready_count = 0
    for entry in expected:
        if entry["expected_status"] == "READY":
            ready_count += 1
            assert entry["expected_reasons"] == []
        else:
            assert entry["expected_status"] == "HELD"
            assert len(entry["expected_reasons"]) >= 1
            seen_reasons.update(entry["expected_reasons"])

    assert ready_count >= 5
    assert seen_reasons == ALL_REASON_CODES


def test_every_sample_pdf_is_readable_by_pdfplumber() -> None:
    for entry in _load_expected():
        pdf_path = SAMPLE_DIR / entry["filename"]
        assert pdf_path.exists()
        with pdfplumber.open(pdf_path) as pdf:
            assert len(pdf.pages) >= 1
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        assert "INVOICE" in text
        assert "TOTAL:" in text
        expected_fields = entry["expected_extracted"]
        if expected_fields["supplier"]:
            assert expected_fields["supplier"] in text
        if expected_fields["invoice_number"]:
            assert expected_fields["invoice_number"] in text
        if expected_fields["po_number"]:
            assert expected_fields["po_number"] in text
        for item in expected_fields["items"]:
            assert item["name"] in text
