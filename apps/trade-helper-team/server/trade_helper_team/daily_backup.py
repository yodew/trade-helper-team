"""Online daily snapshots for the installed team service."""

import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from time import sleep
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from .backup import (
    BACKUP_LOCK,
    DATABASE_IDENTITY,
    DUMP,
    FILES,
    MANIFEST,
    BackupError,
    Manifest,
    mail_key_digest,
    note_backup,
    snapshot_path,
    sync_path,
    verify,
    write_snapshot,
)
from .database import database
from .operations import schema_ready

BEIJING = timezone(timedelta(hours=8))
KEEP_DAYS = 14
RETRY_SECONDS = 15 * 60
ERRORS = (
    BackupError,
    OSError,
    SQLAlchemyError,
    subprocess.CalledProcessError,
    ValueError,
)
logger = logging.getLogger(__name__)


def backup_day(now: datetime) -> date:
    """A backup day runs from 03:00 Beijing time to the next 03:00."""
    return (now.astimezone(BEIJING) - timedelta(hours=3)).date()


def check_binding(connection: Connection, resources: Path) -> str:
    """Match the installer's database and mail key before writing or expiring anything."""
    identity = connection.execute(text(DATABASE_IDENTITY)).scalar_one()
    binding = f"{identity} {mail_key_digest()}"
    file = resources.parent / "database-identity"
    if file.is_symlink() or file.read_text(encoding="ascii").strip() != binding:
        raise BackupError("Database or mail key differs from installation")
    return binding


def directories() -> tuple[Path, Path]:
    resources = Path(os.environ["TRADE_HELPER_RESOURCE_DIR"])
    root = Path(os.environ["TRADE_HELPER_DAILY_DIR"])
    if (
        not root.is_absolute()
        or root.is_symlink()
        or not root.is_dir()
        or resources.is_symlink()
        or not resources.is_dir()
        or not os.access(root, os.W_OK | os.X_OK)
    ):
        raise BackupError("Missing or unsafe daily backup or resource directory")
    return resources, root


def check_configuration() -> None:
    """Fail installation on missing tools or a misbound database, even before setup."""
    resources, root = directories()
    snapshot_path(root / uuid4().hex, resources)
    if not all(shutil.which(tool) for tool in ("pg_dump", "pg_restore")):
        raise BackupError("PostgreSQL backup tools unavailable")
    with database().connect() as connection:
        check_binding(connection, resources)


def registered_snapshots(
    connection: Connection,
    root: Path,
    binding: str,
    today: date,
) -> dict[date, list[Path]]:
    """Only the current deployment's recorded daily jobs own retention candidates."""
    tag = hashlib.sha256(binding.encode()).hexdigest()[:16]
    pattern = re.compile(rf"daily-(\d{{4}}-\d{{2}}-\d{{2}})-{tag}-[a-f0-9]{{12}}")
    recorded = set(
        connection.execute(
            text("SELECT snapshot FROM backup_events WHERE action='daily'")
        ).scalars()
    )
    snapshots: dict[date, list[Path]] = {}
    for path in root.iterdir():
        match = pattern.fullmatch(path.name)
        if (
            not match
            or path.name not in recorded
            or path.is_symlink()
            or not path.is_dir()
        ):
            continue
        day = date.fromisoformat(match[1])
        if day <= today:
            snapshots.setdefault(day, []).append(path)
    return snapshots


def checked_manifest(path: Path, binding: str) -> Manifest:
    manifest = verify(path)
    if (
        manifest.version != 2
        or f"{manifest.database_identity} {manifest.key_sha256}" != binding
    ):
        raise BackupError("Unrecognized daily snapshot")
    return manifest


def verified_copy(paths: list[Path], binding: str) -> Path | None:
    for path in paths:
        try:
            checked_manifest(path, binding)
        except ERRORS:
            logger.warning("Earlier daily snapshot failed validation, preserving it")
            continue
        return path
    return None


