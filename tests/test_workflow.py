"""Unit tests for the LangGraph workflow, SqliteSaver, and interrupt/resume."""

import pytest

from src.db import get_audit_logs, get_invoice_by_thread
from src.extractor import RawInvoiceItem, RawInvoiceSchema
from src.seed import seed_database
from src.workflow import (
    get_pending_interrupt,
    start_invoice_review,
    submit_human_decision,
)


class FakeStructuredRunnable:
    def __init__(self, response: RawInvoiceSchema) -> None:
        self._response = response

    def invoke(self, _messages):
        return self._response


class FakeChatModel:
    def __init__(self, response: RawInvoiceSchema) -> None:
        self._response = response

    def with_structured_output(self, _schema):
        return FakeStructuredRunnable(self._response)


def _valid_raw() -> RawInvoiceSchema:
    return RawInvoiceSchema(
        supplier="Acme Office Supplies",
        invoice_number="INV-W1",
        po_number="PO-1001",
        items=[RawInvoiceItem(name="A4 Paper Box", quantity="2", unit_price="25.00")],
        total="50.00",
    )


def _held_raw() -> RawInvoiceSchema:
    return RawInvoiceSchema(
        supplier="Acme Office Supplies",
        invoice_number="INV-W2",
        po_number="PO-1001",
        items=[RawInvoiceItem(name="A4 Paper Box", quantity="2", unit_price="30.00")],
        total="60.00",
    )


def test_workflow_never_auto_approves_and_resumes_from_sqlite(tmp_path) -> None:
    db_path = tmp_path / "app.db"
    cp_path = tmp_path / "checkpoints.sqlite"
    seed_database(db_path)

    started = start_invoice_review(
        filename="ready.pdf",
        raw_text="INVOICE INV-W1",
        db_path=db_path,
        checkpoint_db_path=cp_path,
        model=FakeChatModel(_valid_raw()),
    )

    thread_id = started["thread_id"]
    assert started["check_result"].status == "READY"
    assert started["human_decision"] == "PENDING"
    assert started["interrupt_payload"] is not None
    assert started["interrupt_payload"]["check_status"] == "READY"

    # Re-open SQLite in a brand-new call to verify persistence across restarts.
    pending = get_pending_interrupt(thread_id, db_path, cp_path)
    assert pending is not None
    assert pending["thread_id"] == thread_id

    # DB record is still PENDING (never auto-approved).
    saved = get_invoice_by_thread(db_path, thread_id)
    assert saved["human_decision"] == "PENDING"

    # Now human approves it.
    updated = submit_human_decision(
        thread_id=thread_id,
        decision="APPROVED",
        reason="Looks good.",
        db_path=db_path,
        checkpoint_db_path=cp_path,
    )
    assert updated["human_decision"] == "APPROVED"

    # Interrupt should now be cleared.
    assert get_pending_interrupt(thread_id, db_path, cp_path) is None

    # Every workflow step and decision must be logged in order.
    steps = [log["step"] for log in get_audit_logs(db_path, thread_id)]
    assert steps == [
        "pdf_extracted",
        "fields_extracted",
        "rules_checked",
        "waiting_for_human",
        "human_approved",
    ]


def test_approve_held_invoice_requires_reason_and_stays_paused(tmp_path) -> None:
    db_path = tmp_path / "app.db"
    cp_path = tmp_path / "checkpoints.sqlite"
    seed_database(db_path)

    started = start_invoice_review(
        filename="held.pdf",
        raw_text="INVOICE INV-W2",
        db_path=db_path,
        checkpoint_db_path=cp_path,
        model=FakeChatModel(_held_raw()),
    )
    thread_id = started["thread_id"]
    assert started["check_result"].status == "HELD"
    assert started["check_result"].reason_codes == ["price_mismatch"]

    # Attempting to approve without a written reason must fail cleanly...
    with pytest.raises(ValueError, match="written reason"):
        submit_human_decision(thread_id, "APPROVED", "   ", db_path, cp_path)

    # ...and the graph must STILL be paused waiting for a valid decision.
    assert get_pending_interrupt(thread_id, db_path, cp_path) is not None
    assert get_invoice_by_thread(db_path, thread_id)["human_decision"] == "PENDING"

    # Approving WITH a written reason succeeds and saves it to the audit log.
    updated = submit_human_decision(
        thread_id,
        "APPROVED",
        "Director approved revised vendor price.",
        db_path,
        cp_path,
    )
    assert updated["human_decision"] == "APPROVED"
    assert updated["decision_reason"] == "Director approved revised vendor price."

    logs = get_audit_logs(db_path, thread_id)
    assert logs[-1]["step"] == "human_approved"
    assert "Director approved revised vendor price." in logs[-1]["message"]


def test_reject_invoice_records_decision_and_prevents_double_decision(tmp_path) -> None:
    db_path = tmp_path / "app.db"
    cp_path = tmp_path / "checkpoints.sqlite"
    seed_database(db_path)

    started = start_invoice_review(
        filename="reject.pdf",
        raw_text="INVOICE INV-W2",
        db_path=db_path,
        checkpoint_db_path=cp_path,
        model=FakeChatModel(_held_raw()),
    )
    thread_id = started["thread_id"]

    updated = submit_human_decision(
        thread_id, "REJECTED", "Vendor overcharged unit price.", db_path, cp_path
    )
    assert updated["human_decision"] == "REJECTED"
    assert get_pending_interrupt(thread_id, db_path, cp_path) is None

    with pytest.raises(ValueError, match="already decided"):
        submit_human_decision(thread_id, "APPROVED", "Changed mind", db_path, cp_path)
