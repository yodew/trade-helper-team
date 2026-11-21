"""Data maintenance exercised against real SQLite, WAL, and process locks."""

from __future__ import annotations

import os
import hashlib
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

from trade_helper.database import CustomerDatabase, CustomerError
from trade_helper.maintenance_models import BackupRecord


@pytest.fixture
def customer_db(tmp_path: Path) -> CustomerDatabase:
    db = CustomerDatabase(tmp_path / "客户 数据.sqlite")
    db.upsert({"company": "Original", "email": "old@example.test", "tags": ["历史"]})
    return db


def test_backup_captures_committed_wal_and_preserves_customer_relations(customer_db: CustomerDatabase, tmp_path: Path) -> None:
    from trade_helper.maintenance import create_backup, inspect_backup

    with sqlite3.connect(customer_db.path) as wal:
        wal.execute("PRAGMA journal_mode=WAL")
        wal.execute("PRAGMA wal_autocheckpoint=0")
        wal.execute("UPDATE customers SET notes='来自 WAL' WHERE id=1")
        wal.commit()

        record = create_backup(customer_db.path, tmp_path / "备份")

        backup = CustomerDatabase(record.path)
        assert backup.get(1)["notes"] == "来自 WAL"
        assert backup.get(1)["tags"] == ["历史"]
        assert inspect_backup(record.path) == record
        if os.name != "nt":
            assert record.path.stat().st_mode & 0o077 == 0


def test_restore_requires_current_preview_and_saves_current_state(customer_db: CustomerDatabase, tmp_path: Path) -> None:
    from trade_helper.maintenance import RestoreRequest, create_backup, preview_restore, restore_database

    backup_dir = tmp_path / "backups"
    original = create_backup(customer_db.path, backup_dir)
    customer_db.upsert({"company": "New"})
    preview = preview_restore(customer_db.path, original.path)

    result = restore_database(RestoreRequest(customer_db.path, original.path, preview.confirmation_token, backup_dir))

    assert customer_db.search()["total"] == 1
    assert CustomerDatabase(result.safety_backup.path).search()["total"] == 2
    assert result.restored.sha256 == original.sha256


def test_restore_rejects_stale_preview_after_wal_write(customer_db: CustomerDatabase, tmp_path: Path) -> None:
    from trade_helper.maintenance import RestoreRequest, create_backup, preview_restore, restore_database

    backup = create_backup(customer_db.path, tmp_path / "backups")
    preview = preview_restore(customer_db.path, backup.path)
    with sqlite3.connect(customer_db.path) as wal:
        wal.execute("PRAGMA journal_mode=WAL")
        wal.execute("UPDATE customers SET notes='更新后的业务' WHERE id=1")
        wal.commit()

        with pytest.raises(CustomerError) as error:
            restore_database(RestoreRequest(customer_db.path, backup.path, preview.confirmation_token, tmp_path / "backups"))

    assert error.value.code == "RESTORE_PREVIEW_STALE"
    assert customer_db.get(1)["notes"] == "更新后的业务"


def test_corrupt_backup_never_overwrites_healthy_database(customer_db: CustomerDatabase, tmp_path: Path) -> None:
    from trade_helper.maintenance import RestoreRequest, create_backup, preview_restore, restore_database

    backup = create_backup(customer_db.path, tmp_path / "backups")
    preview = preview_restore(customer_db.path, backup.path)
    backup.path.chmod(0o600)
    backup.path.write_bytes(b"corrupt backup")

    with pytest.raises(CustomerError) as error:
        restore_database(RestoreRequest(customer_db.path, backup.path, preview.confirmation_token, tmp_path / "backups"))

    assert error.value.code == "BACKUP_CHECKSUM_MISMATCH"
    assert customer_db.get(1)["company"] == "Original"


