"""Shared snapshot writer, offline maintenance and guarded restore."""

import hashlib
import os
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.engine import Connection, make_url

from .database import database

MANIFEST: Final = "manifest.json"
DUMP: Final = "database.dump"
FILES: Final = "resources"
BACKUP_LOCK: Final = 54017624
DATABASE_IDENTITY: Final = """
    SELECT system_identifier::text || ':' || oid::text
    FROM pg_control_system(), pg_database WHERE datname=current_database()
"""
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class BackupError(Exception):
    """Backup or restore precondition failed."""


class Entry(BaseModel):
    """One backup file and its integrity metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: Annotated[
        str, StringConstraints(pattern=r"^(database\.dump|resources/[0-9a-f]{32})$")
    ]
    sha256: Sha256
    size_bytes: Annotated[int, Field(ge=0)]


class Manifest(BaseModel):
    """Versioned snapshot inventory."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: Annotated[int, Field(ge=1, le=2)] = 1
    entries: tuple[Entry, ...]
    database_identity: (
        Annotated[str, StringConstraints(pattern=r"^[0-9]+:[0-9]+$")] | None
    ) = None
    key_sha256: Sha256 | None = None


def db_environment() -> dict[str, str]:
    """Pass connection details to libpq without exposing passwords in arguments."""
    url = make_url(os.environ["TRADE_HELPER_DATABASE_URL"])
    fs = {"PATH": os.environ.get("PATH", os.defpath)}
    values = {
        "PGDATABASE": url.database,
        "PGUSER": url.username,
        "PGPASSWORD": url.password,
        "PGHOST": url.host or url.normalized_query.get("host", (None,))[0],
        "PGPORT": str(url.port)
        if url.port
        else url.normalized_query.get("port", (None,))[0],
        "PGSSLMODE": url.normalized_query.get("sslmode", (None,))[0],
    }
    return fs | {name: value for name, value in values.items() if value is not None}


def digest_file(path: Path) -> tuple[str, int]:
    """Hash a regular file without following symlinks."""
    if path.is_symlink() or not path.is_file() or path.parent.is_symlink():
        raise BackupError(f"Backup file is missing or unsafe: {path.name}")
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        return checksum, os.fstat(stream.fileno()).st_size


def entry(root: Path, relative: str) -> Entry:
    """Record a file's digest and size under its archive path."""
    checksum, size = digest_file(root / relative)
    return Entry(path=relative, sha256=checksum, size_bytes=size)


def protect_snapshot(connection: Connection) -> None:
    """Require a paused queue and exclude the three background workers."""
    paused = connection.execute(
        text("SELECT delivery_paused FROM operations_control WHERE id=1")
    ).scalar_one()
    if not paused:
        raise BackupError("Pause delivery and stop web, proxy and workers before backup")
    for lock in (54017621, 54017622, 54017623, BACKUP_LOCK):
        if not connection.execute(
            text("SELECT pg_try_advisory_xact_lock(:lock)"), {"lock": lock}
        ).scalar_one():
            raise BackupError("Stop all workers before backup")


def mail_key_digest() -> str:
    """Fingerprint the original mail key without storing it in the snapshot."""
    digest, size = digest_file(Path(os.environ["TRADE_HELPER_MAIL_KEY_FILE"]))
    if not size:
        raise BackupError("The original mail key is required")
    return digest


def resource_references(connection: Connection) -> dict[str, tuple[int, str | None]]:
    """List immutable resources and inbox files visible in this transaction."""
    references = connection.execute(
        text("""
        SELECT replace(id::text, '-', ''), size_bytes, sha256 FROM resources
        UNION ALL
        SELECT replace(attachment->>'id', '-', ''),
            (attachment->>'size_bytes')::bigint, NULL
        FROM inbox_messages, jsonb_array_elements(attachments) AS attachment
        """)
    )
    result = {}
    for name, size, digest in references:
        if not name or len(name) != 32 or set(name) - set("0123456789abcdef"):
            raise BackupError("Invalid attachment identifier")
        result[name] = (size, digest)
    return result


def check_resource_references(
    references: dict[str, tuple[int, str | None]], entries: list[Entry]
) -> None:
    """Reject snapshots missing files still referenced by the database."""
    inventory = {item.path: item for item in entries}
    for name, (size, digest) in references.items():
        item = inventory.get(f"{FILES}/{name}")
        if item is None or item.size_bytes != size or (digest and item.sha256 != digest):
            raise BackupError(
                f"Database references a missing or damaged attachment: {name}"
            )


