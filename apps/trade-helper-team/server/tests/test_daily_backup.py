"""Retention and PostgreSQL recovery tests for the daily schedule."""

import hashlib
import os
import shutil
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest
from sqlalchemy import text

from trade_helper_team import backup, daily_backup
from trade_helper_team.database import database


def test_beijing_schedule_boundary() -> None:
    previous = datetime(2026, 12, 31, 18, 59, 59, tzinfo=UTC)
    assert daily_backup.backup_day(previous) == date(2026, 12, 31)
    assert daily_backup.backup_day(previous + timedelta(seconds=1)) == date(2027, 1, 1)


def test_retry_and_catch_up(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = []
    events = []
    waits = []

    def attempt(day: date) -> bool:
        attempts.append(day)
        if len(attempts) == 1:
            raise backup.BackupError("no space")
        return True

    def sleep(seconds: int) -> None:
        waits.append(seconds)
        if len(waits) == 3:
            raise StopIteration

    monkeypatch.setattr(sys, "argv", ["daily_backup", "--watch"])
    monkeypatch.setattr(daily_backup, "run_due", attempt)
    monkeypatch.setattr(daily_backup, "sleep", sleep)
    monkeypatch.setattr(
        daily_backup, "note_backup", lambda _, action: events.append(action)
    )
    previous = os.umask(0o077)
    try:
        with pytest.raises(StopIteration):
            daily_backup.main()
    finally:
        os.umask(previous)
    assert events == ["daily_failed"]
    assert waits == [900, 60, 60]
    assert len(attempts) == 2


@pytest.mark.skipif(
    os.environ.get("TRADE_HELPER_RUN_DATABASE_TESTS") != "1"
    or not shutil.which("initdb")
    or os.geteuid() == 0,
    reason="Requires PostgreSQL tools for a new isolated cluster under a non-root account",
)
def test_daily_snapshot_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Always use a private socket and independent cluster, never a configured application DB.
    cluster = tmp_path / "cluster"
    with TemporaryDirectory(dir="/tmp") as socket:
        subprocess.run(
            [
                "initdb",
                "-D",
                cluster,
                "--no-locale",
                "--encoding=UTF8",
                "--auth-local=peer",
                "--auth-host=scram-sha-256",
            ],
            check=True,
        )
        subprocess.run(
            [
                "pg_ctl",
                "-D",
                cluster,
                "-l",
                tmp_path / "postgres.log",
                "-o",
                f"-k {socket} -p 5432 -c listen_addresses=''",
                "-w",
                "start",
            ],
            check=True,
        )
        try:
            for name in ("source_db", "restore_db"):
                subprocess.run(
                    ["createdb", "-h", socket, "-p", "5432", name], check=True
                )
            url = f"postgresql+psycopg:///source_db?host={socket}&port=5432"
            monkeypatch.setenv("TRADE_HELPER_DATABASE_URL", url)
            database.cache_clear()
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"], check=True
            )
            exercise_snapshots(tmp_path, monkeypatch, url)
        finally:
            database().dispose()
            database.cache_clear()
            subprocess.run(
                ["pg_ctl", "-D", cluster, "-m", "fast", "-w", "stop"], check=True
            )


