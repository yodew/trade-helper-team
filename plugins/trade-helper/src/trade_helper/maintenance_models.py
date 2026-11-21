"""Immutable data-maintenance requests, results, and sanitized errors."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .database_values import CustomerError


class MaintenanceError(CustomerError):
    """An expected maintenance failure safe to return at a user boundary."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class TableCount:
    table: str
    rows: int


@dataclass(frozen=True, slots=True)
class BackupRecord:
    path: Path
    sha256: str
    schema_version: int
    counts: tuple[TableCount, ...]


@dataclass(frozen=True, slots=True)
class RestorePreview:
    database_path: Path
    backup: BackupRecord
    current_sha256: str
    current_counts: tuple[TableCount, ...]
    confirmation_token: str


@dataclass(frozen=True, slots=True)
class RestoreRequest:
    database_path: Path
    backup_path: Path
    confirmation_token: str
    backups_dir: Path


@dataclass(frozen=True, slots=True)
class RestoreResult:
    restored: BackupRecord
    safety_backup: BackupRecord


@dataclass(frozen=True, slots=True)
class MigrationResult:
    status: Literal["migrated", "unchanged"]
    from_version: int
    to_version: int
    backup: BackupRecord | None