def sync_path(path: Path) -> None:
    """Flush snapshot files and directory entries before reporting success."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def snapshot_path(destination: Path, resources: Path) -> Path:
    """Keep snapshots outside the deployment and out of earlier snapshots."""
    if (
        destination.exists()
        or destination.is_symlink()
        or not destination.parent.is_dir()
    ):
        raise BackupError("Choose a new snapshot name in an existing backup directory")
    parent = destination.parent.resolve(strict=True)
    data = resources.resolve(strict=True).parent
    if data.is_relative_to(parent):
        raise BackupError("Choose a backup directory outside the live data directory")
    # Compare directory identities as well as resolving symlinks. Bind mounts and
    # case-insensitive filesystems can expose the same directory under other names.
    for directory in (parent, *parent.parents):
        if directory.samefile(data) or directory.samefile(resources):
            raise BackupError("Choose a backup directory outside the live data directory")
        if (directory / MANIFEST).is_file() or (directory / DUMP).is_file():
            raise BackupError("Do not nest a new snapshot inside an existing snapshot")
    return parent / destination.name


def snapshot(destination: Path) -> None:
    """Publish the database and resources together in a separate backup directory."""
    resources = Path(os.environ["TRADE_HELPER_RESOURCE_DIR"])
    if resources.is_symlink() or not resources.is_dir():
        raise BackupError("The live resource directory is missing or unsafe")
    destination = snapshot_path(destination, resources)
    with database().begin() as connection:
        protect_snapshot(connection)
        write_snapshot(destination, resources, connection)


def write_snapshot(
    destination: Path, resources: Path, connection: Connection, *, online: bool = False
) -> None:
    """Verify and flush a private staging directory before publishing it."""
    arguments = ["pg_dump", "--format=custom", "--no-owner"]
    sources: Iterable[Path]
    if online:
        # The exporting transaction stays open through pg_dump. Only committed
        # UUIDs are copied, even if uploads continue while the dump is running.
        token = connection.execute(text("SELECT pg_export_snapshot()")).scalar_one()
        arguments.append(f"--snapshot={token}")
    references = resource_references(connection)
    if online:
        sources = (resources / name for name in sorted(references))
        db_size = connection.execute(text("SELECT pg_database_size(current_database())")).scalar_one()
        required = db_size + sum(size for size, _ in references.values())
        if shutil.disk_usage(destination.parent).free < required + 512 * 1024**2:
            raise BackupError("Insufficient space for a daily backup")
    else:
        sources = sorted(resources.iterdir())
    with TemporaryDirectory(dir=destination.parent, prefix=".snapshot-") as temporary:
        stage = Path(temporary) / "snapshot"
        stage.mkdir(mode=0o700)
        (stage / FILES).mkdir(mode=0o700)
        subprocess.run(
            [*arguments, "--file", str(stage / DUMP)],
            env=db_environment(),
            check=True,
        )
        entries = [entry(stage, DUMP)]
        for source in sources:
            if len(source.name) != 32 or set(source.name) - set("0123456789abcdef"):
                continue
            expected = digest_file(source)
            shutil.copyfile(source, stage / FILES / source.name)
            copied = entry(stage, f"{FILES}/{source.name}")
            if (copied.sha256, copied.size_bytes) != expected:
                raise BackupError(f"Snapshot copy failed verification: {source.name}")
            entries.append(copied)
        check_resource_references(references, entries)
        manifest = Manifest(
            version=2,
            database_identity=connection.execute(text(DATABASE_IDENTITY)).scalar_one(),
            key_sha256=mail_key_digest(),
            entries=tuple(entries),
        )
        (stage / MANIFEST).write_text(
            manifest.model_dump_json(indent=2), encoding="utf-8"
        )
        verify(stage)
        for item in manifest.entries:
            sync_path(stage / item.path)
        for path in (stage / MANIFEST, stage / FILES, stage):
            sync_path(path)
        if destination.exists() or destination.is_symlink():
            raise BackupError("Snapshot destination already exists")
        stage.rename(destination)
        sync_path(destination.parent)


def verify(backup: Path) -> Manifest:
    """Check the manifest, mandatory dump and each declared file."""
    if backup.is_symlink() or (backup / MANIFEST).is_symlink():
        raise BackupError("Unsafe manifest")
    manifest = Manifest.model_validate_json((backup / MANIFEST).read_bytes())
    names = [item.path for item in manifest.entries]
    if DUMP not in names or len(set(names)) != len(names):
        raise BackupError("Missing database dump or repeated manifest file")
    if manifest.version == 2 and not (
        manifest.database_identity and manifest.key_sha256
    ):
        raise BackupError("Missing database or key fingerprint")
    for expected in manifest.entries:
        if entry(backup, expected.path) != expected:
            raise BackupError(f"Integrity check failed: {expected.path}")
    subprocess.run(
        ["pg_restore", "--file", os.devnull, str(backup / DUMP)], check=True
    )
    return manifest


def verify_upgrade(backup: Path) -> None:
    """Check the saved snapshot against the original deployment before migrating."""
    manifest = verify(backup)
    with database().connect() as connection:
        identity = connection.execute(text(DATABASE_IDENTITY)).scalar_one()
    if (
        manifest.version != 2
        or manifest.database_identity != identity
        or manifest.key_sha256 != mail_key_digest()
    ):
        raise BackupError(
            "The upgrade snapshot belongs to a different database or mail key"
        )


def restore(backup: Path, *, allow_legacy: bool = False) -> None:
    """Restore to an empty environment and fence all historical pending sends."""
    from .queue_control import RESTORE_FENCE

    manifest = verify(backup)
    key_digest = mail_key_digest()
    if manifest.version == 1:
        if not allow_legacy:
            raise BackupError("Confirm the original key before restoring a legacy snapshot")
    elif manifest.key_sha256 != key_digest:
        raise BackupError("The restore target must use the original mail key")
    resources = Path(os.environ["TRADE_HELPER_RESOURCE_DIR"])
    if resources.is_symlink() or resources.resolve().is_relative_to(backup.resolve()):
        raise BackupError("Choose a separate, empty resource directory")
    if resources.exists() and any(resources.iterdir()):
        raise BackupError("The target resource directory must be empty")
    with database().connect() as connection:
        target_identity = connection.execute(text(DATABASE_IDENTITY)).scalar_one()
        if target_identity == manifest.database_identity:
            raise BackupError("Restore must use a different database from the snapshot source")
        count = connection.execute(
            text("""
            SELECT count(*) FROM pg_class JOIN pg_namespace ON relnamespace=pg_namespace.oid
            WHERE nspname='public'
        """)
        ).scalar_one()
        if count:
            raise BackupError("The target database must have an empty public schema")
    resources.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=resources.parent, prefix=".restore-") as staging:
        staged = Path(staging) / FILES
        staged.mkdir(mode=0o700)
        for item in manifest.entries:
            if item.path.startswith(f"{FILES}/"):
                target = staged / Path(item.path).name
                shutil.copyfile(backup / item.path, target)
                if entry(Path(staging), item.path) != item:
                    raise BackupError(f"Restore copy did not verify: {item.path}")
                sync_path(target)
        script = Path(staging) / "restore.sql"
        subprocess.run(
            ["pg_restore", "--no-owner", "--file", str(script), str(backup / DUMP)],
            check=True,
        )
        sync_path(staged)
        if resources.exists():
            resources.rmdir()
        staged.rename(resources)
        sync_path(resources.parent)
        # On failure leave the isolated resources for diagnosis. SQL rolls back.
        subprocess.run(
            [
                "psql",
                "--no-psqlrc",
                "--single-transaction",
                "--set=ON_ERROR_STOP=1",
                "--file",
                str(script),
                "--command",
                RESTORE_FENCE,
            ],
            env=db_environment(),
            check=True,
        )


def note_backup(path: Path, action: str) -> None:
    """Record successful operations without storing private path details."""
    with database().begin() as connection:
        connection.execute(
            text("INSERT INTO backup_events(action,snapshot) VALUES (:action,:name)"),
            {"action": action, "name": path.name[:200]},
        )


def main() -> int:
    """Run a local backup or explicit restore command."""
    try:
        match sys.argv[1:]:
            case ["create", destination, "--offline"]:
                snapshot(Path(destination))
                note_backup(Path(destination), "created")
            case ["verify", source]:
                verify(Path(source))
            case ["verify-upgrade", source]:
                verify_upgrade(Path(source))
            case ["restore", source, "--offline", "--confirm-empty-target"]:
                restore(Path(source))
                note_backup(Path(source), "restored")
            case ["restore", source, "--offline", "--confirm-empty-target", "--confirm-legacy-key"]:
                restore(Path(source), allow_legacy=True)
                note_backup(Path(source), "restored")
            case _:
                sys.stderr.write(
                    "Usage: backup create DIR --offline | verify DIR | "
                    "restore DIR --offline --confirm-empty-target\n",
                )
                return 2
    except (ValueError, OSError, BackupError, subprocess.CalledProcessError) as error:
        sys.stderr.write(f"Backup operation failed: {error}\n")
        return 1
    sys.stdout.write("Backup operation completed.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
