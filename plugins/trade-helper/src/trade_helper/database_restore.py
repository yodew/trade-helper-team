"""Preview-bound restoration with a safety snapshot and SQLite atomic copying."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3

from pathlib import Path

from .database_backup import check_integrity, create_backup_unlocked, inspect_backup, table_counts, verified_snapshot
from .database_lock import database_lock, delivery_maintenance_lock
from .database_schema import open_database, require_compatible
from .maintenance_models import MaintenanceError, RestorePreview, RestoreRequest, RestoreResult
from .sqlite_copy import copy_database


def preview_restore_unlocked(database_path: Path, backup_path: Path) -> RestorePreview:
    """Bind a restore proposal to a consistent current snapshot and backup hash."""
    path = database_path.expanduser().resolve()
    backup = inspect_backup(backup_path)
    if path.samefile(backup.path):
        raise MaintenanceError("RESTORE_SOURCE_IS_TARGET", "请选择独立备份文件，不能把当前客户数据库作为恢复来源。")
    with open_database(path) as conn:
        require_compatible(conn, path)
        conn.execute("BEGIN")
        try:
            digest = hashlib.sha256()
            digest.update(str(conn.execute("PRAGMA user_version").fetchone()[0]).encode())
            for statement in conn.iterdump():
                digest.update(statement.encode("utf-8"))
                digest.update(b"\n")
            counts = table_counts(conn)
        finally:
            conn.rollback()
    current_sha256 = digest.hexdigest()
    binding = (str(path), current_sha256, str(backup.path), backup.sha256)
    token = hashlib.sha256(json.dumps(binding, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return RestorePreview(path, backup, current_sha256, counts, token)


def preview_restore(database_path: Path, backup_path: Path) -> RestorePreview:
    """Return impact counts and a confirmation tied to both selected states."""
    path = database_path.expanduser().resolve()
    with database_lock(path):
        return preview_restore_unlocked(path, backup_path)


def restore_database(request: RestoreRequest) -> RestoreResult:
    """Restore only an unchanged preview, keeping current business state as backup."""
    path = request.database_path.expanduser().resolve()
    with delivery_maintenance_lock(path), database_lock(path):
        preview = preview_restore_unlocked(path, request.backup_path)
        if not secrets.compare_digest(request.confirmation_token, preview.confirmation_token):
            raise MaintenanceError("RESTORE_PREVIEW_STALE", "数据库或备份已变化，或确认信息无效；请重新预览后明确确认。")
        try:
            with verified_snapshot(preview.backup.path, preview.backup.sha256) as source, open_database(path, read_only=False) as destination:
                require_compatible(source, preview.backup.path, read_only=False)
                require_compatible(destination, path, read_only=False)
                safety_backup = create_backup_unlocked(path, request.backups_dir)
                copy_database(source, destination)
                require_compatible(destination, path, read_only=False)
                check_integrity(destination)
        except sqlite3.DatabaseError as exc:
            raise MaintenanceError("RESTORE_FAILED", "恢复未完成；已保留恢复前备份，请检查数据库状态后重试。") from exc
    return RestoreResult(preview.backup, safety_backup)