def exercise_snapshots(root: Path, monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    resources = root / "data/resources"
    daily = root / "backups/daily"
    daily.mkdir(parents=True)
    resources.mkdir(parents=True)
    key = root / "data/mail.key"
    key.write_bytes(b"test-only")
    monkeypatch.setenv("TRADE_HELPER_RESOURCE_DIR", str(resources))
    monkeypatch.setenv("TRADE_HELPER_DAILY_DIR", str(daily))
    monkeypatch.setenv("TRADE_HELPER_MAIL_KEY_FILE", str(key))
    first = date(2026, 11, 1)
    with database().begin() as connection:
        identity = connection.execute(text(backup.DATABASE_IDENTITY)).scalar_one()
    binding = f"{identity} {backup.mail_key_digest()}"
    (root / "data/database-identity").write_text(binding)
    daily_backup.check_configuration()
    assert not daily_backup.run_due(first)  # No administrator yet.
    asset = resources / uuid4().hex
    asset.write_bytes(b"sample")
    attachment = resources / uuid4().hex
    attachment.write_bytes(b"inbox")
    unused = resources / uuid4().hex
    unused.write_bytes(b"uncommitted")
    with database().begin() as connection:
        connection.execute(text("UPDATE admin_setup SET completed=true"))
        connection.execute(
            text("""
            INSERT INTO accounts(id,login_name,display_name,password_hash,role)
            VALUES(gen_random_uuid(),'qa','qa','dummy','admin')
        """)
        )
        connection.execute(
            text("""
            INSERT INTO inbox_messages(id,account_id,mailbox_key,uid_validity,uid,
                sender,sender_name,subject,body,message_id,received_at,attachments)
            SELECT gen_random_uuid(),id,'inbox',1,1,'qa@example.com','qa','test','test',
                'message',now(),jsonb_build_array(jsonb_build_object(
                    'id',CAST(:id AS text),'size_bytes',5))
            FROM accounts
        """),
            {"id": attachment.name},
        )
        connection.execute(
            text("""
            INSERT INTO resources(id, visibility, name, category, media_type, size_bytes, sha256)
            VALUES (:id, 'public', 'sample', '', 'image/png', 6, :digest)
        """),
            {
                "id": asset.name,
                "digest": hashlib.sha256(asset.read_bytes()).hexdigest(),
            },
        )
    with database().begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(54017624)"))
        assert not daily_backup.run_due(first)
    assert daily_backup.run_due(first)
    assert daily_backup.run_due(first)
    (original,) = daily.iterdir()
    assert (original / "resources" / asset.name).read_bytes() == asset.read_bytes()
    assert (original / "resources" / attachment.name).read_bytes() == b"inbox"
    assert not (original / "resources" / unused.name).exists()
    backup.verify_upgrade(original)

    # Unrecorded copies, manual snapshots and directory symlinks are never eligible.
    manual = daily / "manual"
    shutil.copytree(original, manual)
    duplicate = daily / (original.name[:-12] + "a" * 12)
    shutil.copytree(original, duplicate)
    alias = daily / (original.name[:-12] + "b" * 12)
    alias.symlink_to(manual, target_is_directory=True)
    for offset in range(1, 14):
        assert daily_backup.run_due(first + timedelta(days=offset))

    last = first + timedelta(days=50)
    asset.write_bytes(b"broken")
    with pytest.raises(backup.BackupError):
        daily_backup.run_due(last)
    assert original.is_dir()
    assert not list(daily.glob(f"daily-{last}-*"))
    asset.write_bytes(b"sample")
    key.write_bytes(b"wrong-key")
    with pytest.raises(backup.BackupError):
        daily_backup.run_due(last)
    key.write_bytes(b"test-only")
    # Commit a new upload after the export but before pg_dump starts. Neither
    # its database row nor its bytes should be present in this snapshot.
    execute = subprocess.run

    def upload_during_dump(args, **kwargs):
        if args[0] == "pg_dump":
            with database().begin() as other:
                other.execute(
                    text("""
                    INSERT INTO resources(id,visibility,name,category,media_type,size_bytes,sha256)
                    VALUES (:id,'public','later','','image/png',11,:digest)
                """),
                    {
                        "id": unused.name,
                        "digest": hashlib.sha256(unused.read_bytes()).hexdigest(),
                    },
                )
        return execute(args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", upload_during_dump)
        assert daily_backup.run_due(last)
    assert daily_backup.verify_today(last).is_dir()
    with pytest.raises(backup.BackupError):
        daily_backup.verify_today(last + timedelta(days=1))
    assert not original.exists()
    assert manual.is_dir() and duplicate.is_dir() and alias.is_symlink()
    with database().connect() as connection:
        retained = daily_backup.registered_snapshots(connection, daily, binding, last)
        assert len(retained) == 14
        assert not connection.execute(
            text("SELECT delivery_paused FROM operations_control")
        ).scalar_one()
    target = root / "recovery/resources"
    monkeypatch.setenv("TRADE_HELPER_RESOURCE_DIR", str(target))
    monkeypatch.setenv(
        "TRADE_HELPER_DATABASE_URL", url.replace("source_db", "restore_db")
    )
    database().dispose()
    database.cache_clear()
    backup.restore(retained[last][0])
    with database().connect() as connection:
        assert connection.execute(
            text("SELECT delivery_paused FROM operations_control")
        ).scalar_one()
        assert (
            connection.execute(text("SELECT count(*) FROM resources")).scalar_one() == 1
        )
    assert (target / asset.name).read_bytes() == asset.read_bytes()
    assert (target / attachment.name).read_bytes() == b"inbox"
    assert not (target / unused.name).exists()
