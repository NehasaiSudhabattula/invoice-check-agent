"""LangGraph workflow with SQLite checkpointing and mandatory human interrupt.

Flow:
    START -> extract_fields -> check_rules -> save_for_review
          -> human_review (interrupt!) -> record_decision -> END

Key safety guarantees:
- Every invoice pauses at ``human_review`` using ``interrupt()``. It NEVER
  approves automatically.
- Database writes and audit logs happen in ``save_for_review`` (BEFORE the
  interrupt) and ``record_decision`` (AFTER the interrupt), so when LangGraph
  re-runs ``human_review`` on resume, no side effects are duplicated.
- State stores only JSON-safe dicts/strings so ``SqliteSaver`` can persist
  checkpoints cleanly across restarts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional, TypedDict
import uuid

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from src.checker import check_invoice
from src.config import Settings
from src.db import (
    add_audit_log,
    get_invoice_by_thread,
    record_human_decision,
    save_invoice_record,
)
from src.extractor import extract_invoice_fields
from src.models import CheckResult, ExtractedInvoice


class InvoiceState(TypedDict, total=False):
    """JSON-safe state carried through the LangGraph workflow."""

    thread_id: str
    filename: str
    raw_text: str
    extracted: dict[str, Any]
    check_result: dict[str, Any]
    human_decision: str
    decision_reason: str


def build_invoice_graph(
    db_path: Path,
    checkpointer: SqliteSaver,
    model: Optional[Any] = None,
    settings: Optional[Settings] = None,
):
    """Compile the invoice-checking StateGraph with a SQLite checkpointer."""

    def extract_fields_node(state: InvoiceState) -> dict[str, Any]:
        extracted = extract_invoice_fields(
            state["raw_text"],
            model=model,
            settings=settings,
        )
        add_audit_log(
            db_path,
            thread_id=state["thread_id"],
            step="fields_extracted",
            message=f"Extracted fields from {state['filename']} ({len(extracted.items)} line item(s)).",
            invoice_number=extracted.invoice_number,
            details={"supplier": extracted.supplier, "po_number": extracted.po_number},
        )
        return {"extracted": extracted.model_dump(mode="json")}

    def check_rules_node(state: InvoiceState) -> dict[str, Any]:
        extracted = ExtractedInvoice.model_validate(state["extracted"])
        result = check_invoice(
            extracted,
            db_path=db_path,
            exclude_thread_id=state["thread_id"],
        )
        reasons_text = ", ".join(result.reason_codes) if result.reason_codes else "none"
        add_audit_log(
            db_path,
            thread_id=state["thread_id"],
            step="rules_checked",
            message=f"Rule check status: {result.status} (reasons: {reasons_text}).",
            invoice_number=extracted.invoice_number,
            details={"status": result.status, "reason_codes": result.reason_codes},
        )
        return {"check_result": result.model_dump(mode="json")}

    def save_for_review_node(state: InvoiceState) -> dict[str, Any]:
        extracted = ExtractedInvoice.model_validate(state["extracted"])
        result = CheckResult.model_validate(state["check_result"])
        save_invoice_record(
            db_path,
            thread_id=state["thread_id"],
            filename=state["filename"],
            extracted=extracted,
            check_result=result,
        )
        add_audit_log(
            db_path,
            thread_id=state["thread_id"],
            step="waiting_for_human",
            message="Workflow paused for mandatory human approval or rejection.",
            invoice_number=extracted.invoice_number,
            details={"check_status": result.status},
        )
        return {"human_decision": "PENDING", "decision_reason": ""}

    def human_review_node(state: InvoiceState) -> dict[str, Any]:
        result = state["check_result"]
        reason_codes = []
        for issue in result.get("issues", []):
            code = issue.get("code")
            if code and code not in reason_codes:
                reason_codes.append(code)

        # Pause execution and persist state via SqliteSaver until a human responds.
        human_response = interrupt(
            {
                "thread_id": state["thread_id"],
                "filename": state["filename"],
                "check_status": result.get("status", "HELD"),
                "reason_codes": reason_codes,
                "message": "Human review required: approve or reject this invoice.",
            }
        )
        decision = str(human_response.get("decision", "")).strip().upper()
        reason = str(human_response.get("reason", "")).strip()
        return {"human_decision": decision, "decision_reason": reason}

    def record_decision_node(state: InvoiceState) -> dict[str, Any]:
        record_human_decision(
            db_path,
            thread_id=state["thread_id"],
            decision=state["human_decision"],
            reason=state.get("decision_reason", ""),
        )
        return {}

    builder = StateGraph(InvoiceState)
    builder.add_node("extract_fields", extract_fields_node)
    builder.add_node("check_rules", check_rules_node)
    builder.add_node("save_for_review", save_for_review_node)
    builder.add_node("human_review", human_review_node)
    builder.add_node("record_decision", record_decision_node)

    builder.add_edge(START, "extract_fields")
    builder.add_edge("extract_fields", "check_rules")
    builder.add_edge("check_rules", "save_for_review")
    builder.add_edge("save_for_review", "human_review")
    builder.add_edge("human_review", "record_decision")
    builder.add_edge("record_decision", END)

    return builder.compile(checkpointer=checkpointer)


def _ensure_parent_dir(path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _extract_interrupt_payload(state_snapshot: Any) -> Optional[dict[str, Any]]:
    """Return the first active interrupt payload from a LangGraph snapshot."""
    tasks = getattr(state_snapshot, "tasks", ()) or ()
    for task in tasks:
        interrupts = getattr(task, "interrupts", ()) or ()
        if interrupts:
            value = getattr(interrupts[0], "value", None)
            if isinstance(value, dict):
                return value
            return {"value": value}
    return None


def start_invoice_review(
    filename: str,
    raw_text: str,
    db_path: Path,
    checkpoint_db_path: Path,
    thread_id: Optional[str] = None,
    model: Optional[Any] = None,
    settings: Optional[Settings] = None,
) -> dict[str, Any]:
    """Run extraction and rule checking, then pause at the human interrupt."""
    run_thread_id = thread_id or str(uuid.uuid4())
    cp_path = _ensure_parent_dir(checkpoint_db_path)

    add_audit_log(
        db_path,
        thread_id=run_thread_id,
        step="pdf_extracted",
        message=f"Read {len(raw_text)} characters of text from {filename}.",
    )

    config = {"configurable": {"thread_id": run_thread_id}}
    initial_state: InvoiceState = {
        "thread_id": run_thread_id,
        "filename": filename,
        "raw_text": raw_text,
    }

    with SqliteSaver.from_conn_string(str(cp_path)) as checkpointer:
        graph = build_invoice_graph(db_path, checkpointer, model=model, settings=settings)
        graph.invoke(initial_state, config)
        snapshot = graph.get_state(config)
        interrupt_payload = _extract_interrupt_payload(snapshot)
        values = snapshot.values

    return {
        "thread_id": run_thread_id,
        "filename": filename,
        "extracted": ExtractedInvoice.model_validate(values["extracted"]),
        "check_result": CheckResult.model_validate(values["check_result"]),
        "human_decision": "PENDING",
        "interrupt_payload": interrupt_payload,
    }


def get_pending_interrupt(
    thread_id: str,
    db_path: Path,
    checkpoint_db_path: Path,
) -> Optional[dict[str, Any]]:
    """Inspect a saved thread from SQLite and return its pending interrupt, if any."""
    cp_path = _ensure_parent_dir(checkpoint_db_path)
    config = {"configurable": {"thread_id": thread_id}}
    with SqliteSaver.from_conn_string(str(cp_path)) as checkpointer:
        graph = build_invoice_graph(db_path, checkpointer)
        snapshot = graph.get_state(config)
        return _extract_interrupt_payload(snapshot)


def submit_human_decision(
    thread_id: str,
    decision: str,
    reason: str,
    db_path: Path,
    checkpoint_db_path: Path,
) -> dict[str, Any]:
    """Resume a paused LangGraph thread with a human APPROVE or REJECT decision.

    Validates the decision and held-override reason BEFORE resuming so the
    graph stays cleanly paused if the user forgets to enter a reason.
    """
    normalized = decision.strip().upper()
    clean_reason = reason.strip()

    if normalized not in ("APPROVED", "REJECTED"):
        raise ValueError("Decision must be APPROVED or REJECTED.")

    invoice = get_invoice_by_thread(db_path, thread_id)
    if invoice is None:
        raise ValueError(f"No invoice found for thread_id '{thread_id}'.")

    if invoice["human_decision"] != "PENDING":
        raise ValueError(f"Invoice was already decided ({invoice['human_decision']}).")

    if invoice["check_status"] == "HELD" and normalized == "APPROVED" and not clean_reason:
        raise ValueError("A written reason is required to approve a held invoice.")

    cp_path = _ensure_parent_dir(checkpoint_db_path)
    config = {"configurable": {"thread_id": thread_id}}

    with SqliteSaver.from_conn_string(str(cp_path)) as checkpointer:
        graph = build_invoice_graph(db_path, checkpointer)
        graph.invoke(
            Command(resume={"decision": normalized, "reason": clean_reason}),
            config,
        )

    updated = get_invoice_by_thread(db_path, thread_id)
    assert updated is not None
    return updated
