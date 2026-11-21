"""Transactional edits and event recording shared by all customer adapters."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from .customer_time import business_date, next_customer_timestamp
from .database_values import CUSTOMER_FIELDS, CustomerError


class CustomerConflictError(CustomerError):
    code = "CUSTOMER_CONFLICT"


def check_revision(actual: str, expected: str) -> None:
    if expected and actual != expected:
        raise CustomerConflictError("Customer record changed after the card was loaded. Refresh the card and try again.")


@dataclass(frozen=True, slots=True)
class CustomerEdit:
    customer_id: int
    changes: tuple[tuple[str, str | None], ...]
    expected_updated_at: str = ""


@dataclass(frozen=True, slots=True)
class CustomerEvent:
    customer_id: int
    event_type: str
    content: str
    event_at: str | None = None
    next_follow_up_at: str | None = None
    expected_updated_at: str = ""
    timezone_name: str = "Asia/Shanghai"


def apply_edit(conn: sqlite3.Connection, edit: CustomerEdit) -> sqlite3.Row:
    if any(field not in CUSTOMER_FIELDS for field, _ in edit.changes):
        raise CustomerError("Unsupported customer fields.")
    if any(field == "email" and value and "@" not in value for field, value in edit.changes):
        raise CustomerError("Email address is invalid.")
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT * FROM customers WHERE id=?", (edit.customer_id,)).fetchone()
    if row is None:
        raise CustomerError(f"Customer not found: {edit.customer_id}")
    check_revision(row["updated_at"], edit.expected_updated_at)
    if edit.changes:
        updates = dict(edit.changes)
        updates["updated_at"] = next_customer_timestamp(row["updated_at"])
        try:
            conn.execute(
                "UPDATE customers SET " + ", ".join(f"{field}=?" for field in updates) + " WHERE id=?",
                (*updates.values(), edit.customer_id),
            )
        except sqlite3.IntegrityError as exc:
            raise CustomerError("Customer update conflicts with another record or a database constraint.") from exc
        row = conn.execute("SELECT * FROM customers WHERE id=?", (edit.customer_id,)).fetchone()
    return row


def record_event(conn: sqlite3.Connection, event: CustomerEvent) -> sqlite3.Row:
    conn.execute("BEGIN IMMEDIATE")
    return append_event(conn, event)


def append_event(conn: sqlite3.Connection, event: CustomerEvent) -> sqlite3.Row:
    """Append inside the caller's transaction, including delivery acknowledgements."""
    if not event.event_type.strip() or not event.content.strip():
        raise CustomerError("Event type and content are required.")
    event_date = event.event_at or business_date(datetime.now(timezone.utc), event.timezone_name).isoformat()
    row = conn.execute("SELECT * FROM customers WHERE id=?", (event.customer_id,)).fetchone()
    if row is None:
        raise CustomerError(f"Customer not found: {event.customer_id}")
    check_revision(row["updated_at"], event.expected_updated_at)
    timestamp = next_customer_timestamp(row["updated_at"])
    try:
        conn.execute(
            "INSERT INTO customer_events(customer_id,event_type,content,event_at,created_at) VALUES (?,?,?,?,?)",
            (event.customer_id, event.event_type, event.content, event_date, timestamp),
        )
        conn.execute(
            "UPDATE customers SET updated_at=?,next_follow_up_at=COALESCE(?,next_follow_up_at) WHERE id=?",
            (timestamp, event.next_follow_up_at, event.customer_id),
        )
    except sqlite3.IntegrityError as exc:
        raise CustomerError("The event could not be recorded; customer data was not partially updated.") from exc
    return conn.execute("SELECT * FROM customers WHERE id=?", (event.customer_id,)).fetchone()


def insert_customer(conn: sqlite3.Connection, fields: dict[str, str | None], timestamp: str) -> int:
    """Create a customer inside the caller's transaction using the shared field defaults."""
    values = {field: fields.get(field) for field in CUSTOMER_FIELDS}
    values.update(created_at=timestamp, updated_at=timestamp)
    columns = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    cursor = conn.execute(f"INSERT INTO customers({columns}) VALUES ({placeholders})", tuple(values.values()))
    customer_id = cursor.lastrowid
    if customer_id is None:
        raise CustomerError("Customer insert did not return an identifier.")
    return customer_id
