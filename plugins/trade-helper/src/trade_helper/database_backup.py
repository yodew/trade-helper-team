"""Private SQLite snapshots with independently checked integrity and checksums."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterator
from uuid import uuid4

from .database_lock import database_lock
from .database_schema import open_database, require_compatible
from .maintenance_models import BackupRecord, MaintenanceError, TableCount
from .sqlite_copy import copy_database


def file_digest(path: Path) -> str:
    """Hash every byte of a selected snapshot file."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def table_counts(conn: sqlite3.Connection) -> tuple[TableCount, ...]:
    """Count business and extension tables without treating names as SQL text."""
    names = [str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*' ORDER BY name")]
    return tuple(TableCount(name, int(conn.execute('SELECT COUNT(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0])) for name in names)


def check_integrity(conn: sqlite3.Connection) -> None:
    """Reject corrupt pages and broken foreign-key relationships."""
    if [str(row[0]) for row in conn.execute("PRAGMA integrity_check")] != ["ok"]:
        raise MaintenanceError("DATABASE_INTEGRITY_FAILED", "数据库完整性校验失败，未执行恢复或迁移。")
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise MaintenanceError("DATABASE_RELATIONSHIP_INVALID", "数据库存在无效关联，未执行恢复或迁移。")


def inspect_backup(backup_path: Path) -> BackupRecord:
    """Verify recorded checksum, schema, pages, and relationships without mutation."""
    path = backup_path.expanduser().resolve()
    checksum_path = path.with_name(path.name + ".sha256")
    try:
        with checksum_path.open("r", encoding="ascii") as stream:
            expected = stream.read(66).strip()
    except (OSError, UnicodeError) as exc:
        raise MaintenanceError("BACKUP_CHECKSUM_MISSING", "备份校验文件缺失或无效，请选择完整的备份文件。") from exc
    if not re.fullmatch("[0-9a-f]{64}", expected):
        raise MaintenanceError("BACKUP_CHECKSUM_INVALID", "备份校验信息无效，请选择完整的备份文件。")
    try:
        with verified_snapshot(path, expected) as conn:
            info = require_compatible(conn, path)
            counts = table_counts(conn)
    except (OSError, sqlite3.DatabaseError) as exc:
        raise MaintenanceError("BACKUP_UNAVAILABLE", "无法读取或验证该备份，请保留原文件并选择其他备份。") from exc
    return BackupRecord(path, expected, info.version, counts)


@contextmanager
def verified_snapshot(path: Path, expected_digest: str) -> Iterator[sqlite3.Connection]:
    """Pin checked bytes privately so source replacement cannot change restoration."""
    with TemporaryDirectory(prefix="trade-helper-verified-backup-") as directory:
        snapshot = Path(directory) / "snapshot.sqlite"
        descriptor = os.open(snapshot, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "wb") as destination, path.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
                destination.write(block)
        if digest.hexdigest() != expected_digest:
            raise MaintenanceError("BACKUP_CHECKSUM_MISMATCH", "备份内容与确认的校验信息不一致，请重新选择并预览。")
        with open_database(snapshot) as conn:
            if str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "delete":
                raise MaintenanceError("BACKUP_NOT_STANDALONE", "请选择完整的独立备份；活动 WAL 数据库不能仅凭主文件校验后恢复。")
            require_compatible(conn, snapshot)
            check_integrity(conn)
            yield conn


def create_backup_unlocked(database_path: Path, backups_dir: Path) -> BackupRecord:
    """Create a snapshot while the caller already owns the common database lock."""
    directory = backups_dir.expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = directory / f"customers-{stamp}-{uuid4().hex}.sqlite"
    checksum_path = path.with_name(path.name + ".sha256")
    completed = False
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(descriptor)
        with open_database(database_path) as source, closing(sqlite3.connect(path)) as destination:
            require_compatible(source, database_path)
            copy_database(source, destination)
            if str(destination.execute("PRAGMA journal_mode=DELETE").fetchone()[0]).lower() != "delete":
                raise MaintenanceError("BACKUP_NOT_STANDALONE", "无法生成完整的独立备份，原客户数据库未被修改。")
        with open_database(path) as conn:
            require_compatible(conn, path)
            check_integrity(conn)
        digest = file_digest(path)
        descriptor = os.open(checksum_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="ascii") as stream:
            stream.write(digest + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        record = inspect_backup(path)
        completed = True
        return record
    except (OSError, sqlite3.DatabaseError) as exc:
        raise MaintenanceError("BACKUP_CREATE_FAILED", "无法创建完整备份，原客户数据库未被修改。") from exc
    finally:
        if not completed:
            for artifact in (path, checksum_path, *(Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))):
                artifact.unlink(missing_ok=True)


def create_backup(database_path: Path, backups_dir: Path) -> BackupRecord:
    """Back up committed SQLite state, including committed WAL pages."""
    path = database_path.expanduser().resolve()
    with database_lock(path):
        return create_backup_unlocked(path, backups_dir)