def test_version_zero_migration_preserves_extensions_and_has_idempotent_ledger(customer_db: CustomerDatabase, tmp_path: Path) -> None:
    from trade_helper.maintenance import migrate_database

    with sqlite3.connect(customer_db.path) as conn:
        conn.execute("PRAGMA user_version=0")
        conn.execute("ALTER TABLE customers ADD COLUMN legacy_extra TEXT")
        conn.execute("UPDATE customers SET legacy_extra='保留扩展' WHERE id=1")

    result = migrate_database(customer_db.path, tmp_path / "backups")

    assert result.status == "migrated"
    assert result.backup is not None
    with sqlite3.connect(customer_db.path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
        assert conn.execute("SELECT legacy_extra FROM customers WHERE id=1").fetchone()[0] == "保留扩展"
        assert conn.execute("SELECT source_version,version FROM trade_helper_migrations").fetchall() == [(0, 2)]
    assert migrate_database(customer_db.path, tmp_path / "backups").status == "unchanged"


def test_cross_process_write_lock_times_out_without_changing_data(customer_db: CustomerDatabase) -> None:
    from trade_helper.database_lock import database_lock

    code = """
from pathlib import Path
import sys
from trade_helper.database_lock import database_lock
from trade_helper.database_values import CustomerError
try:
    with database_lock(Path(sys.argv[1]), timeout=0.05):
        print('unexpected lock')
except CustomerError as exc:
    print(exc.code)
"""
    with database_lock(customer_db.path):
        result = subprocess.run([sys.executable, "-c", code, str(customer_db.path)], capture_output=True, text=True, timeout=5, check=False)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "DATABASE_BUSY"
    assert customer_db.get(1)["company"] == "Original"


def test_backup_with_live_wal_is_rejected_even_when_main_file_checksum_matches(customer_db: CustomerDatabase, tmp_path: Path) -> None:
    from trade_helper.maintenance import create_backup, inspect_backup

    backup = create_backup(customer_db.path, tmp_path / "backups")
    with sqlite3.connect(backup.path) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.execute("UPDATE customers SET notes='unhashed WAL data'")
        connection.commit()
        backup.path.with_name(backup.path.name + ".sha256").write_text(hashlib.sha256(backup.path.read_bytes()).hexdigest() + "\n")

        with pytest.raises(CustomerError) as error:
            inspect_backup(backup.path)

    assert error.value.code == "BACKUP_NOT_STANDALONE"


def test_restore_uses_confirmed_snapshot_when_original_backup_changes_during_safety_backup(customer_db: CustomerDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import trade_helper.database_restore as restoration
    from trade_helper.maintenance import RestoreRequest, create_backup, preview_restore, restore_database

    backup_dir = tmp_path / "backups"
    backup = create_backup(customer_db.path, backup_dir)
    customer_db.update_fields(1, {"notes": "current business data"})
    preview = preview_restore(customer_db.path, backup.path)
    real_backup = restoration.create_backup_unlocked

    def rotate_source(database_path: Path, backups_dir: Path) -> BackupRecord:
        safety = real_backup(database_path, backups_dir)
        with sqlite3.connect(backup.path) as connection:
            connection.execute("UPDATE customers SET notes='changed after confirmation'")
        backup.path.with_name(backup.path.name + ".sha256").write_text(hashlib.sha256(backup.path.read_bytes()).hexdigest() + "\n")
        return safety

    monkeypatch.setattr(restoration, "create_backup_unlocked", rotate_source)

    result = restore_database(RestoreRequest(customer_db.path, backup.path, preview.confirmation_token, backup_dir))

    assert customer_db.get(1)["notes"] is None
    assert result.restored.sha256 == backup.sha256
    assert CustomerDatabase(result.safety_backup.path).get(1)["notes"] == "current business data"


def test_restore_checks_backup_write_compatibility_before_overwriting_current_database(customer_db: CustomerDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import trade_helper.database_schema as schema
    from trade_helper.maintenance import RestoreRequest, create_backup, preview_restore, restore_database

    backup = create_backup(customer_db.path, tmp_path / "backups")
    with sqlite3.connect(customer_db.path) as connection:
        connection.execute("PRAGMA user_version=0")
        connection.execute("UPDATE customers SET notes='preserve current version zero'")
    preview = preview_restore(customer_db.path, backup.path)
    before = customer_db.path.read_bytes()
    monkeypatch.setattr(schema, "SUPPORTED_WRITE_VERSIONS", (0,))

    with pytest.raises(CustomerError) as error:
        restore_database(RestoreRequest(customer_db.path, backup.path, preview.confirmation_token, tmp_path / "backups"))

    assert error.value.code == "DATABASE_SCHEMA_UNSUPPORTED"
    assert customer_db.path.read_bytes() == before


@pytest.mark.parametrize("write", [False, True])
@pytest.mark.parametrize("column", ["checksum", "applied_at", "backup_sha256"])
def test_changed_migration_ledger_blocks_normal_database_access(customer_db: CustomerDatabase, write: bool, column: str) -> None:
    from trade_helper.maintenance import migrate_database

    with sqlite3.connect(customer_db.path) as connection:
        connection.execute("PRAGMA user_version=0")
    migrate_database(customer_db.path, customer_db.path.parent / "backups")
    with sqlite3.connect(customer_db.path) as connection:
        connection.execute(f"UPDATE trade_helper_migrations SET {column}=?", ("changed",))
    before = customer_db.path.read_bytes()

    with pytest.raises(CustomerError) as error:
        with customer_db.connect(read_only=not write) as connection:
            connection.execute("SELECT * FROM customers")

    assert error.value.code == "MIGRATION_LEDGER_MISMATCH"
    assert customer_db.path.read_bytes() == before


def test_migration_commit_failure_rolls_back_and_keeps_original_backup(customer_db: CustomerDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import trade_helper.database_migrations as migrations
    from trade_helper.maintenance import inspect_backup, migrate_database

    with sqlite3.connect(customer_db.path) as connection:
        connection.execute("PRAGMA user_version=0")
    before = customer_db.path.read_bytes()
    real_open = migrations.open_database

    def authorize(action: int, first: str | None, second: str | None, database: str | None, trigger: str | None) -> int:
        return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_TRANSACTION and first == "COMMIT" else sqlite3.SQLITE_OK

    @contextmanager
    def deny_commit(path: Path, *, read_only: bool = True) -> Iterator[sqlite3.Connection]:
        with real_open(path, read_only=read_only) as connection:
            if not read_only:
                connection.set_authorizer(authorize)
            yield connection

    monkeypatch.setattr(migrations, "open_database", deny_commit)

    with pytest.raises(CustomerError) as error:
        migrate_database(customer_db.path, tmp_path / "backups")

    assert error.value.code == "MIGRATION_FAILED"
    assert customer_db.path.read_bytes() == before
    backups = list((tmp_path / "backups").glob("*.sqlite"))
    assert len(backups) == 1
    assert inspect_backup(backups[0]).schema_version == 0


@pytest.mark.parametrize("invalid", ["future", "foreign_key"])
def test_invalid_but_checksummed_backups_are_rejected(customer_db: CustomerDatabase, tmp_path: Path, invalid: str) -> None:
    from trade_helper.maintenance import create_backup, inspect_backup

    backup = create_backup(customer_db.path, tmp_path / "backups")
    with sqlite3.connect(backup.path) as connection:
        if invalid == "future":
            connection.execute("PRAGMA user_version=99")
        else:
            connection.execute("INSERT INTO customer_tags(customer_id,tag,created_at) VALUES(999,'orphan','2020-01-01')")
    backup.path.with_name(backup.path.name + ".sha256").write_text(hashlib.sha256(backup.path.read_bytes()).hexdigest() + "\n")

    with pytest.raises(CustomerError) as error:
        inspect_backup(backup.path)

    assert error.value.code == {"future": "DATABASE_FUTURE_SCHEMA", "foreign_key": "DATABASE_RELATIONSHIP_INVALID"}[invalid]
    assert customer_db.get(1)["company"] == "Original"


def test_normal_write_connection_honors_maintenance_lock(customer_db: CustomerDatabase) -> None:
    from trade_helper.database_lock import database_lock

    code = """
from functools import partial
from pathlib import Path
import sys
import trade_helper.database as domain
from trade_helper.database_lock import database_lock
domain.database_lock = partial(database_lock, timeout=0.05)
try:
    with domain.CustomerDatabase(Path(sys.argv[1])).connect() as connection:
        connection.execute("UPDATE customers SET notes='unexpected write'")
        connection.commit()
except domain.CustomerError as error:
    print(error.code)
"""
    with database_lock(customer_db.path):
        result = subprocess.run([sys.executable, "-c", code, str(customer_db.path)], capture_output=True, text=True, timeout=5, check=False)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "DATABASE_BUSY"
    assert customer_db.get(1)["notes"] is None


def test_read_connection_keeps_one_snapshot_across_concurrent_wal_write(customer_db: CustomerDatabase) -> None:
    with sqlite3.connect(customer_db.path) as connection:
        connection.execute("PRAGMA journal_mode=WAL")

    with customer_db.connect(read_only=True) as reader:
        reader.execute("SELECT * FROM customers").fetchall()
        with customer_db.connect() as writer:
            writer.execute("INSERT INTO customer_tags(customer_id,tag,created_at) VALUES(1,'new','2026-11-17')")
            writer.commit()

        tags = [row[0] for row in reader.execute("SELECT tag FROM customer_tags ORDER BY tag")]

    assert tags == ["历史"]
    assert customer_db.get(1)["tags"] == ["new", "历史"]
