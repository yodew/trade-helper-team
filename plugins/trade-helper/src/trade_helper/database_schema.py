"""Recognize compatible storage before allowing any database operation."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Iterator

from .database_values import CUSTOMER_FIELDS, CustomerError
from .database_lock import database_lock
from .database_ledger import verify_ledger
from .maintenance_models import MaintenanceError


SCHEMA_VERSION: Final = 2
SUPPORTED_READ_VERSIONS: Final = (0, 2)
SUPPORTED_WRITE_VERSIONS: Final = (0, 2)
REQUIRED_COLUMNS: Final = {
    "customers": ("id", *CUSTOMER_FIELDS, "created_at", "updated_at"),
    "customer_tags": ("id", "customer_id", "tag", "created_at"),
    "customer_events": ("id", "customer_id", "event_type", "content", "event_at", "created_at"),
    "send_plans": ("id", "plan_hash", "confirmation_hash", "status", "attachment_path", "attachment_sha256", "payload_json", "created_at", "expires_at", "completed_at"),
    "email_deliveries": ("id", "plan_id", "customer_id", "recipient_email", "message_id", "status", "error", "attempted_at", "sent_at"),
}
REQUIRED_FOREIGN_KEYS: Final = {
    "customers": set(),
    "customer_tags": {("customer_id", "customers", "id", "CASCADE")},
    "customer_events": {("customer_id", "customers", "id", "CASCADE")},
    "send_plans": set(),
    "email_deliveries": {("plan_id", "send_plans", "id", "CASCADE"), ("customer_id", "customers", "id", "CASCADE")},
}


class DatabaseCompatibilityError(CustomerError):
    """A database cannot be safely opened by this program."""

    def __init__(self, code: str, path: Path, detail: str) -> None:
        self.code = code
        self.path = path
        super().__init__(detail)


@dataclass(frozen=True, slots=True)
class DatabaseInfo:
    version: int
    fingerprint: str


@contextmanager
def open_database(path: Path, *, read_only: bool = True) -> Iterator[sqlite3.Connection]:
    """Open an existing file using SQLite's no-create modes."""
    if not path.is_file():
        raise DatabaseCompatibilityError("DATABASE_MISSING", path, "客户数据库不存在，请先初始化外贸助手。")
    mode = "ro" if read_only else "rw"
    try:
        connection = sqlite3.connect(path.as_uri() + f"?mode={mode}", uri=True, timeout=10)
    except sqlite3.DatabaseError as exc:
        raise DatabaseCompatibilityError("DATABASE_UNAVAILABLE", path, "无法打开客户数据库，请检查文件权限或从已验证备份恢复。") from exc
    with closing(connection) as conn:
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 10000")
        except sqlite3.DatabaseError as exc:
            raise DatabaseCompatibilityError("DATABASE_INVALID", path, "客户数据库文件损坏或不是 SQLite 数据库，请保留原文件并检查备份。") from exc
        yield conn


def require_compatible(conn: sqlite3.Connection, path: Path, *, read_only: bool = True) -> DatabaseInfo:
    """Recognize version plus table shape on the connection that will be used."""
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION:
            raise DatabaseCompatibilityError("DATABASE_FUTURE_SCHEMA", path, "客户数据库来自较新版本，请升级外贸助手；当前版本不会修改该数据库。")
        supported_versions = SUPPORTED_READ_VERSIONS if read_only else SUPPORTED_WRITE_VERSIONS
        if version not in supported_versions:
            raise DatabaseCompatibilityError("DATABASE_SCHEMA_UNSUPPORTED", path, "无法识别此数据库版本，请保留原文件并使用匹配版本或备份。")
        tables = {str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not REQUIRED_COLUMNS.keys() <= tables:
            raise DatabaseCompatibilityError("DATABASE_STRUCTURE_UNSUPPORTED", path, "客户数据库缺少必需的数据表，请保留原文件并检查备份。")
        shape: list[tuple[str, tuple[tuple[str, str, int], ...]]] = []
        for table, required in REQUIRED_COLUMNS.items():
            columns = tuple((str(row["name"]), str(row["type"]).upper(), int(row["pk"])) for row in conn.execute(f'PRAGMA table_info("{table}")'))
            actual = {name: (kind, key) for name, kind, key in columns}
            for name in required:
                expected_kind = "INTEGER" if name == "customer_id" or (name == "id" and table != "send_plans") else "TEXT"
                if actual.get(name) != (expected_kind, int(name == "id")):
                    raise DatabaseCompatibilityError("DATABASE_STRUCTURE_UNSUPPORTED", path, "客户数据库结构不完整或无法识别；未进行自动修补，请保留原文件并检查备份。")
            foreign_keys = {(str(row["from"]), str(row["table"]), str(row["to"]), str(row["on_delete"])) for row in conn.execute(f'PRAGMA foreign_key_list("{table}")')}
            if not REQUIRED_FOREIGN_KEYS[table] <= foreign_keys:
                raise DatabaseCompatibilityError("DATABASE_STRUCTURE_UNSUPPORTED", path, "客户数据库关联约束不完整，请保留原文件并检查备份。")
            shape.append((table, columns))
        try:
            verify_ledger(conn)
        except MaintenanceError as exc:
            raise DatabaseCompatibilityError(exc.code, path, str(exc)) from exc
    except sqlite3.DatabaseError as exc:
        raise DatabaseCompatibilityError("DATABASE_INVALID", path, "客户数据库文件损坏或不是 SQLite 数据库，请保留原文件并检查备份。") from exc
    fingerprint = hashlib.sha256(json.dumps(shape, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return DatabaseInfo(version=version, fingerprint=fingerprint)


def inspect_database(path: Path) -> DatabaseInfo:
    """Inspect without creating a file, directory, index, or version marker."""
    with open_database(path) as conn:
        return require_compatible(conn, path)


def initialize_database(path: Path) -> None:
    """Create only an absent or explicitly empty database, preserving existing data."""
    with database_lock(path):
        _initialize_database_unlocked(path)


def _initialize_database_unlocked(path: Path) -> None:
    if path.is_file():
        with open_database(path) as conn:
            try:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            except sqlite3.DatabaseError as exc:
                raise DatabaseCompatibilityError("DATABASE_INVALID", path, "客户数据库文件损坏或不是 SQLite 数据库，请保留原文件并检查备份。") from exc
            if version != 0 or tables:
                require_compatible(conn, path, read_only=False)
                return
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as conn:
        conn.row_factory = sqlite3.Row
        # BEGIN IMMEDIATE serializes explicit first-time creation across processes.
        conn.execute("BEGIN IMMEDIATE")
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if tables or version:
            require_compatible(conn, path, read_only=False)
            return
        from .database_ddl import CREATE_SCHEMA

        for statement in CREATE_SCHEMA.split(";"):
            if statement.strip():
                conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
