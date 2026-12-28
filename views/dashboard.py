"""Dashboard page: summary cards, status chart, pending queue, and seed POs."""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from src.config import load_settings
from src.db import (
    get_all_purchase_orders,
    get_dashboard_counts,
    get_deliveries_for_po,
    list_invoices,
)
from src.ui import (
    format_money,
    format_qty,
    render_empty_state,
    render_page_header,
    render_status_badge,
)


settings = load_settings()
render_page_header(
    "Dashboard",
    "Overview of invoice checks, items waiting for your decision, and reference purchase orders.",
)

counts = get_dashboard_counts(settings.database_path)

# 5 KPI cards
col1, col2, col3, col4, col5 = st.columns(5)
with col1:
    with st.container(border=True):
        st.metric("Total", counts["total"])
with col2:
    with st.container(border=True):
        st.metric("Ready", counts["ready"])
with col3:
    with st.container(border=True):
        st.metric("Held", counts["held"])
with col4:
    with st.container(border=True):
        st.metric("Approved", counts["approved"])
with col5:
    with st.container(border=True):
        st.metric("Rejected", counts["rejected"])

st.markdown("")

left, right = st.columns([1.2, 1])

with left:
    with st.container(border=True):
        st.subheader("Invoices by Status")
        if counts["total"] == 0:
            render_empty_state(
                "No invoices checked yet",
                "Open **Check Invoice** in the sidebar to upload a PDF invoice and run your first 3-way match.",
            )
        else:
            chart_df = pd.DataFrame(
                [
                    {"Status": "Ready", "Count": counts["ready"]},
                    {"Status": "Held", "Count": counts["held"]},
                    {"Status": "Approved", "Count": counts["approved"]},
                    {"Status": "Rejected", "Count": counts["rejected"]},
                ]
            )
            chart = (
                alt.Chart(chart_df)
                .mark_bar(cornerRadiusTopLeft=6, cornerRadiusTopRight=6)
                .encode(
                    x=alt.X(
                        "Status:N",
                        sort=["Ready", "Held", "Approved", "Rejected"],
                        axis=alt.Axis(labelAngle=0, title=None),
                    ),
                    y=alt.Y("Count:Q", axis=alt.Axis(tickMinStep=1, title="Invoices")),
                    color=alt.Color(
                        "Status:N",
                        scale=alt.Scale(
                            domain=["Ready", "Held", "Approved", "Rejected"],
                            range=["#16A34A", "#DC2626", "#2563EB", "#64748B"],
                        ),
                        legend=None,
                    ),
                    tooltip=["Status", "Count"],
                )
                .properties(height=280)
                .configure(background="transparent")
                .configure_view(strokeWidth=0)
            )
            st.altair_chart(chart, width="stretch")

with right:
    with st.container(border=True):
        st.subheader("Waiting for Review")
        pending = [inv for inv in list_invoices(settings.database_path) if inv["human_decision"] == "PENDING"]
        if not pending:
            render_empty_state(
                "All caught up!",
                "No invoices are currently paused for human review.",
            )
        else:
            for inv in pending[:5]:
                row_l, row_r = st.columns([2.2, 1])
                with row_l:
                    inv_label = inv["invoice_number"] or inv["filename"]
                    st.markdown(f"**{inv_label}** · {inv['supplier'] or 'Unknown supplier'}")
                    st.caption(f"PO: {inv['po_number'] or 'Missing'} · Total: {format_money(inv['total'])}")
                with row_r:
                    render_status_badge(inv["check_status"])
                st.divider()
            if len(pending) > 5:
                st.caption(f"Showing 5 of {len(pending)} pending invoices. View all on **Check Invoice**.")

st.markdown("")
with st.expander("View Reference Purchase Orders & Delivery Records", expanded=False):
    po_rows = []
    for po in get_all_purchase_orders(settings.database_path):
        deliveries = {
            d.item_name.strip().lower(): d.delivered_qty
            for d in get_deliveries_for_po(settings.database_path, po.po_number)
        }
        for item in po.items:
            delivered = deliveries.get(item.item_name.strip().lower(), 0)
            po_rows.append(
                {
                    "PO Number": po.po_number,
                    "Supplier": po.supplier,
                    "Item": item.item_name,
                    "Ordered Qty": format_qty(item.ordered_qty),
                    "Delivered Qty": format_qty(delivered),
                    "PO Unit Price": format_money(item.unit_price),
                }
            )
    st.dataframe(pd.DataFrame(po_rows), width="stretch", hide_index=True)
