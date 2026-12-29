"""Check Invoice page: upload PDF, run LangGraph workflow, compare, and approve/reject."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.config import load_settings, verify_app_password
from src.db import (
    get_deliveries_for_po,
    get_invoice_by_thread,
    get_previously_billed_qty,
    get_purchase_order,
    list_invoices,
)
from src.extractor import ExtractionError
from src.models import CheckResult, ExtractedInvoice
from src.pdf_reader import PDFReadError, extract_text_from_pdf
from src.ui import (
    build_comparison_dataframe,
    format_money,
    format_qty,
    humanize_reason,
    render_empty_state,
    render_page_header,
    render_status_badge,
    style_comparison_table,
)
from src.workflow import (
    get_pending_interrupt,
    start_invoice_review,
    submit_human_decision,
)


settings = load_settings()
render_page_header(
    "Check Invoice",
    "Upload a typed PDF invoice. The LLM extracts fields, Python runs the 3-way match, and you make the final decision.",
)

# Remember the currently selected pending invoice thread and unlock state.
if "active_thread_id" not in st.session_state:
    st.session_state.active_thread_id = None
if "access_unlocked" not in st.session_state:
    st.session_state.access_unlocked = False

# Access password panel: visitors can view everything, but must unlock to check/approve/reject.
with st.container(border=True):
    if not settings.has_app_password:
        st.session_state.access_unlocked = False
        st.warning(
            "Actions are locked because `APP_PASSWORD` is not configured. "
            "Set `APP_PASSWORD` in Streamlit secrets (or `.env`) to enable checking, approving, and rejecting. "
            "You can still view all pages in read-only mode."
        )
    elif st.session_state.access_unlocked:
        lock_l, lock_r = st.columns([4, 1])
        with lock_l:
            st.markdown(":green[●] **Unlocked** — you can check, approve, and reject invoices.")
        with lock_r:
            if st.button("Lock", icon=":material/lock:", width="stretch"):
                st.session_state.access_unlocked = False
                st.rerun()
    else:
        st.markdown("**Read-only mode** — enter the access password to check, approve, or reject invoices.")
        with st.form("unlock_form", clear_on_submit=True):
            pw_col, btn_col = st.columns([4, 1])
            with pw_col:
                entered_pw = st.text_input(
                    "Access password",
                    type="password",
                    label_visibility="collapsed",
                    placeholder="Enter access password",
                )
            with btn_col:
                unlock_submitted = st.form_submit_button("Unlock", type="primary", width="stretch")
            if unlock_submitted:
                if verify_app_password(entered_pw, settings.app_password):
                    st.session_state.access_unlocked = True
                    st.rerun()
                else:
                    st.error("Incorrect access password.")

actions_allowed = settings.has_app_password and bool(st.session_state.access_unlocked)

upload_col, queue_col = st.columns([1.45, 1])

with upload_col:
    with st.container(border=True):
        st.subheader("1. Upload Invoice PDF")
        uploaded_file = st.file_uploader(
            "Choose a typed PDF invoice",
            type=["pdf"],
            help="Scanned image-only PDFs are not supported in this version.",
        )
        run_clicked = st.button(
            "Run Invoice Check",
            type="primary",
            icon=":material/play_arrow:",
            disabled=(uploaded_file is None) or (not actions_allowed),
            width="stretch",
        )

        if run_clicked and uploaded_file is not None:
            if not actions_allowed:
                st.error("Please enter the access password to check an invoice.")
            elif not settings.has_api_key:
                st.error(
                    "No API key is configured. Please copy `.env.example` to `.env`, "
                    "add your `MODEL_NAME` and `API_KEY`, and refresh the page."
                )
            else:
                try:
                    with st.status("Checking invoice...", expanded=True) as status_box:
                        st.write("Step 1/4: Reading text from PDF with `pdfplumber`...")
                        raw_text = extract_text_from_pdf(uploaded_file.getvalue())

                        st.write(f"Step 2/4: Extracting structured fields with `{settings.model_name}`...")
                        st.write("Step 3/4: Running Python 3-way match (`Decimal` math)...")
                        started = start_invoice_review(
                            filename=uploaded_file.name,
                            raw_text=raw_text,
                            db_path=settings.database_path,
                            checkpoint_db_path=settings.checkpoint_db_path,
                            settings=settings,
                        )
                        st.write("Step 4/4: Paused at LangGraph human-review interrupt.")
                        status_box.update(
                            label="Check complete — waiting for your decision",
                            state="complete",
                            expanded=False,
                        )
                    st.session_state.active_thread_id = started["thread_id"]
                    st.rerun()
                except PDFReadError as exc:
                    st.error(f"Could not read PDF: {exc}")
                except ExtractionError as exc:
                    st.error(f"Extraction error: {exc}")
                except Exception as exc:
                    st.error(f"Unexpected error while checking invoice: {exc}")

with queue_col:
    with st.container(border=True):
        st.subheader("Pending Reviews")
        pending_invoices = [
            inv for inv in list_invoices(settings.database_path) if inv["human_decision"] == "PENDING"
        ]
        if not pending_invoices:
            st.caption("No paused invoices right now. Upload a PDF on the left to start.")
        else:
            options = {
                inv["thread_id"]: (
                    f"{inv['invoice_number'] or inv['filename']} — {inv['check_status']} "
                    f"({inv['supplier'] or 'Unknown'})"
                )
                for inv in pending_invoices
            }
            thread_ids = list(options.keys())
            default_idx = (
                thread_ids.index(st.session_state.active_thread_id)
                if st.session_state.active_thread_id in thread_ids
                else 0
            )
            chosen = st.selectbox(
                "Select a paused invoice to review",
                options=thread_ids,
                index=default_idx,
                format_func=lambda tid: options[tid],
            )
            st.session_state.active_thread_id = chosen

st.markdown("")

# Load active invoice review panel
active_tid = st.session_state.active_thread_id
invoice_row = get_invoice_by_thread(settings.database_path, active_tid) if active_tid else None

if invoice_row is None:
    render_empty_state(
        "No invoice selected",
        "Upload a PDF above (you can try files from the `sample_invoices/` folder) to inspect extracted data, mismatches, and approve or reject it.",
    )
    st.stop()

extracted = ExtractedInvoice.model_validate_json(invoice_row["extracted_json"])
check_result = CheckResult.model_validate_json(invoice_row["check_json"])
pending_interrupt = get_pending_interrupt(
    active_tid, settings.database_path, settings.checkpoint_db_path
)

# Header bar with status badge
head_l, head_r = st.columns([3, 1])
with head_l:
    st.subheader(f"Review: {extracted.invoice_number or invoice_row['filename']}")
    st.caption(f"File: `{invoice_row['filename']}` · Checked at: {invoice_row['created_at']}")
with head_r:
    st.markdown("**Check status**")
    render_status_badge(check_result.status)
    if invoice_row["human_decision"] != "PENDING":
        st.markdown("**Final decision**")
        render_status_badge(invoice_row["human_decision"])

# Hold reasons or green ready banner
if check_result.status == "READY":
    st.markdown(
        '<div class="ic-ok-box"><strong>All automated checks passed.</strong> '
        "This invoice is ready for your approval (it is never approved automatically).</div>",
        unsafe_allow_html=True,
    )
else:
    st.markdown("#### Hold Reasons")
    for issue in check_result.issues:
        st.markdown(
            f'<div class="ic-issue-box"><strong>{humanize_reason(issue.code)}:</strong> {issue.message}</div>',
            unsafe_allow_html=True,
        )

# Side-by-side: Extracted Invoice vs PO & Delivery Records
po = get_purchase_order(settings.database_path, extracted.po_number) if extracted.po_number else None
deliveries = get_deliveries_for_po(settings.database_path, po.po_number) if po else []

side_l, side_r = st.columns(2)
with side_l:
    with st.container(border=True):
        st.markdown("#### Extracted Invoice Data")
        st.markdown(f"- **Supplier:** {extracted.supplier or '— *(missing)*'}")
        st.markdown(f"- **Invoice #:** {extracted.invoice_number or '— *(missing)*'}")
        st.markdown(f"- **PO #:** {extracted.po_number or '— *(missing)*'}")
        st.markdown(f"- **Printed Total:** {format_money(extracted.total)}")
        if check_result.calculated_total is not None:
            st.markdown(f"- **Calculated Total (Python):** {format_money(check_result.calculated_total)}")

with side_r:
    with st.container(border=True):
        st.markdown("#### PO & Delivery Records")
        if po is None:
            st.warning(
                "No matching purchase order found in SQLite."
                if extracted.po_number
                else "Cannot look up PO because the PO number is missing."
            )
        else:
            st.markdown(f"- **PO #:** {po.po_number}")
            st.markdown(f"- **PO Supplier:** {po.supplier}")
            delivery_map = {}
            for d in deliveries:
                key = d.item_name.strip().lower()
                delivery_map[key] = delivery_map.get(key, 0) + d.delivered_qty
            po_summary = []
            for item in po.items:
                key = item.item_name.strip().lower()
                prior = get_previously_billed_qty(
                    settings.database_path,
                    po.po_number,
                    item.item_name,
                    exclude_thread_id=active_tid,
                )
                po_summary.append(
                    {
                        "Item": item.item_name,
                        "Ordered": format_qty(item.ordered_qty),
                        "Delivered": format_qty(delivery_map.get(key, 0)),
                        "Prev. Billed": format_qty(prior),
                        "PO Price": format_money(item.unit_price),
                    }
                )
            st.dataframe(pd.DataFrame(po_summary), width="stretch", hide_index=True)

# Highlighted line-item comparison table
st.markdown("#### Line-by-Line Comparison")
comp_df = build_comparison_dataframe(check_result)
if comp_df.empty:
    st.warning("No line items were extracted from this invoice.")
else:
    st.dataframe(style_comparison_table(comp_df), width="stretch", hide_index=True)

# Human approval / rejection panel
st.markdown("")
with st.container(border=True):
    st.subheader("2. Human Decision")
    if invoice_row["human_decision"] != "PENDING" or pending_interrupt is None:
        st.info(
            f"Decision recorded: **{invoice_row['human_decision']}**"
            + (f" — Reason: {invoice_row['decision_reason']}" if invoice_row["decision_reason"] else "")
        )
    else:
        is_held = check_result.status == "HELD"
        if is_held:
            st.caption(
                "This invoice is **HELD**. You may reject it, or override and approve it "
                "only if you provide a **written reason** (saved in the audit log)."
            )
        else:
            st.caption("Review the data above, then click **Approve** or **Reject**. Notes are optional for READY invoices.")

        reason_label = (
            "Written reason (required to approve a HELD invoice)"
            if is_held
            else "Notes / reason (optional)"
        )
        reason_text = st.text_area(
            reason_label,
            placeholder="e.g., Manager approved vendor price update on Nov 25 email...",
            disabled=not actions_allowed,
            key=f"reason_{active_tid}",
        )

        if not actions_allowed:
            st.caption(":material/lock: Enter the access password above to enable **Approve** and **Reject**.")

        btn_approve, btn_reject, _spacer = st.columns([1, 1, 2])
        with btn_approve:
            if st.button(
                "Approve",
                type="primary",
                icon=":material/check_circle:",
                disabled=not actions_allowed,
                width="stretch",
                key=f"approve_{active_tid}",
            ):
                if not actions_allowed:
                    st.error("Please enter the access password to approve an invoice.")
                elif is_held and not reason_text.strip():
                    st.error("Please enter a written reason before approving a HELD invoice.")
                else:
                    try:
                        submit_human_decision(
                            thread_id=active_tid,
                            decision="APPROVED",
                            reason=reason_text,
                            db_path=settings.database_path,
                            checkpoint_db_path=settings.checkpoint_db_path,
                        )
                        st.success("Invoice approved and logged!")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))

        with btn_reject:
            if st.button(
                "Reject",
                icon=":material/cancel:",
                disabled=not actions_allowed,
                width="stretch",
                key=f"reject_{active_tid}",
            ):
                if not actions_allowed:
                    st.error("Please enter the access password to reject an invoice.")
                else:
                    try:
                        submit_human_decision(
                            thread_id=active_tid,
                            decision="REJECTED",
                            reason=reason_text,
                            db_path=settings.database_path,
                            checkpoint_db_path=settings.checkpoint_db_path,
                        )
                        st.warning("Invoice rejected and logged.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
