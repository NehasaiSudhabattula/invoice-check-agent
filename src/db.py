"""SQLite database helpers for POs, deliveries, invoices, and audit logs.

All money and quantity values are stored as TEXT in SQLite and converted back
to ``Decimal`` in Python so we never lose precision to floating-point rounding.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from typing import Iterator, Optional

from src.models import (
    CheckResult,
    DeliveryRecord,
    ExtractedInvoice,
    POItem,
    PurchaseOrder,
    to_decimal,
)


def utc_now_iso() -> str:
    """Return the current UTC time as a readable ISO-8601 string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


@contextmanager
def get_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection with foreign keys and dict-like rows."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    """Create all tables if they do not exist yet."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS purchase_orders (
                po_number TEXT PRIMARY KEY,
                supplier  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS po_items (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                po_number   TEXT NOT NULL,
                item_name   TEXT NOT NULL,
                ordered_qty TEXT NOT NULL,
                unit_price  TEXT NOT NULL,
                FOREIGN KEY (po_number) REFERENCES purchase_orders(po_number)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS deliveries (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                po_number      TEXT NOT NULL,
                item_name      TEXT NOT NULL,
                delivered_qty  TEXT NOT NULL,
                delivered_date TEXT NOT NULL,
                FOREIGN KEY (po_number) REFERENCES purchase_orders(po_number)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS invoices (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id       TEXT UNIQUE NOT NULL,
                filename        TEXT NOT NULL,
                supplier        TEXT,
                invoice_number  TEXT,
                po_number       TEXT,
                total           TEXT,
                check_status    TEXT NOT NULL,
                human_decision  TEXT NOT NULL DEFAULT 'PENDING',
                decision_reason TEXT NOT NULL DEFAULT '',
                extracted_json  TEXT NOT NULL,
                check_json      TEXT NOT NULL,
                created_at      TEXT NOT NULL,
                decided_at      TEXT
            );

            CREATE TABLE IF NOT EXISTS invoice_items (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_id INTEGER NOT NULL,
                item_name  TEXT,
                quantity   TEXT,
                unit_price TEXT,
                FOREIGN KEY (invoice_id) REFERENCES invoices(id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id      TEXT NOT NULL,
                invoice_number TEXT,
                step           TEXT NOT NULL,
                message        TEXT NOT NULL,
                details_json   TEXT NOT NULL DEFAULT '{}',
                created_at     TEXT NOT NULL
            );
            """
        )


def get_purchase_order(db_path: Path, po_number: str) -> Optional[PurchaseOrder]:
    """Fetch a single purchase order and its items (case-insensitive)."""
    cleaned = po_number.strip()
    if not cleaned:
        return None
    with get_connection(db_path) as conn:
        po_row = conn.execute(
            "SELECT po_number, supplier FROM purchase_orders WHERE UPPER(TRIM(po_number)) = UPPER(?)",
            (cleaned,),
        ).fetchone()
        if po_row is None:
            return None
        item_rows = conn.execute(
            "SELECT item_name, ordered_qty, unit_price FROM po_items WHERE po_number = ? ORDER BY id",
            (po_row["po_number"],),
        ).fetchall()

    items = [
        POItem(
            item_name=row["item_name"],
            ordered_qty=Decimal(row["ordered_qty"]),
            unit_price=Decimal(row["unit_price"]),
        )
        for row in item_rows
    ]
    return PurchaseOrder(
        po_number=po_row["po_number"],
        supplier=po_row["supplier"],
        items=items,
    )


def get_all_purchase_orders(db_path: Path) -> list[PurchaseOrder]:
    """Return all purchase orders sorted by PO number."""
    with get_connection(db_path) as conn:
        po_rows = conn.execute(
            "SELECT po_number FROM purchase_orders ORDER BY po_number"
        ).fetchall()
    result: list[PurchaseOrder] = []
    for row in po_rows:
        po = get_purchase_order(db_path, row["po_number"])
        if po is not None:
            result.append(po)
    return result


def get_deliveries_for_po(db_path: Path, po_number: str) -> list[DeliveryRecord]:
    """Return all delivery records for a PO (case-insensitive)."""
    cleaned = po_number.strip()
    if not cleaned:
        return []
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT po_number, item_name, delivered_qty, delivered_date
            FROM deliveries
            WHERE UPPER(TRIM(po_number)) = UPPER(?)
            ORDER BY delivered_date, id
            """,
            (cleaned,),
        ).fetchall()
    return [
        DeliveryRecord(
            po_number=row["po_number"],
            item_name=row["item_name"],
            delivered_qty=Decimal(row["delivered_qty"]),
            delivered_date=row["delivered_date"],
        )
        for row in rows
    ]


def get_previously_billed_qty(
    db_path: Path,
    po_number: str,
    item_name: str,
    exclude_thread_id: Optional[str] = None,
) -> Decimal:
    """Sum quantities already billed for a PO item on earlier non-rejected invoices.

    Includes invoices with human_decision in ('PENDING', 'APPROVED') and ignores
    'REJECTED' invoices so rejected bills do not consume delivered quantity.
    """
    cleaned_po = po_number.strip()
    cleaned_item = item_name.strip()
    if not cleaned_po or not cleaned_item:
        return Decimal("0")

    query = """
        SELECT ii.quantity
        FROM invoice_items ii
        JOIN invoices i ON i.id = ii.invoice_id
        WHERE UPPER(TRIM(i.po_number)) = UPPER(?)
          AND LOWER(TRIM(ii.item_name)) = LOWER(?)
          AND i.human_decision != 'REJECTED'
    """
    params: list[object] = [cleaned_po, cleaned_item]
    if exclude_thread_id:
        query += " AND i.thread_id != ?"
        params.append(exclude_thread_id)

    total = Decimal("0")
    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    for row in rows:
        qty = to_decimal(row["quantity"])
        if qty is not None:
            total += qty
    return total


def invoice_number_exists(
    db_path: Path,
    invoice_number: str,
    exclude_thread_id: Optional[str] = None,
) -> bool:
    """Return True if another saved invoice already uses this invoice number."""
    cleaned = invoice_number.strip()
    if not cleaned:
        return False

    query = """
        SELECT 1
        FROM invoices
        WHERE LOWER(TRIM(invoice_number)) = LOWER(?)
    """
    params: list[object] = [cleaned]
    if exclude_thread_id:
        query += " AND thread_id != ?"
        params.append(exclude_thread_id)
    query += " LIMIT 1"

    with get_connection(db_path) as conn:
        row = conn.execute(query, params).fetchone()
    return row is not None


def save_invoice_record(
    db_path: Path,
    thread_id: str,
    filename: str,
    extracted: ExtractedInvoice,
    check_result: CheckResult,
) -> int:
    """Insert or update an invoice record and its line items. Returns invoice id."""
    extracted_json = extracted.model_dump_json()
    check_json = check_result.model_dump_json()
    total_text = str(extracted.total) if extracted.total is not None else None
    now = utc_now_iso()

    with get_connection(db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM invoices WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()

        if existing is None:
            cursor = conn.execute(
                """
                INSERT INTO invoices (
                    thread_id, filename, supplier, invoice_number, po_number,
                    total, check_status, human_decision, decision_reason,
                    extracted_json, check_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', '', ?, ?, ?)
                """,
                (
                    thread_id,
                    filename,
                    extracted.supplier,
                    extracted.invoice_number,
                    extracted.po_number,
                    total_text,
                    check_result.status,
                    extracted_json,
                    check_json,
                    now,
                ),
            )
            invoice_id = int(cursor.lastrowid)
        else:
            invoice_id = int(existing["id"])
            conn.execute(
                """
                UPDATE invoices
                SET filename = ?, supplier = ?, invoice_number = ?, po_number = ?,
                    total = ?, check_status = ?, extracted_json = ?, check_json = ?
                WHERE id = ?
                """,
                (
                    filename,
                    extracted.supplier,
                    extracted.invoice_number,
                    extracted.po_number,
                    total_text,
                    check_result.status,
                    extracted_json,
                    check_json,
                    invoice_id,
                ),
            )
            conn.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))

        for item in extracted.items:
            conn.execute(
                """
                INSERT INTO invoice_items (invoice_id, item_name, quantity, unit_price)
                VALUES (?, ?, ?, ?)
                """,
                (
                    invoice_id,
                    item.name,
                    str(item.quantity) if item.quantity is not None else None,
                    str(item.unit_price) if item.unit_price is not None else None,
                ),
            )

    return invoice_id


def record_human_decision(
    db_path: Path,
    thread_id: str,
    decision: str,
    reason: str = "",
) -> dict:
    """Save a human APPROVE or REJECT decision and write an audit log entry.

    Raises ValueError if:
    - decision is not 'APPROVED' or 'REJECTED'
    - invoice does not exist
    - approving a HELD invoice without a written reason
    """
    normalized = decision.strip().upper()
    if normalized not in ("APPROVED", "REJECTED"):
        raise ValueError(f"Invalid decision '{decision}'. Must be APPROVED or REJECTED.")

    clean_reason = reason.strip()
    now = utc_now_iso()

    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, invoice_number, check_status FROM invoices WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"No invoice found for thread_id '{thread_id}'.")

        if row["check_status"] == "HELD" and normalized == "APPROVED" and not clean_reason:
            raise ValueError("A written reason is required to approve a held invoice.")

        conn.execute(
            """
            UPDATE invoices
            SET human_decision = ?, decision_reason = ?, decided_at = ?
            WHERE thread_id = ?
            """,
            (normalized, clean_reason, now, thread_id),
        )

        step = "human_approved" if normalized == "APPROVED" else "human_rejected"
        if normalized == "APPROVED" and row["check_status"] == "HELD":
            message = f"Human approved HELD invoice (override reason: {clean_reason})"
        elif clean_reason:
            message = f"Human {normalized.lower()} invoice (reason: {clean_reason})"
        else:
            message = f"Human {normalized.lower()} invoice."

        conn.execute(
            """
            INSERT INTO audit_logs (thread_id, invoice_number, step, message, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                thread_id,
                row["invoice_number"],
                step,
                message,
                json.dumps(
                    {
                        "decision": normalized,
                        "check_status": row["check_status"],
                        "reason": clean_reason,
                    }
                ),
                now,
            ),
        )

    invoice = get_invoice_by_thread(db_path, thread_id)
    assert invoice is not None
    return invoice


def add_audit_log(
    db_path: Path,
    thread_id: str,
    step: str,
    message: str,
    invoice_number: Optional[str] = None,
    details: Optional[dict] = None,
) -> None:
    """Append one event to the audit trail."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO audit_logs (thread_id, invoice_number, step, message, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                thread_id,
                invoice_number,
                step,
                message,
                json.dumps(details or {}),
                utc_now_iso(),
            ),
        )


