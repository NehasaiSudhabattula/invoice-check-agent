"""Shared UI styling and formatting helpers for all Streamlit pages.

Colors use Streamlit theme variables or soft translucent RGBA tints so every
component stays legible in both Light and Dark mode.
"""

from __future__ import annotations

from decimal import Decimal
import html
import re
from typing import Optional

import pandas as pd
import streamlit as st

from src.models import CheckResult, quantize_money


REASON_LABELS: dict[str, str] = {
    "missing_field": "Missing or unreadable field",
    "po_not_found": "PO not found",
    "supplier_mismatch": "Supplier mismatch",
    "item_not_on_po": "Item not on PO",
    "price_mismatch": "Price mismatch",
    "qty_exceeds_delivered": "Billed qty exceeds delivered",
    "wrong_total": "Invoice total is wrong",
    "duplicate_invoice": "Duplicate invoice",
}


def inject_custom_css() -> None:
    """Apply light, theme-safe spacing and typography polish."""
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 2rem;
            padding-bottom: 2.5rem;
            max-width: 1200px;
        }
        .ic-subtitle {
            opacity: 0.78;
            font-size: 0.98rem;
            margin-top: -0.55rem;
            margin-bottom: 1.25rem;
        }
        .ic-empty {
            border: 1px dashed rgba(148, 163, 184, 0.55);
            border-radius: 0.75rem;
            padding: 2.2rem 1.5rem;
            text-align: center;
            margin: 1rem 0;
        }
        .ic-empty-title {
            font-size: 1.15rem;
            font-weight: 600;
            margin-bottom: 0.35rem;
        }
        .ic-empty-body {
            opacity: 0.78;
            font-size: 0.95rem;
            max-width: 520px;
            margin: 0 auto;
        }
        .ic-issue-box {
            border-left: 4px solid #DC2626;
            background: rgba(220, 38, 38, 0.09);
            border-radius: 0 0.5rem 0.5rem 0;
            padding: 0.65rem 0.95rem;
            margin-bottom: 0.5rem;
            font-size: 0.93rem;
        }
        .ic-ok-box {
            border-left: 4px solid #16A34A;
            background: rgba(22, 163, 74, 0.09);
            border-radius: 0 0.5rem 0.5rem 0;
            padding: 0.7rem 0.95rem;
            margin-bottom: 0.75rem;
            font-size: 0.93rem;
        }
        .ic-step-row {
            padding: 0.5rem 0.75rem;
            border-left: 3px solid rgba(59, 130, 246, 0.65);
            background: rgba(59, 130, 246, 0.06);
            border-radius: 0 0.45rem 0.45rem 0;
            margin-bottom: 0.45rem;
        }
        div[data-testid="stMetric"] {
            padding: 0.85rem 1rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(title: str, subtitle: str) -> None:
    """Render a consistent page title and muted subtitle."""
    st.title(title)
    st.markdown(f'<p class="ic-subtitle">{subtitle}</p>', unsafe_allow_html=True)


def render_status_badge(status: str) -> None:
    """Render a green/red/orange/blue Streamlit status badge."""
    upper = (status or "").upper()
    if upper in ("READY", "APPROVED"):
        st.badge(upper, icon=":material/check_circle:", color="green")
    elif upper in ("HELD", "REJECTED"):
        st.badge(upper, icon=":material/error:", color="red")
    elif upper == "PENDING":
        st.badge("PENDING REVIEW", icon=":material/schedule:", color="orange")
    else:
        st.badge(upper or "UNKNOWN", color="blue")


def _format_empty_text(text: str) -> str:
    """Safely convert simple **bold**, `code`, and newlines to HTML."""
    escaped = html.escape(text)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"`(.+?)`", r"<code>\1</code>", escaped)
    return escaped.replace("\n", "<br>")


def render_empty_state(title: str, message: str) -> None:
    """Render a friendly, theme-safe empty state card."""
    safe_title = html.escape(title)
    safe_message = _format_empty_text(message)
    st.markdown(
        f"""
        <div class="ic-empty">
            <div class="ic-empty-title">{safe_title}</div>
            <div class="ic-empty-body">{safe_message}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def format_money(value: object) -> str:
    """Format a Decimal or numeric string as currency, or '—' when missing."""
    if value is None or str(value).strip() == "":
        return "—"
    try:
        dec = Decimal(str(value).replace("$", "").replace(",", "").strip())
        return f"${quantize_money(dec):,.2f}"
    except Exception:
        return str(value)


def format_qty(value: object) -> str:
    """Format a quantity without unnecessary trailing zeros, or '—'."""
    if value is None or str(value).strip() == "":
        return "—"
    try:
        dec = Decimal(str(value).strip())
        return format(dec.normalize(), "f")
    except Exception:
        return str(value)


def humanize_reason(code: str) -> str:
    """Convert a reason code like 'qty_exceeds_delivered' into plain English."""
    return REASON_LABELS.get(code, code.replace("_", " ").capitalize())


def build_comparison_dataframe(check_result: CheckResult) -> pd.DataFrame:
    """Build a display DataFrame comparing extracted invoice lines to PO & delivery."""
    rows = []
    for comp in check_result.line_comparisons:
        rows.append(
            {
                "Item": comp.item_name,
                "Billed Qty": format_qty(comp.billed_qty),
                "Delivered Qty": format_qty(comp.delivered_qty),
                "Ordered Qty": format_qty(comp.ordered_qty),
                "Invoice Price": format_money(comp.billed_price),
                "PO Price": format_money(comp.po_price),
                "Status": "OK" if comp.status == "ok" else "MISMATCH",
                "Details": comp.note,
            }
        )
    return pd.DataFrame(rows)


def style_comparison_table(df: pd.DataFrame):
    """Highlight mismatched rows with translucent red and matching rows with soft green.

    Translucent RGBA colors keep text readable in both Light and Dark mode.
    """

    def highlight_row(row: pd.Series) -> list[str]:
        if row.get("Status") == "MISMATCH":
            return ["background-color: rgba(239, 68, 68, 0.16)"] * len(row)
        return ["background-color: rgba(22, 163, 74, 0.08)"] * len(row)

    return df.style.apply(highlight_row, axis=1)
