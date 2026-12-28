"""Idempotent seed data for Purchase Orders and delivery records.

Running ``seed_database`` multiple times is safe: it only inserts POs when the
``purchase_orders`` table is empty, so existing invoice history is never wiped.
"""

from __future__ import annotations

from pathlib import Path

from src.db import get_connection, init_db


SEED_PURCHASE_ORDERS = [
    {
        "po_number": "PO-1001",
        "supplier": "Acme Office Supplies",
        "items": [
            ("A4 Paper Box", "20", "25.00"),
            ("Laser Toner", "5", "80.00"),
        ],
        "deliveries": [
            ("A4 Paper Box", "20", "2026-11-05"),
            ("Laser Toner", "5", "2026-11-05"),
        ],
    },
    {
        "po_number": "PO-1002",
        "supplier": "Northstar Tech Hardware",
        "items": [
            ("USB-C Dock", "10", "120.00"),
            ("Wireless Mouse", "15", "35.00"),
        ],
        "deliveries": [
            ("USB-C Dock", "6", "2026-11-08"),
            ("Wireless Mouse", "15", "2026-11-08"),
        ],
    },
    {
        "po_number": "PO-1003",
        "supplier": "GreenLeaf Packaging",
        "items": [
            ("Shipping Carton", "50", "3.50"),
            ("Packing Tape Roll", "30", "4.25"),
        ],
        "deliveries": [
            ("Shipping Carton", "50", "2026-11-10"),
            ("Packing Tape Roll", "20", "2026-11-10"),
        ],
    },
    {
        "po_number": "PO-1004",
        "supplier": "Summit Industrial Tools",
        "items": [
            ("Safety Gloves", "40", "12.00"),
            ("LED Work Light", "10", "45.00"),
        ],
        "deliveries": [
            ("Safety Gloves", "40", "2026-11-12"),
            ("LED Work Light", "10", "2026-11-12"),
        ],
    },
    {
        "po_number": "PO-1005",
        "supplier": "BrightDesk Furniture",
        "items": [
            ("Ergonomic Chair", "6", "250.00"),
            ("Monitor Arm", "8", "75.00"),
        ],
        "deliveries": [
            ("Ergonomic Chair", "4", "2026-11-15"),
            ("Monitor Arm", "8", "2026-11-15"),
        ],
    },
    {
        "po_number": "PO-1006",
        "supplier": "Metro Print Services",
        "items": [
            ("Business Cards Pack", "10", "30.00"),
            ("Laminated Poster", "5", "18.00"),
        ],
        "deliveries": [
            ("Business Cards Pack", "10", "2026-11-18"),
            ("Laminated Poster", "5", "2026-11-18"),
        ],
    },
]


def seed_database(db_path: Path) -> bool:
    """Create tables and insert seed POs/deliveries if none exist yet.

    Returns True if seed data was inserted, False if already seeded.
    """
    init_db(db_path)
    with get_connection(db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0]
        if count > 0:
            return False

        for po in SEED_PURCHASE_ORDERS:
            conn.execute(
                "INSERT INTO purchase_orders (po_number, supplier) VALUES (?, ?)",
                (po["po_number"], po["supplier"]),
            )
            for item_name, ordered_qty, unit_price in po["items"]:
                conn.execute(
                    """
                    INSERT INTO po_items (po_number, item_name, ordered_qty, unit_price)
                    VALUES (?, ?, ?, ?)
                    """,
                    (po["po_number"], item_name, ordered_qty, unit_price),
                )
            for item_name, delivered_qty, delivered_date in po["deliveries"]:
                conn.execute(
                    """
                    INSERT INTO deliveries (po_number, item_name, delivered_qty, delivered_date)
                    VALUES (?, ?, ?, ?)
                    """,
                    (po["po_number"], item_name, delivered_qty, delivered_date),
                )
    return True


if __name__ == "__main__":
    from src.config import load_settings

    settings = load_settings()
    inserted = seed_database(settings.database_path)
    if inserted:
        print(f"Seeded POs and deliveries into {settings.database_path}")
    else:
        print(f"Database already seeded at {settings.database_path}")
