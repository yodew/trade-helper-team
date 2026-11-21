"""Store and undo customer imports in the same SQLite transaction as their effects."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ValidationError

from .customer_time import next_customer_timestamp
from .import_batch_models import ImportChange, ImportReceipt
from .import_files import ImportFileError

TABLE: Final = "trade_helper_customer_imports"
SCHEMA: Final = (
    f"CREATE TABLE IF NOT EXISTS {TABLE}("
    "id TEXT PRIMARY KEY, created_at TEXT NOT NULL, undone_at TEXT, "
    "inserted INTEGER NOT NULL, merged INTEGER NOT NULL, skipped INTEGER NOT NULL, "
    "changes_json TEXT NOT NULL)"
)


class JournalChanges(BaseModel, frozen=True, extra="forbid"):
    version: int = 1
    changes: tuple[ImportChange, ...]


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def ensure_journal(conn: sqlite3.Connection) -> None:
    conn.execute(SCHEMA)
    if not has_journal(conn):
        raise ImportFileError("导入记录表不可用。", "IMPORT_JOURNAL_INVALID")


def has_journal(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT type FROM sqlite_master WHERE name=?", (TABLE,)).fetchone()
    if row is None:
        return False
    columns = {item["name"] for item in conn.execute(f"PRAGMA table_info({TABLE})")}
    if row["type"] != "table" or columns != {"id", "created_at", "undone_at", "inserted", "merged", "skipped", "changes_json"}:
        raise ImportFileError("已有导入记录表结构不兼容，已保留原数据。", "IMPORT_JOURNAL_INVALID")
    return True


def load_receipts(conn: sqlite3.Connection) -> tuple[ImportReceipt, ...]:
    if not has_journal(conn):
        return ()
    rows = conn.execute(f"SELECT id,created_at,undone_at,inserted,merged,skipped FROM {TABLE} ORDER BY created_at DESC LIMIT 50")
    return tuple(ImportReceipt.model_validate(dict(row)) for row in rows)


def record_receipt(conn: sqlite3.Connection, receipt: ImportReceipt, changes: tuple[ImportChange, ...]) -> None:
    conn.execute(
        f"INSERT INTO {TABLE}(id,created_at,inserted,merged,skipped,changes_json) VALUES(?,?,?,?,?,?)",
        (str(receipt.id), receipt.created_at, receipt.inserted, receipt.merged, receipt.skipped,
         JournalChanges(changes=changes).model_dump_json()),
    )


def receipt_exists(conn: sqlite3.Connection, identity: UUID) -> bool:
    return conn.execute(f"SELECT 1 FROM {TABLE} WHERE id=?", (str(identity),)).fetchone() is not None


def _row_fingerprint(row: sqlite3.Row) -> str:
    return hashlib.sha256(repr(tuple(zip(row.keys(), row))).encode()).hexdigest()


def customer_fingerprint(customer: sqlite3.Row) -> str:
    return _row_fingerprint(customer)


def related_fingerprints(conn: sqlite3.Connection, table: str, customer_id: int) -> dict[int, str]:
    rows = conn.execute(f"SELECT * FROM {_quote_identifier(table)} WHERE customer_id=? ORDER BY id", (customer_id,))
    return {row["id"]: _row_fingerprint(row) for row in rows}


def _foreign_references(conn: sqlite3.Connection) -> Iterator[tuple[str, str, str, str]]:
    # Historical databases may have additional relationships, including cascading deletes.
    for item in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        table = item["name"]
        for constraint in conn.execute(f"PRAGMA foreign_key_list({_quote_identifier(table)})"):
            yield table, constraint["from"], constraint["table"].casefold(), constraint["to"] or "id"


def _has_later_history(
    conn: sqlite3.Connection, change: ImportChange, references: tuple[tuple[str, str, str, str], ...],
) -> bool:
    owned = {"customer_tags": change.tags, "customer_events": change.events}
    for table in owned:
        if related_fingerprints(conn, table, change.customer_id) != owned[table]:
            return True
    for table, column, parent, target in references:
        if parent == "customers":
            if table in owned and column == "customer_id" and target == "id":
                continue
            parent_ids = (change.customer_id,)
        elif parent in owned:
            parent_ids = tuple(owned[parent])
        else:
            continue
        for identity in parent_ids:
            linked = conn.execute(
                f"SELECT 1 FROM {_quote_identifier(table)} WHERE {_quote_identifier(column)}="
                f"(SELECT {_quote_identifier(target)} FROM {_quote_identifier(parent)} WHERE id=?) LIMIT 1",
                (identity,),
            ).fetchone()
            if linked is not None:
                return True
    return False


def undo_changes(conn: sqlite3.Connection, identity: UUID) -> ImportReceipt:
    if not has_journal(conn):
        raise ImportFileError("找不到此导入批次。", "IMPORT_NOT_FOUND")
    row = conn.execute(f"SELECT * FROM {TABLE} WHERE id=?", (str(identity),)).fetchone()
    if row is None or row["undone_at"] is not None:
        raise ImportFileError("该导入批次不存在或已撤销。", "IMPORT_NOT_FOUND")
    try:
        saved = JournalChanges.model_validate_json(row["changes_json"])
        receipt = ImportReceipt.model_validate({name: row[name] for name in ImportReceipt.model_fields})
    except ValidationError:
        raise ImportFileError("导入历史格式不可用，未更改客户资料。", "IMPORT_JOURNAL_INVALID") from None
    if saved.version != 1:
        raise ImportFileError("导入历史版本不可用，未更改客户资料。", "IMPORT_JOURNAL_INVALID")
    references = tuple(_foreign_references(conn))
    for change in saved.changes:
        customer = conn.execute("SELECT * FROM customers WHERE id=?", (change.customer_id,)).fetchone()
        if customer is None or customer_fingerprint(customer) != change.fingerprint:
            raise ImportFileError(f"客户 {change.customer_id} 已变更，整批保持原样。", "IMPORT_UNDO_CONFLICT")
        if change.action == "new" and _has_later_history(conn, change, references):
            raise ImportFileError(f"客户 {change.customer_id} 有关联记录，整批保持原样。", "IMPORT_UNDO_CONFLICT")

    for change in reversed(saved.changes):
        if change.action == "new":
            conn.execute("DELETE FROM customers WHERE id=?", (change.customer_id,))
        elif change.previous:
            fields = (*change.previous, "updated_at")
            assignment = ", ".join(f"{_quote_identifier(field)}=?" for field in fields)
            conn.execute(
                f"UPDATE customers SET {assignment} WHERE id=?",
                (*change.previous.values(), next_customer_timestamp(change.revision), change.customer_id),
            )
    undone = next_customer_timestamp()
    conn.execute(f"UPDATE {TABLE} SET undone_at=? WHERE id=?", (undone, str(identity)))
    return receipt.model_copy(update={"undone_at": undone})
