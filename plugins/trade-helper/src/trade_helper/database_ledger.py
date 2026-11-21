"""Immutable contract for the explicit, source-derived schema-zero adoption."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timedelta
from typing import Final

from .maintenance_models import MaintenanceError


ADOPTION_VERSION: Final = 2
LEDGER_SQL: Final = """CREATE TABLE trade_helper_migrations(
    version INTEGER PRIMARY KEY, source_version INTEGER NOT NULL,
    checksum TEXT NOT NULL, applied_at TEXT NOT NULL, backup_sha256 TEXT NOT NULL
)"""
MIGRATION_CHECKSUM: Final = hashlib.sha256((LEDGER_SQL + ";adopt-recognized-schema-0-as-2").encode()).hexdigest()


def verify_ledger(conn: sqlite3.Connection) -> None:
    """Recognize existing history without silently replacing unknown records."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='trade_helper_migrations'").fetchone():
        return
    try:
        columns = {str(row[1]): (str(row[2]).upper(), int(row[5])) for row in conn.execute("PRAGMA table_info(trade_helper_migrations)")}
        expected = {"version": ("INTEGER", 1), "source_version": ("INTEGER", 0), "checksum": ("TEXT", 0), "applied_at": ("TEXT", 0), "backup_sha256": ("TEXT", 0)}
        if any(columns.get(name) != shape for name, shape in expected.items()):
            raise MaintenanceError("MIGRATION_LEDGER_MISMATCH", "迁移记录结构无法识别，请保留原文件并检查来源。")
        entries = conn.execute("SELECT source_version,version,checksum,applied_at,backup_sha256 FROM trade_helper_migrations ORDER BY version").fetchall()
    except sqlite3.DatabaseError as exc:
        raise MaintenanceError("MIGRATION_LEDGER_MISMATCH", "迁移记录格式无法识别，请保留数据库和备份并检查来源。") from exc
    if len(entries) != 1 or tuple(entries[0][:3]) != (0, ADOPTION_VERSION, MIGRATION_CHECKSUM):
        raise MaintenanceError("MIGRATION_LEDGER_MISMATCH", "迁移记录与当前程序不匹配，未修改数据库。")
    applied_at, backup_sha256 = entries[0][3], entries[0][4]
    try:
        timestamp = datetime.fromisoformat(applied_at)
    except (TypeError, ValueError) as exc:
        raise MaintenanceError("MIGRATION_LEDGER_MISMATCH", "迁移时间记录无效，未修改数据库。") from exc
    if timestamp.utcoffset() != timedelta(0) or not isinstance(backup_sha256, str) or re.fullmatch("[0-9a-f]{64}", backup_sha256) is None:
        raise MaintenanceError("MIGRATION_LEDGER_MISMATCH", "迁移时间或备份校验记录无效，未修改数据库。")
    if conn.execute("PRAGMA user_version").fetchone()[0] != ADOPTION_VERSION:
        raise MaintenanceError("MIGRATION_LEDGER_MISMATCH", "数据库版本与迁移记录不一致，未修改数据库。")
