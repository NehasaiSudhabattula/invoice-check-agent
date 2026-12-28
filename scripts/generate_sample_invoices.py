"""Generate 20 realistic, typed sample PDF invoices and ground-truth expected.json.

Run from the project root:
    python scripts/generate_sample_invoices.py

Processing order matters:
- Files are numbered 01 through 20 so the eval script can process them in a
  fixed, repeatable order against a fresh seeded database.
- Case 12 (INV-2012) tests cumulative billing on top of case 02 (INV-2002).
- Case 16 (INV-2001) tests duplicate detection against case 01 (INV-2001).
- Case 20 (INV-2020) tests cumulative billing on top of case 06 (INV-2006)
  along with supplier mismatch and wrong total.
"""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = PROJECT_ROOT / "sample_invoices"
EXPECTED_PATH = PROJECT_ROOT / "expected.json"


INVOICE_SPECS = [
    {
        "filename": "01_valid_acme_full.pdf",
        "description": "Clean full match on PO-1001",
        "invoice_date": "2026-11-20",
        "expected_extracted": {
            "supplier": "Acme Office Supplies",
            "invoice_number": "INV-2001",
            "po_number": "PO-1001",
            "items": [
                {"name": "A4 Paper Box", "quantity": "10", "unit_price": "25.00"},
                {"name": "Laser Toner", "quantity": "2", "unit_price": "80.00"},
            ],
            "total": "410.00",
        },
        "expected_status": "READY",
        "expected_reasons": [],
    },
    {
        "filename": "02_valid_northstar_partial.pdf",
        "description": "Valid partial billing on PO-1002 (4 of 6 delivered USB-C Docks)",
        "invoice_date": "2026-11-21",
        "expected_extracted": {
            "supplier": "Northstar Tech Hardware",
            "invoice_number": "INV-2002",
            "po_number": "PO-1002",
            "items": [
                {"name": "USB-C Dock", "quantity": "4", "unit_price": "120.00"},
                {"name": "Wireless Mouse", "quantity": "5", "unit_price": "35.00"},
            ],
            "total": "655.00",
        },
        "expected_status": "READY",
        "expected_reasons": [],
    },
    {
        "filename": "03_valid_greenleaf_exact.pdf",
        "description": "Clean match on PO-1003 with decimal unit prices",
        "invoice_date": "2026-11-21",
        "expected_extracted": {
            "supplier": "GreenLeaf Packaging",
            "invoice_number": "INV-2003",
            "po_number": "PO-1003",
            "items": [
                {"name": "Shipping Carton", "quantity": "30", "unit_price": "3.50"},
                {"name": "Packing Tape Roll", "quantity": "10", "unit_price": "4.25"},
            ],
            "total": "147.50",
        },
        "expected_status": "READY",
        "expected_reasons": [],
    },
    {
        "filename": "04_valid_summit_clean.pdf",
        "description": "Clean match on PO-1004",
        "invoice_date": "2026-11-22",
        "expected_extracted": {
            "supplier": "Summit Industrial Tools",
            "invoice_number": "INV-2004",
            "po_number": "PO-1004",
            "items": [
                {"name": "Safety Gloves", "quantity": "25", "unit_price": "12.00"},
                {"name": "LED Work Light", "quantity": "4", "unit_price": "45.00"},
            ],
            "total": "480.00",
        },
        "expected_status": "READY",
        "expected_reasons": [],
    },
    {
        "filename": "05_valid_brightdesk_partial.pdf",
        "description": "Valid partial billing on PO-1005 (3 of 4 delivered chairs)",
        "invoice_date": "2026-11-22",
        "expected_extracted": {
            "supplier": "BrightDesk Furniture",
            "invoice_number": "INV-2005",
            "po_number": "PO-1005",
            "items": [
                {"name": "Ergonomic Chair", "quantity": "3", "unit_price": "250.00"},
                {"name": "Monitor Arm", "quantity": "4", "unit_price": "75.00"},
            ],
            "total": "1050.00",
        },
        "expected_status": "READY",
        "expected_reasons": [],
    },
    {
        "filename": "06_valid_metro_clean.pdf",
        "description": "Clean match on PO-1006",
        "invoice_date": "2026-11-23",
        "expected_extracted": {
            "supplier": "Metro Print Services",
            "invoice_number": "INV-2006",
            "po_number": "PO-1006",
            "items": [
                {"name": "Business Cards Pack", "quantity": "6", "unit_price": "30.00"},
                {"name": "Laminated Poster", "quantity": "3", "unit_price": "18.00"},
            ],
            "total": "234.00",
        },
        "expected_status": "READY",
        "expected_reasons": [],
    },
    {
        "filename": "07_po_not_found.pdf",
        "description": "References non-existent PO-9999",
        "invoice_date": "2026-11-23",
        "expected_extracted": {
            "supplier": "Phantom Vendors Inc",
            "invoice_number": "INV-2007",
            "po_number": "PO-9999",
            "items": [
                {"name": "Mystery Gadget", "quantity": "2", "unit_price": "50.00"},
            ],
            "total": "100.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["po_not_found"],
    },
    {
        "filename": "08_supplier_mismatch.pdf",
        "description": "Supplier name does not match PO-1001",
        "invoice_date": "2026-11-24",
        "expected_extracted": {
            "supplier": "Wrong Office Co",
            "invoice_number": "INV-2008",
            "po_number": "PO-1001",
            "items": [
                {"name": "A4 Paper Box", "quantity": "2", "unit_price": "25.00"},
            ],
            "total": "50.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["supplier_mismatch"],
    },
    {
        "filename": "09_price_mismatch_single.pdf",
        "description": "Unit price higher than PO-1004 ($14.50 vs $12.00)",
        "invoice_date": "2026-11-24",
        "expected_extracted": {
            "supplier": "Summit Industrial Tools",
            "invoice_number": "INV-2009",
            "po_number": "PO-1004",
            "items": [
                {"name": "Safety Gloves", "quantity": "5", "unit_price": "14.50"},
            ],
            "total": "72.50",
        },
        "expected_status": "HELD",
        "expected_reasons": ["price_mismatch"],
    },
    {
        "filename": "10_price_mismatch_small_diff.pdf",
        "description": "Unit price $0.05 above PO-1003 ($4.30 vs $4.25)",
        "invoice_date": "2026-11-25",
        "expected_extracted": {
            "supplier": "GreenLeaf Packaging",
            "invoice_number": "INV-2010",
            "po_number": "PO-1003",
            "items": [
                {"name": "Packing Tape Roll", "quantity": "5", "unit_price": "4.30"},
            ],
            "total": "21.50",
        },
        "expected_status": "HELD",
        "expected_reasons": ["price_mismatch"],
    },
    {
        "filename": "11_qty_exceeds_delivered_single.pdf",
        "description": "Single invoice bills 5 chairs when only 4 were delivered on PO-1005",
        "invoice_date": "2026-11-25",
        "expected_extracted": {
            "supplier": "BrightDesk Furniture",
            "invoice_number": "INV-2011",
            "po_number": "PO-1005",
            "items": [
                {"name": "Ergonomic Chair", "quantity": "5", "unit_price": "250.00"},
            ],
            "total": "1250.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["qty_exceeds_delivered"],
    },
    {
        "filename": "12_cumulative_qty_exceeded.pdf",
        "description": "Cumulative qty exceeds delivered: 3 docks here + 4 on INV-2002 = 7 > 6 delivered",
        "invoice_date": "2026-11-26",
        "expected_extracted": {
            "supplier": "Northstar Tech Hardware",
            "invoice_number": "INV-2012",
            "po_number": "PO-1002",
            "items": [
                {"name": "USB-C Dock", "quantity": "3", "unit_price": "120.00"},
            ],
            "total": "360.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["qty_exceeds_delivered"],
    },
    {
        "filename": "13_item_not_on_po.pdf",
        "description": "Includes Gold Foil Brochure which is not on PO-1006",
        "invoice_date": "2026-11-26",
        "expected_extracted": {
            "supplier": "Metro Print Services",
            "invoice_number": "INV-2013",
            "po_number": "PO-1006",
            "items": [
                {"name": "Business Cards Pack", "quantity": "2", "unit_price": "30.00"},
                {"name": "Gold Foil Brochure", "quantity": "1", "unit_price": "40.00"},
            ],
            "total": "100.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["item_not_on_po"],
    },
    {
        "filename": "14_wrong_total_overcharged.pdf",
        "description": "Printed total $145.00 does not equal calculated $130.00",
        "invoice_date": "2026-11-27",
        "expected_extracted": {
            "supplier": "Acme Office Supplies",
            "invoice_number": "INV-2014",
            "po_number": "PO-1001",
            "items": [
                {"name": "A4 Paper Box", "quantity": "2", "unit_price": "25.00"},
                {"name": "Laser Toner", "quantity": "1", "unit_price": "80.00"},
            ],
            "total": "145.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["wrong_total"],
    },
    {
        "filename": "15_wrong_total_penny_off.pdf",
        "description": "Printed total $35.01 is $0.01 above calculated $35.00",
        "invoice_date": "2026-11-27",
        "expected_extracted": {
            "supplier": "GreenLeaf Packaging",
            "invoice_number": "INV-2015",
            "po_number": "PO-1003",
            "items": [
                {"name": "Shipping Carton", "quantity": "10", "unit_price": "3.50"},
            ],
            "total": "35.01",
        },
        "expected_status": "HELD",
        "expected_reasons": ["wrong_total"],
    },
    {
        "filename": "16_duplicate_invoice.pdf",
        "description": "Reuses invoice number INV-2001 from 01_valid_acme_full.pdf",
        "invoice_date": "2026-11-28",
        "expected_extracted": {
            "supplier": "Acme Office Supplies",
            "invoice_number": "INV-2001",
            "po_number": "PO-1001",
            "items": [
                {"name": "A4 Paper Box", "quantity": "1", "unit_price": "25.00"},
            ],
            "total": "25.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["duplicate_invoice"],
    },
    {
        "filename": "17_missing_po_number.pdf",
        "description": "PO number is blank / unreadable",
        "invoice_date": "2026-11-28",
        "expected_extracted": {
            "supplier": "Acme Office Supplies",
            "invoice_number": "INV-2017",
            "po_number": None,
            "items": [
                {"name": "A4 Paper Box", "quantity": "2", "unit_price": "25.00"},
            ],
            "total": "50.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["missing_field"],
    },
    {
        "filename": "18_missing_invoice_number.pdf",
        "description": "Invoice number is blank / unreadable",
        "invoice_date": "2026-11-29",
        "expected_extracted": {
            "supplier": "Summit Industrial Tools",
            "invoice_number": None,
            "po_number": "PO-1004",
            "items": [
                {"name": "LED Work Light", "quantity": "1", "unit_price": "45.00"},
            ],
            "total": "45.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["missing_field"],
    },
    {
        "filename": "19_multi_issue_price_and_item.pdf",
        "description": "Price mismatch on Wireless Mouse and unlisted HDMI Cable",
        "invoice_date": "2026-11-29",
        "expected_extracted": {
            "supplier": "Northstar Tech Hardware",
            "invoice_number": "INV-2019",
            "po_number": "PO-1002",
            "items": [
                {"name": "Wireless Mouse", "quantity": "2", "unit_price": "42.00"},
                {"name": "HDMI Cable", "quantity": "3", "unit_price": "15.00"},
            ],
            "total": "129.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["price_mismatch", "item_not_on_po"],
    },
    {
        "filename": "20_multi_issue_supplier_qty_total.pdf",
        "description": "Supplier mismatch, cumulative qty exceeded (3+4=7 > 5), and wrong total",
        "invoice_date": "2026-11-30",
        "expected_extracted": {
            "supplier": "Metro Printing Ltd",
            "invoice_number": "INV-2020",
            "po_number": "PO-1006",
            "items": [
                {"name": "Laminated Poster", "quantity": "4", "unit_price": "18.00"},
            ],
            "total": "80.00",
        },
        "expected_status": "HELD",
        "expected_reasons": ["supplier_mismatch", "qty_exceeds_delivered", "wrong_total"],
    },
]


def draw_invoice_pdf(spec: dict, output_path: Path) -> None:
    """Render one clean, typed invoice PDF using ReportLab."""
    data = spec["expected_extracted"]
    c = canvas.Canvas(str(output_path), pagesize=LETTER)
    width, height = LETTER

    # Header bar
    c.setFillColor(colors.HexColor("#1E3A5F"))
    c.rect(0, height - 1.15 * inch, width, 1.15 * inch, fill=1, stroke=0)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 24)
    c.drawString(0.75 * inch, height - 0.72 * inch, "INVOICE")

    c.setFont("Helvetica", 11)
    supplier_text = data["supplier"] or ""
    c.drawRightString(width - 0.75 * inch, height - 0.65 * inch, supplier_text)
    c.setFont("Helvetica", 9)
    c.drawRightString(width - 0.75 * inch, height - 0.85 * inch, "Accounts Receivable")

    # Metadata block
    y = height - 1.75 * inch
    c.setFillColor(colors.HexColor("#1F2937"))
    c.setFont("Helvetica-Bold", 11)
    c.drawString(0.75 * inch, y, "Bill To:")
    c.setFont("Helvetica", 10)
    c.drawString(0.75 * inch, y - 16, "Campus Operations Department")
    c.drawString(0.75 * inch, y - 30, "100 University Ave, Building B")

    meta_x_label = width - 3.0 * inch
    meta_x_val = width - 0.75 * inch
    meta_rows = [
        ("Invoice Number:", data["invoice_number"] or ""),
        ("PO Number:", data["po_number"] or ""),
        ("Invoice Date:", spec["invoice_date"]),
        ("Supplier:", data["supplier"] or ""),
    ]
    for idx, (label, value) in enumerate(meta_rows):
        row_y = y - idx * 18
        c.setFont("Helvetica-Bold", 10)
        c.drawString(meta_x_label, row_y, label)
        c.setFont("Helvetica", 10)
        c.drawRightString(meta_x_val, row_y, value)

    # Line items table header
    table_top = y - 105
    c.setFillColor(colors.HexColor("#EEF2F6"))
    c.rect(0.75 * inch, table_top - 4, width - 1.5 * inch, 24, fill=1, stroke=0)

    c.setFillColor(colors.HexColor("#1E3A5F"))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(0.9 * inch, table_top + 4, "Item Description")
    c.drawRightString(4.75 * inch, table_top + 4, "Quantity")
    c.drawRightString(6.1 * inch, table_top + 4, "Unit Price")
    c.drawRightString(width - 0.9 * inch, table_top + 4, "Line Total")

    # Line items rows
    row_y = table_top - 24
    c.setFillColor(colors.HexColor("#1F2937"))
    c.setFont("Helvetica", 10)
    for item in data["items"]:
        qty = Decimal(item["quantity"])
        unit_price = Decimal(item["unit_price"])
        line_total = (qty * unit_price).quantize(Decimal("0.01"))

        c.drawString(0.9 * inch, row_y, item["name"])
        c.drawRightString(4.75 * inch, row_y, str(qty))
        c.drawRightString(6.1 * inch, row_y, f"${unit_price:,.2f}")
        c.drawRightString(width - 0.9 * inch, row_y, f"${line_total:,.2f}")

        c.setStrokeColor(colors.HexColor("#E5E7EB"))
        c.line(0.75 * inch, row_y - 8, width - 0.75 * inch, row_y - 8)
        row_y -= 26

    # Total box
    total_y = row_y - 20
    c.setFillColor(colors.HexColor("#1E3A5F"))
    c.rect(width - 3.1 * inch, total_y - 8, 2.35 * inch, 30, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 12)
    total_val = Decimal(data["total"]).quantize(Decimal("0.01"))
    c.drawString(width - 2.95 * inch, total_y + 2, "TOTAL:")
    c.drawRightString(width - 0.9 * inch, total_y + 2, f"${total_val:,.2f}")

    # Footer
    c.setFillColor(colors.HexColor("#6B7280"))
    c.setFont("Helvetica", 9)
    c.drawString(
        0.75 * inch,
        0.85 * inch,
        "Payment terms: Net 30. Please reference the Invoice Number and PO Number on all payments.",
    )
    c.drawString(
        0.75 * inch,
        0.65 * inch,
        "Generated sample invoice for AI Invoice Checker portfolio testing (fictional data).",
    )

    c.showPage()
    c.save()


def main() -> None:
    """Generate all 20 PDFs and write expected.json."""
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)

    for spec in INVOICE_SPECS:
        pdf_path = SAMPLE_DIR / spec["filename"]
        draw_invoice_pdf(spec, pdf_path)

    expected_payload = {
        "note": "Ground-truth expectations for sample_invoices/ processed in listed order against a fresh seeded DB.",
        "invoices": [
            {
                "filename": spec["filename"],
                "description": spec["description"],
                "expected_extracted": spec["expected_extracted"],
                "expected_status": spec["expected_status"],
                "expected_reasons": spec["expected_reasons"],
            }
            for spec in INVOICE_SPECS
        ],
    }
    EXPECTED_PATH.write_text(json.dumps(expected_payload, indent=2) + "\n", encoding="utf-8")
    print(f"Generated {len(INVOICE_SPECS)} PDFs in {SAMPLE_DIR}")
    print(f"Wrote expected results to {EXPECTED_PATH}")


if __name__ == "__main__":
    main()