def verify_today(day: date) -> Path:
    """Read-only delivery check. Never trigger a job to mask a stopped scheduler."""
    resources, root = directories()
    with database().connect() as connection:
        binding = check_binding(connection, resources)
        snapshots = registered_snapshots(connection, root, binding, day)
    path = verified_copy(snapshots.get(day, []), binding)
    if path is None:
        raise BackupError("No verified automatic backup for the current period")
    return path


def expire(snapshots: dict[date, list[Path]], binding: str) -> None:
    """Retain 14 successful days. Never recursively delete a backup directory."""
    for day in sorted(snapshots, reverse=True)[KEEP_DAYS:]:
        for path in snapshots[day]:
            manifest = checked_manifest(path, binding)
            files = path / FILES
            expected = {
                path / item.path for item in manifest.entries if item.path != DUMP
            }
            if (
                files.is_symlink()
                or set(files.iterdir()) != expected
                or set(path.iterdir()) != {files, path / DUMP, path / MANIFEST}
            ):
                raise BackupError("Unexpected content in expired snapshot")
            for item in expected:
                item.unlink()
            files.rmdir()
            (path / DUMP).unlink()
            (path / MANIFEST).unlink()
            path.rmdir()
            sync_path(path.parent)


def run_due(day: date) -> bool:
    """Return false when setup or another backup is still in progress."""
    resources, root = directories()
    with database().begin() as lock:
        if not lock.execute(
            text("SELECT pg_try_advisory_xact_lock(:lock)"), {"lock": BACKUP_LOCK}
        ).scalar_one():
            return False
        if (
            not schema_ready(lock)
            or not lock.execute(
                text("SELECT completed FROM admin_setup WHERE id=1")
            ).scalar_one()
        ):
            return False
        binding = check_binding(lock, resources)
        tag = hashlib.sha256(binding.encode()).hexdigest()[:16]
        name = f"daily-{day.isoformat()}-{tag}-{uuid4().hex[:12]}"
        target = snapshot_path(root / name, resources)
        snapshots = registered_snapshots(lock, root, binding, day)
        if verified_copy(snapshots.get(day, []), binding):
            return True
        with database().begin() as connection:
            connection.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            )
            write_snapshot(target, resources, connection, online=True)
        if check_binding(lock, resources) != binding:
            raise BackupError("Deployment changed during backup")
        # The writer verifies every byte before publishing. Commit the success
        # event separately before retiring any older files.
        note_backup(target, "daily")
        logger.info("Verified daily snapshot %s", target.name)
        snapshots.setdefault(day, []).append(target)
        try:
            expire(snapshots, binding)
        except ERRORS as error:
            logger.error(
                "Retention stopped (%s), inspect old snapshots", type(error).__name__
            )
            note_backup(target, "cleanup_failed")
        return True


def main() -> int:
    """Run once for delivery checks or watch for missed and upcoming backups."""
    if sys.argv[1:] not in (["--once"], ["--watch"], ["--verify"]):
        sys.stderr.write(
            "Usage: python -m trade_helper_team.daily_backup --once | --watch | --verify\n"
        )
        return 2
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    if sys.argv[1] == "--verify":
        try:
            print(verify_today(backup_day(datetime.now(BEIJING))))
        except ERRORS as error:
            logger.error("Daily backup not verified (%s)", type(error).__name__)
            return 1
        return 0
    os.umask(0o077)
    done = None
    while True:
        day = backup_day(datetime.now(BEIJING))
        delay = 60
        if day != done:
            try:
                if run_due(day):
                    done = day
            except ERRORS as error:
                delay = RETRY_SECONDS
                reason = (
                    str(error)
                    if isinstance(error, BackupError)
                    else type(error).__name__
                )
                logger.error("Daily backup failed (%s)", reason)
                try:
                    note_backup(Path(f"daily-{day}"), "daily_failed")
                except SQLAlchemyError:
                    logger.error("Could not record daily backup failure")
        if sys.argv[1] == "--once":
            return 0 if done == day else 1
        sleep(delay)


if __name__ == "__main__":
    raise SystemExit(main())
