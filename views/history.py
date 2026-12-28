"""History page: searchable table of checked invoices and full audit trails."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.config import load_settings
from src.db import get_audit_logs, list_invoices
from src.models import CheckResult
from src.ui import (
    format_money,
    humanize_reason,
    render_empty_state,
    render_page_header,
    render_status_badge,
)


settings = load_settings()
render_page_header(
    "History & Audit Trail",
    "Search past invoices and inspect every automated step and human decision.",
)

search = st.text_input(
    "Search invoices",
    placeholder="Search by invoice #, supplier, PO #, filename, READY, HELD, APPROVED, or REJECTED...",
)

invoices = list_invoices(settings.database_path, search=search)

if not invoices:
    if search.strip():
        render_empty_state(
            "No matching invoices",
            f"Nothing matched `{search.strip()}`. Try a different search term or clear the search box.",
        )
    else:
        render_empty_state(
            "No invoice history yet",
            "Once you upload and check an invoice on **Check Invoice**, it will appear here with its complete audit log.",
        )
    st.stop()

table_rows = []
for inv in invoices:
    check_result = CheckResult.model_validate_json(inv["check_json"])
    reasons = ", ".join(humanize_reason(code) for code in check_result.reason_codes) or "None"
    table_rows.append(
        {
            "Invoice #": inv["invoice_number"] or "—",
            "Supplier": inv["supplier"] or "—",
            "PO #": inv["po_number"] or "—",
            "Total": format_money(inv["total"]),
            "Check Status": inv["check_status"],
            "Decision": inv["human_decision"],
            "Reasons": reasons,
            "Checked At": inv["created_at"],
        }
    )

st.dataframe(pd.DataFrame(table_rows), width="stretch", hide_index=True)

st.markdown("---")
st.subheader("Audit Trail Details")

options = {
    inv["thread_id"]: (
        f"{inv['invoice_number'] or inv['filename']} · {inv['supplier'] or 'Unknown'} "
        f"({inv['check_status']} / {inv['human_decision']})"
    )
    for inv in invoices
}
selected_tid = st.selectbox(
    "Select an invoice to view its step-by-step audit trail",
    options=list(options.keys()),
    format_func=lambda tid: options[tid],
)

selected_inv = next(inv for inv in invoices if inv["thread_id"] == selected_tid)
meta_l, meta_r = st.columns([2, 1])
with meta_l:
    st.markdown(f"**File:** `{selected_inv['filename']}` · **Thread ID:** `{selected_tid}`")
    if selected_inv["decision_reason"]:
        st.markdown(f"**Decision reason:** {selected_inv['decision_reason']}")
with meta_r:
    badge_l, badge_r = st.columns(2)
    with badge_l:
        render_status_badge(selected_inv["check_status"])
    with badge_r:
        render_status_badge(selected_inv["human_decision"])

logs = get_audit_logs(settings.database_path, selected_tid)
if not logs:
    st.caption("No audit log entries recorded for this invoice.")
else:
    for entry in logs:
        st.markdown(
            f'<div class="ic-step-row">'
            f'<strong>{entry["step"]}</strong> '
            f'<span style="opacity:0.7; font-size:0.85rem;">({entry["created_at"]})</span>'
            f'<br>{entry["message"]}'
            f"</div>",
            unsafe_allow_html=True,
        )
