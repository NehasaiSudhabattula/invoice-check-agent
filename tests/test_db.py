"""Unit tests for SQLite database helpers, seeding, and audit logging."""

from decimal import Decimal

import pytest

from src.db import (
    add_audit_log,
    get_all_purchase_orders,
    get_audit_logs,
    get_dashboard_counts,
    get_deliveries_for_po,
    get_invoice_by_thread,
    get_previously_billed_qty,
    get_purchase_order,
    invoice_number_exists,
    list_invoices,
    record_human_decision,
    save_invoice_record,
)
from src.models import CheckIssue, CheckResult, ExtractedInvoice, InvoiceItem
from src.seed import seed_database


def _make_invoice(inv_no: str, po_no: str, supplier: str, item_name: str, qty: str, price: str) -> ExtractedInvoice:
    item = InvoiceItem(name=item_name, quantity=qty, unit_price=price)
    return ExtractedInvoice(
        supplier=supplier,
        invoice_number=inv_no,
        po_number=po_no,
        items=[item],
        total=item.line_total,
    )


def test_seed_database_is_idempotent(tmp_path) -> None:
    db_path = tmp_path / "test.db"
    assert seed_database(db_path) is True
    assert seed_database(db_path) is False

    pos = get_all_purchase_orders(db_path)
    assert len(pos) == 6
    po = get_purchase_order(db_path, "po-1002")
    assert po is not None
    assert po.supplier == "Northstar Tech Hardware"
    assert po.items[0].unit_price == Decimal("120.00")

    deliveries = get_deliveries_for_po(db_path, "PO-1002")
    assert len(deliveries) == 2
    assert deliveries[0].delivered_qty == Decimal("6")


def test_previously_billed_qty_ignores_rejected_and_self(tmp_path) -> None:
    db_path = tmp_path / "test.db"
    seed_database(db_path)

    ready_result = CheckResult(status="READY", calculated_total=Decimal("480.00"))

    # Earlier approved invoice bills 4 docks.
    save_invoice_record(
        db_path,
        thread_id="t-1",
        filename="inv1.pdf",
        extracted=_make_invoice("INV-1", "PO-1002", "Northstar Tech Hardware", "USB-C Dock", "4", "120.00"),
        check_result=ready_result,
    )
    record_human_decision(db_path, "t-1", "APPROVED")

    # Earlier pending invoice bills 1 dock.
    save_invoice_record(
        db_path,
        thread_id="t-2",
        filename="inv2.pdf",
        extracted=_make_invoice("INV-2", "PO-1002", "Northstar Tech Hardware", "USB-C Dock", "1", "120.00"),
        check_result=ready_result,
    )

    # Rejected invoice billed 3 docks — must NOT count!
    save_invoice_record(
        db_path,
        thread_id="t-3",
        filename="inv3.pdf",
        extracted=_make_invoice("INV-3", "PO-1002", "Northstar Tech Hardware", "USB-C Dock", "3", "120.00"),
        check_result=ready_result,
    )
    record_human_decision(db_path, "t-3", "REJECTED", reason="Billed wrong shipment")

    assert get_previously_billed_qty(db_path, "PO-1002", "usb-c dock") == Decimal("5")
    assert get_previously_billed_qty(db_path, "PO-1002", "USB-C Dock", exclude_thread_id="t-2") == Decimal("4")


def test_duplicate_invoice_number_detection(tmp_path) -> None:
    db_path = tmp_path / "test.db"
    seed_database(db_path)

    save_invoice_record(
        db_path,
        thread_id="t-dup-1",
        filename="dup1.pdf",
        extracted=_make_invoice("INV-900", "PO-1001", "Acme Office Supplies", "A4 Paper Box", "2", "25.00"),
        check_result=CheckResult(status="READY", calculated_total=Decimal("50.00")),
    )
    assert invoice_number_exists(db_path, "inv-900") is True
    assert invoice_number_exists(db_path, "INV-900", exclude_thread_id="t-dup-1") is False
    assert invoice_number_exists(db_path, "INV-999") is False


def test_approve_held_invoice_requires_written_reason(tmp_path) -> None:
    db_path = tmp_path / "test.db"
    seed_database(db_path)

    held = CheckResult(
        status="HELD",
        issues=[CheckIssue(code="price_mismatch", message="Price differs from PO")],
    )
    save_invoice_record(
        db_path,
        thread_id="t-held",
        filename="held.pdf",
        extracted=_make_invoice("INV-H1", "PO-1001", "Acme Office Supplies", "A4 Paper Box", "1", "30.00"),
        check_result=held,
    )

    with pytest.raises(ValueError, match="written reason"):
        record_human_decision(db_path, "t-held", "APPROVED", reason="   ")

    # Still pending after failed attempt.
    assert get_invoice_by_thread(db_path, "t-held")["human_decision"] == "PENDING"

    # Works once a reason is provided, and writes it to the audit log.
    updated = record_human_decision(
        db_path, "t-held", "APPROVED", reason="Manager approved rush price change."
    )
    assert updated["human_decision"] == "APPROVED"
    assert updated["decision_reason"] == "Manager approved rush price change."

    logs = get_audit_logs(db_path, "t-held")
    assert len(logs) == 1
    assert logs[0]["step"] == "human_approved"
    assert "Manager approved rush price change." in logs[0]["message"]


def test_search_dashboard_counts_and_audit_log(tmp_path) -> None:
    db_path = tmp_path / "test.db"
    seed_database(db_path)

    ready = CheckResult(status="READY")
    held = CheckResult(status="HELD", issues=[CheckIssue(code="po_not_found", message="PO missing")])

    save_invoice_record(
        db_path, "t-1", "a.pdf",
        _make_invoice("INV-A", "PO-1001", "Acme Office Supplies", "A4 Paper Box", "1", "25.00"),
        ready,
    )
    save_invoice_record(
        db_path, "t-2", "b.pdf",
        _make_invoice("INV-B", "PO-9999", "Unknown Co", "Widget", "1", "10.00"),
        held,
    )
    save_invoice_record(
        db_path, "t-3", "c.pdf",
        _make_invoice("INV-C", "PO-1001", "Acme Office Supplies", "A4 Paper Box", "1", "25.00"),
        ready,
    )
    record_human_decision(db_path, "t-3", "APPROVED")

    save_invoice_record(
        db_path, "t-4", "d.pdf",
        _make_invoice("INV-D", "PO-1001", "Acme Office Supplies", "A4 Paper Box", "1", "25.00"),
        held,
    )
    record_human_decision(db_path, "t-4", "REJECTED", reason="Duplicate scan")

    add_audit_log(db_path, "t-1", "pdf_extracted", "Read text from a.pdf", invoice_number="INV-A")
    assert len(get_audit_logs(db_path, "t-1")) == 1

    assert len(list_invoices(db_path, search="unknown")) == 1
    assert len(list_invoices(db_path, search="INV-C")) == 1
    assert len(list_invoices(db_path)) == 4

    counts = get_dashboard_counts(db_path)
    assert counts == {
        "total": 4,
        "ready": 1,
        "held": 1,
        "approved": 1,
        "rejected": 1,
    }
