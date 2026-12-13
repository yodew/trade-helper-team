"""Measure configured volumes without disclosing individual files."""

import os
from datetime import date, datetime
from pathlib import Path

import psutil
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.engine import Connection


class Volume(BaseModel):
    """Online state and current filesystem allocation."""

    model_config = ConfigDict(frozen=True)

    online: bool
    total_bytes: int
    free_bytes: int


class DailyCapacity(BaseModel):
    """Latest capacity sample for one UTC day."""

    model_config = ConfigDict(frozen=True)

    day: date
    data_bytes: int
    data_free: int
    backup_bytes: int | None
    backup_free: int | None
    sampled_at: datetime
    temporary_bytes: int | None = None
    log_bytes: int | None = None
    snapshot_bytes: int | None = None


def volume(variable: str, *, require_mount: bool = False) -> Volume:
    """Return offline when the configured volume is missing."""
    value = os.environ.get(variable)
    if value:
        path = Path(value)
        if path.is_dir() and (not require_mount or path.is_mount()):
            usage = psutil.disk_usage(str(path))
            return Volume(online=True, total_bytes=usage.total, free_bytes=usage.free)
    return Volume(online=False, total_bytes=0, free_bytes=0)


def directory_bytes(root: Path | None, pattern: str = "*") -> int | None:
    """Sum regular files for a configured category, ignoring symlinks."""
    if root is None or not root.is_dir():
        return None
    total = 0
    try:
        paths = root.rglob(pattern) if pattern == "*" else root.glob(pattern)
        for path in paths:
            if not path.is_symlink() and path.is_file():
                try:
                    total += path.stat().st_size
                except FileNotFoundError:
                    continue
    except OSError:
        return None
    return total


def sample(connection: Connection) -> None:
    """Update today's point and retain a bounded measurement history."""
    data = volume("TRADE_HELPER_RESOURCE_DIR")
    if not data.online:
        return
    connection.execute(text("""
        UPDATE operations_control SET memory_pressure_since=CASE
            WHEN :high AND memory_sample_at>=now()-interval '2 minutes'
                THEN COALESCE(memory_pressure_since,now())
            WHEN :high THEN now()
        END,memory_sample_at=now() WHERE id=1
    """), {"high": psutil.virtual_memory().percent >= 90})
    recent = connection.execute(text("""
        SELECT 1 FROM capacity_history WHERE day=(now() AT TIME ZONE 'UTC')::date
            AND sampled_at>now()-interval '5 minutes'
    """)).scalar_one_or_none()
    if recent:
        return
    backup = volume(
        "TRADE_HELPER_BACKUP_DIR",
        require_mount=os.environ.get("TRADE_HELPER_BACKUP_REQUIRE_MOUNT") == "1",
    )
    resource_dir = Path(os.environ["TRADE_HELPER_RESOURCE_DIR"])
    backup_dir = Path(os.environ["TRADE_HELPER_BACKUP_DIR"]) if backup.online else None
    connection.execute(
        text("""
            INSERT INTO capacity_history(day,data_bytes,data_free,backup_bytes,backup_free,temporary_bytes,log_bytes,snapshot_bytes)
            VALUES ((now() AT TIME ZONE 'UTC')::date,:total,:free,:backup_total,:backup_free,:temporary,:logs,:snapshots)
            ON CONFLICT(day) DO UPDATE SET data_bytes=EXCLUDED.data_bytes,data_free=EXCLUDED.data_free,
                backup_bytes=EXCLUDED.backup_bytes,backup_free=EXCLUDED.backup_free,sampled_at=now(),
                temporary_bytes=EXCLUDED.temporary_bytes,log_bytes=EXCLUDED.log_bytes,snapshot_bytes=EXCLUDED.snapshot_bytes
        """),
        {
            "total": data.total_bytes,
            "free": data.free_bytes,
            "backup_total": backup.total_bytes if backup.online else None,
            "backup_free": backup.free_bytes if backup.online else None,
            "temporary": directory_bytes(resource_dir, "*.upload"),
            "logs": directory_bytes(resource_dir.parent / "logs"),
            "snapshots": directory_bytes(backup_dir),
        },
    )
    connection.execute(
        text(
            "DELETE FROM capacity_history WHERE day < (now() AT TIME ZONE 'UTC')::date-60"
        ),
    )

    connection.execute(text("""
        INSERT INTO employee_resource_daily(account_id,day,size_bytes)
        SELECT a.id,(now() AT TIME ZONE 'UTC')::date,COALESCE(sum(r.size_bytes),0)
        FROM accounts a LEFT JOIN resources r ON r.owner_id=a.id
        WHERE a.role='employee' GROUP BY a.id
        ON CONFLICT(account_id,day) DO UPDATE SET size_bytes=EXCLUDED.size_bytes
    """))
    connection.execute(text("DELETE FROM employee_resource_daily WHERE day < (now() AT TIME ZONE 'UTC')::date-60"))
