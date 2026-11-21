"""Commit previewed import decisions and record a transactional undo receipt."""

from __future__ import annotations

import sqlite3
from uuid import UUID

from .customer_operations import insert_customer
from .customer_time import next_customer_timestamp
from .database_schema import DatabaseCompatibilityError
from .import_batch_models import ImportChange, ImportReceipt, ImportSubmission
from .import_archive import CustomerArchive
from .import_files import ImportFileError
from .import_journal import (
    customer_fingerprint, ensure_journal, load_receipts, receipt_exists, record_receipt,
    related_fingerprints, undo_changes,
)
from .import_preview import ImportPreviews, customer_identities, customer_index, project_rows


def commit_import(previews: ImportPreviews, identity: UUID, request: ImportSubmission) -> ImportReceipt:
    if request.confirmed is not True:
        raise ImportFileError("请先确认批次导入。")
    decisions = {item.number: item for item in request.decisions}
    if len(decisions) != len(request.decisions):
        raise ImportFileError("每行只能提交一种处理方式。")
    selected = {number for number, item in decisions.items() if item.action != "skip"}
    if not selected:
        raise ImportFileError("请选择至少一行新增或合并。")
    sheet = previews.load(identity)
    archives = {row.number: row.history for row in sheet.rows if row.history is not None}
    db = previews.database
    db.initialize()
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        ensure_journal(conn)
        if receipt_exists(conn, identity):
            raise ImportFileError("此批次已经提交。", "IMPORT_ALREADY_COMMITTED")
        rows, total = project_rows(sheet, request, customer_index(conn), selected)
        if len(rows) != len(selected):
            raise ImportFileError("选择的行不在预览中。")
        changes: list[ImportChange] = []
        targets: set[int] = set()
        new_keys: set[tuple[str, str]] = set()
        for row in rows:
            decision = decisions[row.number]
            if row.revision != decision.revision:
                raise ImportFileError(f"第 {row.number} 行的资料或重复匹配已变化，请重新预览。", "IMPORT_STALE")
            if row.errors:
                raise ImportFileError(f"第 {row.number} 行无法导入，请修正文件或跳过。")
            try:
                if decision.action == "new":
                    keys = set(customer_identities(row.values))
                    if new_keys.intersection(keys):
                        raise ImportFileError(f"第 {row.number} 行与本批其他新增行重复，请只选择一行。")
                    new_keys.update(keys)
                    revision = next_customer_timestamp()
                    customer_id = insert_customer(conn, dict(row.values), revision)
                    archive = archives.get(row.number)
                    if archive is not None:
                        _restore_history(conn, customer_id, archive)
                    record = conn.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone()
                    changes.append(ImportChange(
                        number=row.number, customer_id=customer_id, action="new", revision=record["updated_at"],
                        previous={}, fingerprint=customer_fingerprint(record),
                        tags=related_fingerprints(conn, "customer_tags", customer_id) if archive and archive.tags else {},
                        events=related_fingerprints(conn, "customer_events", customer_id) if archive and archive.events else {},
                    ))
                elif decision.action == "merge":
                    if row.archived_tags or row.archived_events:
                        raise ImportFileError(f"第 {row.number} 行包含历史资料，请选择新增或跳过。")
                    target = next((item for item in row.duplicates if item.customer_id == decision.target_id), None)
                    if target is None or target.customer_id in targets:
                        raise ImportFileError(f"第 {row.number} 行需要选择独立的重复客户作为合并目标。")
                    targets.add(target.customer_id)
                    record = conn.execute("SELECT * FROM customers WHERE id=?", (target.customer_id,)).fetchone()
                    fields = {field: value for field, value in row.values.items() if not (record[field] or "").strip()}
                    revision = record["updated_at"]
                    if fields:
                        revision = next_customer_timestamp(revision)
                        assignment = ", ".join(f"{field}=?" for field in fields)
                        conn.execute(f"UPDATE customers SET {assignment},updated_at=? WHERE id=?", (*fields.values(), revision, target.customer_id))
                    updated = conn.execute("SELECT * FROM customers WHERE id=?", (target.customer_id,)).fetchone()
                    changes.append(ImportChange(
                        number=row.number, customer_id=target.customer_id, action="merge", revision=revision,
                        previous={field: record[field] for field in fields},
                        fingerprint=customer_fingerprint(updated),
                    ))
            except sqlite3.IntegrityError:
                raise ImportFileError(f"第 {row.number} 行触发客户库唯一性或字段约束，整批未写入。", "IMPORT_CONSTRAINT") from None
        receipt = ImportReceipt(
            id=identity, created_at=next_customer_timestamp(), inserted=sum(change.action == "new" for change in changes),
            merged=sum(change.action == "merge" for change in changes), skipped=total - len(changes),
        )
        try:
            record_receipt(conn, receipt, tuple(changes))
        except sqlite3.IntegrityError:
            raise ImportFileError("此批次已经提交或记录无效，整批未写入。", "IMPORT_ALREADY_COMMITTED") from None
        conn.commit()
        return receipt


def _restore_history(conn: sqlite3.Connection, customer_id: int, archive: CustomerArchive) -> None:
    conn.execute("UPDATE customers SET created_at=?,updated_at=? WHERE id=?", (
        archive.created_at, archive.updated_at, customer_id,
    ))
    conn.executemany(
        "INSERT INTO customer_tags(customer_id,tag,created_at) VALUES(?,?,?)",
        ((customer_id, tag.tag, tag.created_at) for tag in archive.tags),
    )
    conn.executemany(
        "INSERT INTO customer_events(customer_id,event_type,content,event_at,created_at) VALUES(?,?,?,?,?)",
        ((customer_id, event.event_type, event.content, event.event_at, event.created_at) for event in archive.events),
    )


def import_history(previews: ImportPreviews) -> tuple[ImportReceipt, ...]:
    try:
        with previews.database.connect(read_only=True) as conn:
            return load_receipts(conn)
    except DatabaseCompatibilityError as exc:
        if exc.code != "DATABASE_MISSING":
            raise
        return ()


def undo_import(previews: ImportPreviews, identity: UUID) -> ImportReceipt:
    with previews.database.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        result = undo_changes(conn, identity)
        conn.commit()
        return result
