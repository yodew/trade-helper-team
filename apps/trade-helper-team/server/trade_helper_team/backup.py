"""Create and restore verified snapshots while application services are offline."""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.engine import make_url

from .database import database
from .queue_control import apply

MANIFEST: Final = "manifest.json"
DUMP: Final = "database.dump"
FILES: Final = "resources"


class BackupError(Exception):
    """Backup or restore precondition failed."""


class Entry(BaseModel):
    """One backup file and its integrity metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: Annotated[
        str, StringConstraints(pattern=r"^(database\.dump|resources/[0-9a-f]{32})$")
    ]
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    size_bytes: Annotated[int, Field(ge=0)]


class Manifest(BaseModel):
    """Versioned snapshot inventory."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: Annotated[int, Field(ge=1, le=1)] = 1
    entries: tuple[Entry, ...]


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


def entry(root: Path, relative: str) -> Entry:
    """Hash a regular file without following symlinks."""
    path = root / relative
    if path.is_symlink() or not path.is_file() or path.parent.is_symlink():
        raise BackupError(f"Backup file is missing or unsafe: {relative}")
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    return Entry(path=relative, sha256=checksum, size_bytes=path.stat().st_size)


def snapshot(destination: Path) -> None:
    """Write a new backup directory atomically after verifying every copied file."""
    resources = Path(os.environ["TRADE_HELPER_RESOURCE_DIR"]).resolve()
    if destination.exists() or destination.resolve().is_relative_to(resources):
        raise BackupError(
            "Choose a new backup path outside the live resource directory"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix=".snapshot-") as temporary:
        stage = Path(temporary) / "snapshot"
        stage.mkdir(mode=0o700)
        (stage / FILES).mkdir(mode=0o700)
        subprocess.run(
            ["pg_dump", "--format=custom", "--no-owner", "--file", str(stage / DUMP)],
            env=db_environment(),
            check=True,
        )
        entries = [entry(stage, DUMP)]
        if resources.exists():
            for source in sorted(resources.iterdir()):
                if not (
                    len(source.name) == 32
                    and set(source.name) <= set("0123456789abcdef")
                ):
                    continue
                if source.is_symlink() or not source.is_file():
                    raise BackupError("Unexpected resource storage entry")
                shutil.copyfile(source, stage / FILES / source.name)
                entries.append(entry(stage, f"{FILES}/{source.name}"))
        (stage / MANIFEST).write_text(
            Manifest(entries=tuple(entries)).model_dump_json(indent=2), encoding="utf-8"
        )
        verify(stage)
        stage.rename(destination)


def verify(backup: Path) -> Manifest:
    """Check the manifest, mandatory dump and each declared file."""
    if (backup / MANIFEST).is_symlink():
        raise BackupError("Unsafe manifest")
    manifest = Manifest.model_validate_json((backup / MANIFEST).read_bytes())
    names = [item.path for item in manifest.entries]
    if DUMP not in names or len(set(names)) != len(names):
        raise BackupError("Missing database dump or repeated manifest file")
    for expected in manifest.entries:
        if entry(backup, expected.path) != expected:
            raise BackupError(f"Integrity check failed: {expected.path}")
    return manifest


def restore(backup: Path) -> None:
    """Restore to an empty environment and fence all historical pending sends."""
    manifest = verify(backup)
    resources = Path(os.environ["TRADE_HELPER_RESOURCE_DIR"]).resolve()
    if resources.exists() and any(resources.iterdir()):
        raise BackupError("The target resource directory must be empty")
    with database().connect() as connection:
        count = connection.execute(
            text("""
            SELECT count(*) FROM pg_tables WHERE schemaname='public'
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
        subprocess.run(
            [
                "pg_restore",
                "--dbname",
                db_environment().get("PGDATABASE", "postgres"),
                "--no-owner",
                "--exit-on-error",
                "--single-transaction",
                str(backup / DUMP),
            ],
            env=db_environment(),
            check=True,
        )
        apply("after-restore")
        if resources.exists():
            resources.rmdir()
        staged.rename(resources)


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
            case ["restore", source, "--offline", "--confirm-empty-target"]:
                restore(Path(source))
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
