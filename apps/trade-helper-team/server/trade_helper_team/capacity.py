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


def volume(variable: str, *, require_mount: bool = False) -> Volume:
    """Return offline when the configured volume is missing."""
    value = os.environ.get(variable)
    if value:
        path = Path(value)
        if path.is_dir() and (not require_mount or path.is_mount()):
            usage = psutil.disk_usage(str(path))
            return Volume(online=True, total_bytes=usage.total, free_bytes=usage.free)
    return Volume(online=False, total_bytes=0, free_bytes=0)


def sample(connection: Connection) -> None:
    """Update today's point and retain a bounded measurement history."""
    data = volume("TRADE_HELPER_RESOURCE_DIR")
    if not data.online:
        return
    backup = volume(
        "TRADE_HELPER_BACKUP_DIR",
        require_mount=os.environ.get("TRADE_HELPER_BACKUP_REQUIRE_MOUNT") == "1",
    )
    connection.execute(
        text("""
            INSERT INTO capacity_history(day,data_bytes,data_free,backup_bytes,backup_free)
            VALUES ((now() AT TIME ZONE 'UTC')::date,:total,:free,:backup_total,:backup_free)
            ON CONFLICT(day) DO UPDATE SET data_bytes=EXCLUDED.data_bytes,data_free=EXCLUDED.data_free,
                backup_bytes=EXCLUDED.backup_bytes,backup_free=EXCLUDED.backup_free,sampled_at=now()
        """),
        {
            "total": data.total_bytes,
            "free": data.free_bytes,
            "backup_total": backup.total_bytes if backup.online else None,
            "backup_free": backup.free_bytes if backup.online else None,
        },
    )
    connection.execute(
        text(
            "DELETE FROM capacity_history WHERE day < (now() AT TIME ZONE 'UTC')::date-60"
        ),
    )
