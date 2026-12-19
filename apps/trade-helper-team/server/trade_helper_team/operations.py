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

from . import __version__
from .accounts import CsrfHeader, SessionCookie, audit, current_account, require_admin
from .capacity import DailyCapacity, Volume, volume
from .codex_rpc import configured_endpoint
from .database import database
from .lan import proxy_endpoint, valid_endpoint
from .lan_access import LanStatus, RefreshRequest, network_status, refresh_access

router = APIRouter(prefix="/api/v1")


def external_login_url() -> str | None:
    """Use the installed HTTPS listener, never an incoming Host header."""
    host = os.environ.get("TRADE_HELPER_HOST", "").lower().rstrip(".")
    port = os.environ.get("TRADE_HELPER_HTTPS_PORT")
    address = os.environ.get("TRADE_HELPER_BIND_IP", "")
    if config := os.environ.get("TRADE_HELPER_PROXY_CONFIG"):
        try:
            host, address = proxy_endpoint(Path(config))
        except (OSError, ValueError):
            return None
    if port not in {"443", "8443"} or not valid_endpoint(host, address):
        return None
    return f"https://{host}{':8443' if port == '8443' else ''}/login"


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
    outgoing_attachment_bytes: int


class EmployeeUsage(BaseModel):
    """Counts per employee without exposing private filenames."""

    model_config = ConfigDict(frozen=True)

    id: str
    display_name: str
    is_active: bool
    resource_count: int
    bytes_used: int
    weekly_growth_bytes: int | None


class BackupStatus(BaseModel):
    """Most recent verified backup or restore action."""

    model_config = ConfigDict(frozen=True)

    action: str
    snapshot: str
    completed_at: datetime


class SystemStatus(BaseModel):
    """Operational counters with no private message or file details."""

    model_config = ConfigDict(frozen=True)

    version: str = __version__
    external_login_url: str | None
    lan: LanStatus | None
    volume_total: int
    volume_free: int
    volume_online: bool
    disk_warning_percent: int
    disk_critical_percent: int
    memory_percent: float
    swap_used_bytes: int
    host_booted_at: datetime
    sustained_memory_pressure: bool
    last_inbox_success_at: datetime | None
    last_ai_check_at: datetime | None
    last_ai_check_status: str | None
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
    latest_daily_backup_at: datetime | None
    latest_daily_action: str | None
    mailbox_failures: int
    repeated_mailbox_failures: int
    oldest_queued_at: datetime | None


@router.get("/health/ready")
def readiness(workers: bool = False, since: int = 0) -> Readiness:
    """Return unavailable until the database is on the release's schema."""
    try:
        with database().connect() as connection:
            if schema_ready(connection) and (
                not workers or connection.execute(text("""
                    SELECT count(*)=3 FROM worker_health WHERE name IN ('smtp','imap','assistant')
                      AND last_seen>now()-interval '2 minutes' AND last_seen>=to_timestamp(:since)
                """), {"since": since}).scalar_one()
            ):
                return Readiness()
    except (KeyError, SQLAlchemyError):
        pass
    raise HTTPException(503, "Database or schema not ready")


@router.post("/system/refresh-access")
def refresh_lan(
    request: RefreshRequest, session: SessionCookie = None, csrf: CsrfHeader = None
) -> LanStatus:
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        require_admin(actor)
        state = refresh_access(request)
        audit(connection, actor.id, actor.id, "refresh_lan_access")
        return state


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
                    AS incoming_attachment_bytes,
                (SELECT COALESCE(sum(size_bytes),0) FROM (
                    SELECT DISTINCT part.value->>'id' AS resource_id,(part.value->>'size_bytes')::bigint AS size_bytes
                    FROM mail_deliveries d JOIN mail_batches b ON b.id=d.batch_id
                    CROSS JOIN LATERAL jsonb_array_elements(d.attachments) AS part(value)
                    WHERE b.confirmed_at IS NOT NULL
                ) attachments) AS outgoing_attachment_bytes
        """)
            )
            .mappings()
            .one()
        )
        employees = (
            connection.execute(
                text("""
            SELECT a.id::text AS id,a.display_name,a.is_active,count(r.id) AS resource_count,
                coalesce(sum(r.size_bytes),0) AS bytes_used,
                coalesce(sum(r.size_bytes),0)-(SELECT size_bytes FROM employee_resource_daily h
                    WHERE h.account_id=a.id AND h.day=(now() AT TIME ZONE 'UTC')::date-7) AS weekly_growth_bytes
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
                    "SELECT action,snapshot,completed_at FROM backup_events "
                    "WHERE action IN ('created','daily','restored') ORDER BY id DESC LIMIT 1"
                )
            )
            .mappings()
            .one_or_none()
        )
        queue = (
            connection.execute(
                text("""
            SELECT (SELECT COALESCE(memory_pressure_since<=now()-interval '5 minutes'
                    AND memory_sample_at>now()-interval '2 minutes',false) FROM operations_control WHERE id=1)
                        AS sustained_memory_pressure,
                (SELECT count(*) FROM inbox_sync WHERE reason='imap_unavailable') AS mailbox_failures,
                (SELECT count(*) FROM inbox_sync s JOIN accounts a ON a.id=s.account_id
                    WHERE a.is_active AND s.consecutive_failures>=3) AS repeated_mailbox_failures,
                (SELECT max(last_success) FROM inbox_sync) AS last_inbox_success_at,
                (SELECT max(created_at) FROM assistant_jobs WHERE kind='connection_check') AS last_ai_check_at,
                (SELECT status FROM assistant_jobs WHERE kind='connection_check'
                    ORDER BY created_at DESC,id DESC LIMIT 1) AS last_ai_check_status,
                (SELECT max(completed_at) FROM backup_events WHERE action IN ('created','daily')) AS latest_verified_backup_at,
                (SELECT max(completed_at) FROM backup_events WHERE action='daily') AS latest_daily_backup_at,
                (SELECT action FROM backup_events WHERE action IN ('daily','daily_failed','cleanup_failed')
                    ORDER BY id DESC LIMIT 1) AS latest_daily_action,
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
    try:
        warning = int(os.environ.get("TRADE_HELPER_DISK_WARNING_PERCENT", "20"))
        critical = int(os.environ.get("TRADE_HELPER_DISK_CRITICAL_PERCENT", "10"))
    except ValueError:
        warning, critical = 20, 10
    if not 0 < critical < warning < 100:
        warning, critical = 20, 10
    return SystemStatus.model_validate(
        dict(counts)
        | dict(queue)
        | {
            "volume_total": disk.total_bytes,
            "external_login_url": external_login_url(),
            "lan": network_status(),
            "volume_free": disk.free_bytes,
            "volume_online": disk.online,
            "disk_warning_percent": warning,
            "disk_critical_percent": critical,
            "memory_percent": psutil.virtual_memory().percent,
            "swap_used_bytes": psutil.swap_memory().used,
            "host_booted_at": datetime.fromtimestamp(psutil.boot_time(), UTC),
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
