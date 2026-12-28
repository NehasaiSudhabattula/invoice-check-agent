"""Smoke tests for Streamlit UI helpers and view module syntax."""

from decimal import Decimal
from pathlib import Path
import py_compile

from src.models import CheckResult, LineComparison
from src.ui import (
    build_comparison_dataframe,
    format_money,
    format_qty,
    humanize_reason,
    style_comparison_table,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_ui_formatting_helpers() -> None:
    assert format_money(Decimal("1250.5")) == "$1,250.50"
    assert format_money(None) == "—"
    assert format_qty(Decimal("4.00")) == "4"
    assert format_qty(Decimal("2.50")) == "2.5"
    assert format_qty(None) == "—"
    assert humanize_reason("qty_exceeds_delivered") == "Billed qty exceeds delivered"


def test_comparison_dataframe_and_styler() -> None:
    check = CheckResult(
        status="HELD",
        line_comparisons=[
            LineComparison(
                item_name="A4 Paper Box",
                billed_qty=Decimal("2"),
                delivered_qty=Decimal("20"),
                ordered_qty=Decimal("20"),
                billed_price=Decimal("25.00"),
                po_price=Decimal("25.00"),
                status="ok",
                note="OK",
            ),
            LineComparison(
                item_name="Laser Toner",
                billed_qty=Decimal("1"),
                delivered_qty=Decimal("5"),
                ordered_qty=Decimal("5"),
                billed_price=Decimal("95.00"),
                po_price=Decimal("80.00"),
                status="mismatch",
                note="Price $95.00 vs PO $80.00",
            ),
        ],
    )
    df = build_comparison_dataframe(check)
    assert list(df["Status"]) == ["OK", "MISMATCH"]
    styled = style_comparison_table(df)
    html = styled.to_html()
    assert "rgba(239, 68, 68, 0.16)" in html


def test_all_streamlit_pages_compile_cleanly() -> None:
    files = [
        PROJECT_ROOT / "app.py",
        PROJECT_ROOT / "views" / "dashboard.py",
        PROJECT_ROOT / "views" / "check_invoice.py",
        PROJECT_ROOT / "views" / "history.py",
        PROJECT_ROOT / "views" / "accuracy.py",
    ]
    for path in files:
        assert path.exists(), f"Missing {path}"
        py_compile.compile(str(path), doraise=True)
