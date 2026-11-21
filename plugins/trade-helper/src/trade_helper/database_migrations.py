"""Explicit version-zero adoption with an atomic, checksummed migration ledger."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .database_backup import check_integrity, create_backup_unlocked
from .database_lock import database_lock, delivery_maintenance_lock
from .database_ledger import ADOPTION_VERSION, LEDGER_SQL, MIGRATION_CHECKSUM
from .database_schema import SCHEMA_VERSION, open_database, require_compatible
from .maintenance_models import MaintenanceError, MigrationResult


def migrate_database(database_path: Path, backups_dir: Path) -> MigrationResult:
    """Explicitly adopt a recognized unversioned database, with backup and ledger."""
    path = database_path.expanduser().resolve()
    with delivery_maintenance_lock(path), database_lock(path):
        with open_database(path) as conn:
            info = require_compatible(conn, path)
            check_integrity(conn)
        if info.version == SCHEMA_VERSION:
            return MigrationResult("unchanged", info.version, SCHEMA_VERSION, None)
        if info.version != 0 or SCHEMA_VERSION != ADOPTION_VERSION:
            raise MaintenanceError("MIGRATION_UNSUPPORTED", "当前程序没有匹配的数据迁移步骤，未修改数据库。")
        backup = create_backup_unlocked(path, backups_dir)
        with open_database(path, read_only=False) as conn:
            require_compatible(conn, path, read_only=False)
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(LEDGER_SQL)
                conn.execute("INSERT INTO trade_helper_migrations VALUES (?,?,?,?,?)", (SCHEMA_VERSION, info.version, MIGRATION_CHECKSUM, datetime.now(timezone.utc).isoformat(), backup.sha256))
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                conn.commit()
            except sqlite3.DatabaseError as exc:
                conn.rollback()
                raise MaintenanceError("MIGRATION_FAILED", "迁移未完成，事务已回滚；已保留迁移前备份。") from exc
    return MigrationResult("migrated", info.version, SCHEMA_VERSION, backup)
