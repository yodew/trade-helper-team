"""Readiness, maintenance controls and restricted operational status."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import psutil
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from .accounts import SessionCookie, current_account, require_admin
from .capacity import DailyCapacity, Volume, volume
from .codex_rpc import configured_endpoint
from .database import database

router = APIRouter(prefix="/api/v1")


def schema_ready(connection: Connection) -> bool:
    """Guard readiness against a missing or outdated database schema."""
    config = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    expected = set(ScriptDirectory.from_config(config).get_heads())
    actual = set(
        connection.execute(text("SELECT version_num FROM alembic_version")).scalars()
    )
    return bool(expected) and actual == expected


def heartbeat(
    connection: Connection, worker: Literal["smtp", "imap", "assistant"]
) -> None:
    """Mark a worker as running without storing its task inputs."""
    connection.execute(
        text("""
        INSERT INTO worker_health(name,last_seen) VALUES(:worker,now())
        ON CONFLICT (name) DO UPDATE SET last_seen=EXCLUDED.last_seen
    """),
        {"worker": worker},
    )


class Readiness(BaseModel):
    """Components available to take work."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ready"] = "ready"


class WorkerStatus(BaseModel):
    """Most recent worker heartbeat."""

    model_config = ConfigDict(frozen=True)

    name: str
    last_seen: datetime


class StorageUsage(BaseModel):
    """Logical usage totals in storage categories."""

    model_config = ConfigDict(frozen=True)

    database_bytes: int
    public_bytes: int
    private_bytes: int
    incoming_attachment_bytes: int


class EmployeeUsage(BaseModel):
    """Counts per employee without exposing private filenames."""

    model_config = ConfigDict(frozen=True)

    id: str
    display_name: str
    is_active: bool
    resource_count: int
    bytes_used: int


class BackupStatus(BaseModel):
    """Most recent verified backup or restore action."""

    model_config = ConfigDict(frozen=True)

    action: str
    snapshot: str
    completed_at: datetime


class SystemStatus(BaseModel):
    """Operational counters with no private message or file details."""

    model_config = ConfigDict(frozen=True)

    volume_total: int
    volume_free: int
    memory_percent: float
    cpu_percent: float
    delivery_paused: bool
    queued_deliveries: int
    uncertain_deliveries: int
    assistant_queued: int
    assistant_runtime_configured: bool
    workers: tuple[WorkerStatus, ...]
    backup_volume: Volume
    history: tuple[DailyCapacity, ...]
    storage: StorageUsage
    employee_usage: tuple[EmployeeUsage, ...]
    latest_backup: BackupStatus | None
    latest_verified_backup_at: datetime | None
    mailbox_failures: int
    repeated_mailbox_failures: int
    oldest_queued_at: datetime | None


@router.get("/health/ready")
def readiness() -> Readiness:
    """Return unavailable until the database is on the release's schema."""
    try:
        with database().connect() as connection:
            if schema_ready(connection):
                return Readiness()
    except (KeyError, SQLAlchemyError):
        pass
    raise HTTPException(503, "Database or schema not ready")


@router.get("/system")
def system_status(session: SessionCookie = None) -> SystemStatus:
    """Expose aggregate operational status to the administrator."""
    with database().connect() as connection:
        require_admin(current_account(connection, session))
        counts = (
            connection.execute(
                text("""
            SELECT (SELECT delivery_paused FROM operations_control WHERE id=1),
                (SELECT count(*) FROM mail_deliveries WHERE status='queued') AS queued_deliveries,
                (SELECT count(*) FROM mail_deliveries WHERE status='uncertain') AS uncertain_deliveries,
                (SELECT count(*) FROM assistant_jobs WHERE status='queued') AS assistant_queued
        """)
            )
            .mappings()
            .one()
        )
        workers = (
            connection.execute(
                text("SELECT name,last_seen FROM worker_health ORDER BY name")
            )
            .mappings()
            .all()
        )
        storage = (
            connection.execute(
                text("""
            SELECT pg_database_size(current_database()) AS database_bytes,
                (SELECT coalesce(sum(size_bytes),0) FROM resources WHERE visibility='public') AS public_bytes,
                (SELECT coalesce(sum(size_bytes),0) FROM resources WHERE visibility='private') AS private_bytes,
                (SELECT coalesce(sum((part.value->>'size_bytes')::bigint),0)
                    FROM inbox_messages AS m CROSS JOIN LATERAL jsonb_array_elements(m.attachments) AS part(value))
                    AS incoming_attachment_bytes
        """)
            )
            .mappings()
            .one()
        )
        employees = (
            connection.execute(
                text("""
            SELECT a.id::text AS id,a.display_name,a.is_active,count(r.id) AS resource_count,
                coalesce(sum(r.size_bytes),0) AS bytes_used
            FROM accounts AS a LEFT JOIN resources AS r ON r.owner_id=a.id
            WHERE a.role='employee' GROUP BY a.id ORDER BY bytes_used DESC,a.login_name LIMIT 100
        """)
            )
            .mappings()
            .all()
        )
        history = (
            connection.execute(
                text("SELECT * FROM capacity_history ORDER BY day DESC LIMIT 30")
            )
            .mappings()
            .all()
        )
        backup = (
            connection.execute(
                text(
                    "SELECT action,snapshot,completed_at FROM backup_events ORDER BY id DESC LIMIT 1"
                )
            )
            .mappings()
            .one_or_none()
        )
        queue = (
            connection.execute(
                text("""
            SELECT (SELECT count(*) FROM inbox_sync WHERE reason='imap_unavailable') AS mailbox_failures,
                (SELECT count(*) FROM inbox_sync s JOIN accounts a ON a.id=s.account_id
                    WHERE a.is_active AND s.consecutive_failures>=3) AS repeated_mailbox_failures,
                (SELECT max(completed_at) FROM backup_events WHERE action='created') AS latest_verified_backup_at,
                (SELECT min(b.scheduled_at) FROM mail_batches AS b JOIN mail_deliveries AS d ON d.batch_id=b.id
                    WHERE d.status='queued' AND b.scheduled_at<=now()) AS oldest_queued_at
        """)
            )
            .mappings()
            .one()
        )
    disk = volume("TRADE_HELPER_RESOURCE_DIR")
    backup_disk = volume(
        "TRADE_HELPER_BACKUP_DIR",
        require_mount=os.environ.get("TRADE_HELPER_BACKUP_REQUIRE_MOUNT") == "1",
    )
    if not os.environ.get("TRADE_HELPER_BACKUP_DIR") and history:
        measurement = DailyCapacity.model_validate(history[0])
        if (
            measurement.sampled_at > datetime.now(UTC) - timedelta(minutes=10)
            and measurement.backup_bytes is not None
        ):
            backup_disk = Volume(
                online=True,
                total_bytes=measurement.backup_bytes,
                free_bytes=measurement.backup_free or 0,
            )
    return SystemStatus.model_validate(
        dict(counts)
        | dict(queue)
        | {
            "volume_total": disk.total_bytes,
            "volume_free": disk.free_bytes,
            "memory_percent": psutil.virtual_memory().percent,
            "cpu_percent": psutil.cpu_percent(interval=0.1),
            "assistant_runtime_configured": configured_endpoint() is not None,
            "workers": workers,
            "backup_volume": backup_disk,
            "history": history,
            "storage": storage,
            "employee_usage": employees,
            "latest_backup": backup,
        }
    )