def get_audit_logs(db_path: Path, thread_id: str) -> list[dict]:
    """Return all audit log entries for an invoice in chronological order."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, thread_id, invoice_number, step, message, details_json, created_at
            FROM audit_logs
            WHERE thread_id = ?
            ORDER BY id ASC
            """,
            (thread_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_invoice_by_thread(db_path: Path, thread_id: str) -> Optional[dict]:
    """Return a single invoice row as a dictionary, or None."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM invoices WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
    return dict(row) if row is not None else None


def list_invoices(db_path: Path, search: str = "") -> list[dict]:
    """Return saved invoices newest first, optionally filtered by search text."""
    term = search.strip().lower()
    with get_connection(db_path) as conn:
        if not term:
            rows = conn.execute(
                "SELECT * FROM invoices ORDER BY id DESC"
            ).fetchall()
        else:
            like = f"%{term}%"
            rows = conn.execute(
                """
                SELECT * FROM invoices
                WHERE LOWER(COALESCE(invoice_number, '')) LIKE ?
                   OR LOWER(COALESCE(supplier, '')) LIKE ?
                   OR LOWER(COALESCE(po_number, '')) LIKE ?
                   OR LOWER(filename) LIKE ?
                   OR LOWER(check_status) LIKE ?
                   OR LOWER(human_decision) LIKE ?
                ORDER BY id DESC
                """,
                (like, like, like, like, like, like),
            ).fetchall()
    return [dict(row) for row in rows]


def get_dashboard_counts(db_path: Path) -> dict[str, int]:
    """Return summary counts for dashboard cards and chart."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT check_status, human_decision FROM invoices"
        ).fetchall()

    counts = {
        "total": len(rows),
        "ready": 0,
        "held": 0,
        "approved": 0,
        "rejected": 0,
    }
    for row in rows:
        decision = row["human_decision"]
        if decision == "APPROVED":
            counts["approved"] += 1
        elif decision == "REJECTED":
            counts["rejected"] += 1
        elif row["check_status"] == "READY":
            counts["ready"] += 1
        else:
            counts["held"] += 1
    return counts
