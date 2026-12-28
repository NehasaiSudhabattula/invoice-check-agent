"""Accuracy page: displays real-model evaluation metrics saved by scripts/run_eval.py."""

from __future__ import annotations

import json

import altair as alt
import pandas as pd
import streamlit as st

from src.config import load_settings
from src.ui import render_empty_state, render_page_header


settings = load_settings()
render_page_header(
    "Evaluation Accuracy",
    "Honest field extraction and rule-decision accuracy measured by running the real LLM on all 20 sample PDFs.",
)

eval_path = settings.eval_results_path
if not eval_path.exists():
    render_empty_state(
        "No evaluation results yet",
        "Results are never invented. Run the evaluation script with your real model to generate "
        "`data/eval_results.json`:\n\n`python scripts/run_eval.py`",
    )
    st.stop()

try:
    data = json.loads(eval_path.read_text(encoding="utf-8"))
except Exception as exc:
    st.error(f"Could not read evaluation results file: {exc}")
    st.stop()

st.caption(
    f"Last run: **{data.get('run_at', 'unknown')}** · "
    f"Model: `{data.get('model_name', 'unknown')}` · "
    f"Invoices evaluated: **{data.get('total_invoices', 0)}**"
)

c1, c2, c3, c4 = st.columns(4)
with c1:
    with st.container(border=True):
        st.metric("Field Accuracy", f"{data.get('field_accuracy_pct', 0):.1f}%")
with c2:
    with st.container(border=True):
        st.metric("Decision Accuracy", f"{data.get('decision_accuracy_pct', 0):.1f}%")
with c3:
    with st.container(border=True):
        st.metric("Status Accuracy", f"{data.get('status_accuracy_pct', 0):.1f}%")
with c4:
    with st.container(border=True):
        st.metric(
            "Exact Reason Match",
            f"{data.get('reasons_exact_count', 0)} / {data.get('total_invoices', 0)}",
        )

st.markdown("")
per_field = data.get("per_field_accuracy", {})
if per_field:
    with st.container(border=True):
        st.subheader("Accuracy by Field")
        field_df = pd.DataFrame(
            [{"Field": k, "Accuracy (%)": v} for k, v in per_field.items()]
        )
        chart = (
            alt.Chart(field_df)
            .mark_bar(cornerRadiusTopLeft=6, cornerRadiusTopRight=6, color="#2563EB")
            .encode(
                x=alt.X("Field:N", axis=alt.Axis(labelAngle=0, title=None)),
                y=alt.Y("Accuracy (%):Q", scale=alt.Scale(domain=[0, 100])),
                tooltip=["Field", "Accuracy (%)"],
            )
            .properties(height=260)
            .configure(background="transparent")
            .configure_view(strokeWidth=0)
        )
        st.altair_chart(chart, width="stretch")

results = data.get("results", [])
if results:
    st.subheader("Per-Invoice Results")
    rows = []
    for item in results:
        rows.append(
            {
                "File": item["filename"],
                "Expected Status": item["expected_status"],
                "Actual Status": item["actual_status"],
                "Expected Reasons": ", ".join(item["expected_reasons"]) or "None",
                "Actual Reasons": ", ".join(item["actual_reasons"]) or "None",
                "Fields Match": f"{item['fields_matched']}/{item['fields_total']}",
                "Decision OK": "Yes" if item["decision_match"] else "No",
                "Error": item.get("error") or "",
            }
        )
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
