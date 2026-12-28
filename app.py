"""Main entrypoint for the AI Invoice Checker Streamlit app.

Run from the project root:
    streamlit run app.py
"""

from __future__ import annotations

import streamlit as st

from src.config import load_settings
from src.seed import seed_database
from src.ui import inject_custom_css


st.set_page_config(
    page_title="AI Invoice Checker",
    page_icon=":material/receipt_long:",
    layout="wide",
)

# Ensure tables and seed PO/delivery records exist on first run (idempotent).
settings = load_settings()
seed_database(settings.database_path)

inject_custom_css()

# Sidebar navigation across the 4 pages.
dashboard_page = st.Page(
    "views/dashboard.py",
    title="Dashboard",
    icon=":material/dashboard:",
    default=True,
)
check_page = st.Page(
    "views/check_invoice.py",
    title="Check Invoice",
    icon=":material/upload_file:",
)
history_page = st.Page(
    "views/history.py",
    title="History",
    icon=":material/history:",
)
accuracy_page = st.Page(
    "views/accuracy.py",
    title="Accuracy",
    icon=":material/analytics:",
)

nav = st.navigation(
    {
        "Workspace": [dashboard_page, check_page],
        "Records & Quality": [history_page, accuracy_page],
    }
)

with st.sidebar:
    st.markdown("---")
    st.caption("**Model configured**")
    st.code(settings.model_name, language=None)
    if settings.has_api_key:
        st.caption(":green[●] API key loaded from `.env`")
    else:
        st.caption(":orange[●] No API key in `.env` yet")
    st.caption("Switch Light / Dark mode from the app menu (`⋮` → Settings).")

nav.run()
