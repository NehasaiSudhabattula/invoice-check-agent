"""Pure Python 3-way invoice checker (Invoice vs. PO vs. Delivery records).

Why Python and NOT the LLM?
- LLMs are good at reading messy text, but unreliable at exact arithmetic
  and strict business rules.
- Every comparison here uses ``Decimal`` for exact money and quantity math.
- Any single failed rule holds the invoice with a clear human-readable reason.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Optional

from src.db import (
    get_deliveries_for_po,
    get_previously_billed_qty,
    get_purchase_order,
    invoice_number_exists,
)
from src.models import (
    CheckIssue,
    CheckResult,
    ExtractedInvoice,
    LineComparison,
    quantize_money,
)


def _norm(text: Optional[str]) -> str:
    """Normalize text for case-insensitive, whitespace-trimmed comparisons."""
    return (text or "").strip().lower()


def _fmt_money(amount: Decimal) -> str:
    """Format a Decimal as a clean currency string like '$12.50'."""
    return f"${quantize_money(amount):,.2f}"


def _fmt_qty(qty: Decimal) -> str:
    """Format a quantity without trailing zeros like '4' instead of '4.00'."""
    normalized = qty.normalize()
    return format(normalized, "f")


def check_invoice(
    extracted: ExtractedInvoice,
    db_path: Path,
    exclude_thread_id: Optional[str] = None,
) -> CheckResult:
    """Check an extracted invoice against PO, deliveries, and prior invoices.

    Hold rules (all 8):
      1. ``missing_field``        - required invoice or line-item field unreadable
      2. ``duplicate_invoice``    - invoice number already exists in the database
      3. ``po_not_found``         - PO number does not exist in purchase_orders
      4. ``supplier_mismatch``    - invoice supplier differs from PO supplier
      5. ``item_not_on_po``       - billed item is not listed on the PO
      6. ``price_mismatch``       - billed unit price differs from PO unit price
      7. ``qty_exceeds_delivered``- (previously billed non-rejected + this invoice) > delivered
      8. ``wrong_total``          - printed total != sum(quantity * unit_price)
    """
    issues: list[CheckIssue] = []
    comparisons: list[LineComparison] = []

    # 1. Check required top-level fields.
    if not extracted.supplier:
        issues.append(CheckIssue(code="missing_field", message="Supplier name is missing or unreadable."))
    if not extracted.invoice_number:
        issues.append(CheckIssue(code="missing_field", message="Invoice number is missing or unreadable."))
    if not extracted.po_number:
        issues.append(CheckIssue(code="missing_field", message="PO number is missing or unreadable."))
    if extracted.total is None:
        issues.append(CheckIssue(code="missing_field", message="Invoice total is missing or unreadable."))
    if not extracted.items:
        issues.append(CheckIssue(code="missing_field", message="No line items could be read from the invoice."))

    # Check required fields inside each line item.
    all_items_complete = bool(extracted.items)
    for idx, item in enumerate(extracted.items, start=1):
        label = item.name or f"Line {idx}"
        if not item.name:
            issues.append(
                CheckIssue(code="missing_field", message=f"Line {idx}: item name is missing or unreadable.")
            )
            all_items_complete = False
        if item.quantity is None or item.quantity <= Decimal("0"):
            issues.append(
                CheckIssue(
                    code="missing_field",
                    message=f"{label}: quantity is missing, unreadable, or not greater than zero.",
                    item_name=item.name,
                )
            )
            all_items_complete = False
        if item.unit_price is None or item.unit_price < Decimal("0"):
            issues.append(
                CheckIssue(
                    code="missing_field",
                    message=f"{label}: unit price is missing, unreadable, or negative.",
                    item_name=item.name,
                )
            )
            all_items_complete = False

    # 2. Check duplicate invoice number.
    if extracted.invoice_number and invoice_number_exists(
        db_path, extracted.invoice_number, exclude_thread_id=exclude_thread_id
    ):
        issues.append(
            CheckIssue(
                code="duplicate_invoice",
                message=f"Duplicate invoice number '{extracted.invoice_number}' already exists in records.",
                actual=extracted.invoice_number,
            )
        )

    # 3. Look up PO and deliveries (only if PO number is readable).
    po = None
    if extracted.po_number:
        po = get_purchase_order(db_path, extracted.po_number)
        if po is None:
            issues.append(
                CheckIssue(
                    code="po_not_found",
                    message=f"Purchase order '{extracted.po_number}' was not found.",
                    actual=extracted.po_number,
                )
            )

    # 4. Compare supplier against PO.
    if po is not None and extracted.supplier:
        if _norm(extracted.supplier) != _norm(po.supplier):
            issues.append(
                CheckIssue(
                    code="supplier_mismatch",
                    message=(
                        f"Supplier mismatch: invoice says '{extracted.supplier}', "
                        f"but {po.po_number} is for '{po.supplier}'."
                    ),
                    expected=po.supplier,
                    actual=extracted.supplier,
                )
            )

    # 5, 6, 7. Compare each line item against PO and deliveries (including prior non-rejected billing).
    if po is not None:
        po_items_by_key = {_norm(item.item_name): item for item in po.items}
        delivered_by_key: dict[str, Decimal] = {}
        for delivery in get_deliveries_for_po(db_path, po.po_number):
            key = _norm(delivery.item_name)
            delivered_by_key[key] = delivered_by_key.get(key, Decimal("0")) + delivery.delivered_qty

        # Track quantity billed across repeated lines within THIS same invoice too.
        in_invoice_billed: dict[str, Decimal] = {}

        for item in extracted.items:
            item_label = item.name or "(unreadable item)"
            key = _norm(item.name)

            if not item.name or key not in po_items_by_key:
                if item.name:
                    issues.append(
                        CheckIssue(
                            code="item_not_on_po",
                            message=f"Item '{item.name}' is not listed on {po.po_number}.",
                            item_name=item.name,
                            expected="Item on PO",
                            actual=item.name,
                        )
                    )
                comparisons.append(
                    LineComparison(
                        item_name=item_label,
                        billed_qty=item.quantity,
                        delivered_qty=None,
                        ordered_qty=None,
                        billed_price=quantize_money(item.unit_price) if item.unit_price is not None else None,
                        po_price=None,
                        status="mismatch",
                        note="Item not on PO" if item.name else "Unreadable item name",
                    )
                )
                continue

            po_item = po_items_by_key[key]
            delivered_qty = delivered_by_key.get(key, Decimal("0"))
            prior_billed = get_previously_billed_qty(
                db_path, po.po_number, po_item.item_name, exclude_thread_id=exclude_thread_id
            )

            notes: list[str] = []
            row_status = "ok"

            # 6. Price check (exact Decimal comparison to 2 decimal places).
            if item.unit_price is not None:
                billed_price = quantize_money(item.unit_price)
                po_price = quantize_money(po_item.unit_price)
                if billed_price != po_price:
                    row_status = "mismatch"
                    notes.append(f"Price {_fmt_money(billed_price)} vs PO {_fmt_money(po_price)}")
                    issues.append(
                        CheckIssue(
                            code="price_mismatch",
                            message=(
                                f"Price mismatch for '{po_item.item_name}': "
                                f"billed {_fmt_money(billed_price)} vs PO {_fmt_money(po_price)}."
                            ),
                            item_name=po_item.item_name,
                            expected=_fmt_money(po_price),
                            actual=_fmt_money(billed_price),
                        )
                    )

            # 7. Cumulative quantity check: earlier non-rejected invoices + this invoice <= delivered.
            if item.quantity is not None and item.quantity > Decimal("0"):
                new_in_invoice = in_invoice_billed.get(key, Decimal("0")) + item.quantity
                in_invoice_billed[key] = new_in_invoice
                cumulative_qty = prior_billed + new_in_invoice

                if prior_billed > Decimal("0"):
                    notes.append(f"Prev. billed: {_fmt_qty(prior_billed)}")

                if cumulative_qty > delivered_qty:
                    row_status = "mismatch"
                    if prior_billed > Decimal("0"):
                        msg = (
                            f"Quantity exceeds delivered for '{po_item.item_name}': "
                            f"{_fmt_qty(new_in_invoice)} on this invoice + "
                            f"{_fmt_qty(prior_billed)} previously billed = {_fmt_qty(cumulative_qty)}, "
                            f"but only {_fmt_qty(delivered_qty)} delivered."
                        )
                    else:
                        msg = (
                            f"Quantity exceeds delivered for '{po_item.item_name}': "
                            f"billed {_fmt_qty(new_in_invoice)}, but only {_fmt_qty(delivered_qty)} delivered."
                        )
                    notes.append(f"Total billed {_fmt_qty(cumulative_qty)} > delivered {_fmt_qty(delivered_qty)}")
                    issues.append(
                        CheckIssue(
                            code="qty_exceeds_delivered",
                            message=msg,
                            item_name=po_item.item_name,
                            expected=f"<= {_fmt_qty(delivered_qty)}",
                            actual=_fmt_qty(cumulative_qty),
                        )
                    )

            comparisons.append(
                LineComparison(
                    item_name=po_item.item_name,
                    billed_qty=item.quantity,
                    delivered_qty=delivered_qty,
                    ordered_qty=po_item.ordered_qty,
                    billed_price=quantize_money(item.unit_price) if item.unit_price is not None else None,
                    po_price=quantize_money(po_item.unit_price),
                    status=row_status,
                    note="; ".join(notes) if notes else "OK",
                )
            )
    else:
        # Still provide comparison rows for UI even when PO is missing/not found.
        for item in extracted.items:
            comparisons.append(
                LineComparison(
                    item_name=item.name or "(unreadable item)",
                    billed_qty=item.quantity,
                    billed_price=quantize_money(item.unit_price) if item.unit_price is not None else None,
                    status="mismatch",
                    note="PO not found" if extracted.po_number else "PO number missing",
                )
            )

    # 8. Check grand total math using exact Decimal arithmetic.
    calculated_total: Optional[Decimal] = None
    if all_items_complete:
        raw_sum = sum(
            (item.line_total for item in extracted.items if item.line_total is not None),
            Decimal("0"),
        )
        calculated_total = quantize_money(raw_sum)
        if extracted.total is not None:
            printed_total = quantize_money(extracted.total)
            if printed_total != calculated_total:
                issues.append(
                    CheckIssue(
                        code="wrong_total",
                        message=(
                            f"Wrong total: invoice shows {_fmt_money(printed_total)}, "
                            f"but line items add up to {_fmt_money(calculated_total)}."
                        ),
                        expected=_fmt_money(calculated_total),
                        actual=_fmt_money(printed_total),
                    )
                )

    status = "READY" if not issues else "HELD"
    return CheckResult(
        status=status,
        issues=issues,
        calculated_total=calculated_total,
        line_comparisons=comparisons,
    )
