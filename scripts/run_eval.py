"""Evaluate the real LLM against all 20 sample PDFs and expected.json.

How it stays repeatable:
- Uses a FRESH temporary SQLite database (never touches data/invoice_checker.db).
- Seeds POs and deliveries cleanly.
- Processes invoices in fixed sorted filename order (01 through 20), saving
  each checked invoice into the temp DB so duplicate (16) and cumulative
  billing (12 and 20) cases are tested realistically and repeatably.
- Writes measured results to data/eval_results.json for the Accuracy page.
  Never alters expected.json and never invents numbers.

Run from the project root:
    python scripts/run_eval.py
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sys
import tempfile

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.checker import check_invoice
from src.config import load_settings
from src.db import save_invoice_record
from src.extractor import ExtractionError, extract_invoice_fields
from src.models import CheckResult, ExtractedInvoice, quantize_money, to_decimal
from src.pdf_reader import PDFReadError, extract_text_from_pdf
from src.seed import seed_database


FIELD_NAMES = ("supplier", "invoice_number", "po_number", "total", "items")


def _norm_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text.lower() if text else None


def _norm_money(value: object) -> Decimal | None:
    dec = to_decimal(value)
    return quantize_money(dec) if dec is not None else None


def _norm_qty(value: object) -> Decimal | None:
    dec = to_decimal(value)
    return dec.normalize() if dec is not None else None


def _items_match(actual_items: list, expected_items: list[dict]) -> bool:
    """Compare extracted line items as an unordered list of (name, qty, price)."""
    if len(actual_items) != len(expected_items):
        return False

    def actual_key(item):
        return (
            _norm_str(item.name),
            _norm_qty(item.quantity),
            _norm_money(item.unit_price),
        )

    def expected_key(item):
        return (
            _norm_str(item.get("name")),
            _norm_qty(item.get("quantity")),
            _norm_money(item.get("unit_price")),
        )

    return sorted(actual_key(i) for i in actual_items) == sorted(expected_key(i) for i in expected_items)


def compare_fields(actual: ExtractedInvoice, expected: dict) -> dict[str, bool]:
    """Return True/False match for each tracked field."""
    return {
        "supplier": _norm_str(actual.supplier) == _norm_str(expected.get("supplier")),
        "invoice_number": _norm_str(actual.invoice_number) == _norm_str(expected.get("invoice_number")),
        "po_number": _norm_str(actual.po_number) == _norm_str(expected.get("po_number")),
        "total": _norm_money(actual.total) == _norm_money(expected.get("total")),
        "items": _items_match(actual.items, expected.get("items", [])),
    }


def main() -> int:
    settings = load_settings()
    if not settings.has_api_key:
        print(
            "No API key found in .env.\n"
            "Copy .env.example to .env, add MODEL_NAME and API_KEY, and re-run."
        )
        return 1

    expected_payload = json.loads(settings.expected_json_path.read_text(encoding="utf-8"))
    # Fixed sorted order guarantees repeatable cumulative-qty and duplicate checks.
    entries = sorted(expected_payload["invoices"], key=lambda item: item["filename"])

    print(f"Running evaluation with model: {settings.model_name}")
    print(f"Evaluating {len(entries)} PDFs against a fresh temporary SQLite DB...\n")

    per_field_hits = {name: 0 for name in FIELD_NAMES}
    total_fields_matched = 0
    total_fields_count = 0
    status_hits = 0
    reasons_hits = 0
    decision_hits = 0
    results: list[dict] = []

    with tempfile.TemporaryDirectory() as tmpdir:
        temp_db = Path(tmpdir) / "eval.db"
        seed_database(temp_db)

        for idx, entry in enumerate(entries, start=1):
            filename = entry["filename"]
            pdf_path = settings.sample_invoices_dir / filename
            thread_id = f"eval-{idx:02d}"
            expected_fields = entry["expected_extracted"]
            expected_status = entry["expected_status"]
            expected_reasons = entry["expected_reasons"]

            field_matches = {name: False for name in FIELD_NAMES}
            actual_status = "ERROR"
            actual_reasons: list[str] = []
            error_msg = None

            try:
                raw_text = extract_text_from_pdf(pdf_path)
                extracted = extract_invoice_fields(raw_text, settings=settings)
                field_matches = compare_fields(extracted, expected_fields)

                check_result: CheckResult = check_invoice(
                    extracted, db_path=temp_db, exclude_thread_id=thread_id
                )
                actual_status = check_result.status
                actual_reasons = check_result.reason_codes

                # Persist into temp DB so later cases see earlier non-rejected invoices.
                save_invoice_record(temp_db, thread_id, filename, extracted, check_result)
            except (PDFReadError, ExtractionError, Exception) as exc:
                error_msg = str(exc)

            matched_count = sum(1 for ok in field_matches.values() if ok)
            total_fields_matched += matched_count
            total_fields_count += len(FIELD_NAMES)
            for name, ok in field_matches.items():
                if ok:
                    per_field_hits[name] += 1

            status_match = actual_status == expected_status
            reasons_match = set(actual_reasons) == set(expected_reasons)
            decision_match = status_match and reasons_match

            if status_match:
                status_hits += 1
            if reasons_match:
                reasons_hits += 1
            if decision_match:
                decision_hits += 1

            badge = "PASS" if (decision_match and matched_count == len(FIELD_NAMES)) else "DIFF"
            print(
                f"[{idx:02d}/{len(entries)}] {badge} {filename} | "
                f"fields={matched_count}/{len(FIELD_NAMES)} | "
                f"status={actual_status} (exp {expected_status}) | "
                f"reasons={actual_reasons} (exp {expected_reasons})"
            )
            if error_msg:
                print(f"       error: {error_msg}")

            results.append(
                {
                    "filename": filename,
                    "expected_status": expected_status,
                    "actual_status": actual_status,
                    "expected_reasons": expected_reasons,
                    "actual_reasons": actual_reasons,
                    "status_match": status_match,
                    "reasons_match": reasons_match,
                    "decision_match": decision_match,
                    "fields_matched": matched_count,
                    "fields_total": len(FIELD_NAMES),
                    "field_details": field_matches,
                    "error": error_msg,
                }
            )

    total_invoices = len(entries)
    summary = {
        "run_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "model_name": settings.model_name,
        "total_invoices": total_invoices,
        "field_accuracy_pct": round((total_fields_matched / total_fields_count) * 100, 2)
        if total_fields_count
        else 0.0,
        "status_accuracy_pct": round((status_hits / total_invoices) * 100, 2)
        if total_invoices
        else 0.0,
        "decision_accuracy_pct": round((decision_hits / total_invoices) * 100, 2)
        if total_invoices
        else 0.0,
        "reasons_exact_count": reasons_hits,
        "per_field_accuracy": {
            name: round((hits / total_invoices) * 100, 2) if total_invoices else 0.0
            for name, hits in per_field_hits.items()
        },
        "results": results,
    }

    settings.eval_results_path.parent.mkdir(parents=True, exist_ok=True)
    settings.eval_results_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print("\n--- Evaluation Summary ---")
    print(f"Field accuracy   : {summary['field_accuracy_pct']:.1f}% ({total_fields_matched}/{total_fields_count})")
    print(f"Status accuracy  : {summary['status_accuracy_pct']:.1f}% ({status_hits}/{total_invoices})")
    print(f"Decision accuracy: {summary['decision_accuracy_pct']:.1f}% ({decision_hits}/{total_invoices})")
    print(f"Saved results to : {settings.eval_results_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
