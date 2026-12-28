"""Early smoke check: test the real LLM on 3 diverse sample PDFs.

Run from the project root after adding MODEL_NAME and API_KEY to .env:
    python scripts/test_real_extraction.py
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_settings
from src.extractor import ExtractionError, extract_invoice_fields
from src.pdf_reader import extract_text_from_pdf


SAMPLE_FILES = [
    "01_valid_acme_full.pdf",
    "14_wrong_total_overcharged.pdf",
    "17_missing_po_number.pdf",
]


def main() -> int:
    settings = load_settings()
    if not settings.has_api_key:
        print(
            "No API key configured yet.\n"
            "Please copy .env.example to .env and add your MODEL_NAME and API_KEY, then re-run."
        )
        return 1

    expected_data = json.loads(settings.expected_json_path.read_text(encoding="utf-8"))
    expected_by_name = {entry["filename"]: entry["expected_extracted"] for entry in expected_data["invoices"]}

    print(f"Testing model: {settings.model_name}\n")
    for filename in SAMPLE_FILES:
        pdf_path = settings.sample_invoices_dir / filename
        text = extract_text_from_pdf(pdf_path)
        try:
            extracted = extract_invoice_fields(text, settings=settings)
        except ExtractionError as exc:
            print(f"[ERROR] {filename}: {exc}")
            return 2

        exp = expected_by_name[filename]
        print(f"=== {filename} ===")
        print(f"  supplier      : {extracted.supplier!r} (expected {exp['supplier']!r})")
        print(f"  invoice_number: {extracted.invoice_number!r} (expected {exp['invoice_number']!r})")
        print(f"  po_number     : {extracted.po_number!r} (expected {exp['po_number']!r})")
        print(f"  total         : {str(extracted.total) if extracted.total is not None else None!r} (expected {exp['total']!r})")
        print(f"  items ({len(extracted.items)} expected {len(exp['items'])}):")
        for item in extracted.items:
            print(f"    - {item.name!r} | qty={item.quantity} | unit_price={item.unit_price}")
        print()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
