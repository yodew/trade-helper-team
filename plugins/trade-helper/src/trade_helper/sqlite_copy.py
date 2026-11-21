"""Bounded SQLite copying, including locks held by unmanaged applications."""

from __future__ import annotations

import sqlite3
import time
from typing import Final

from .maintenance_models import MaintenanceError


COPY_TIMEOUT_SECONDS: Final = 30.0


def copy_database(source: sqlite3.Connection, destination: sqlite3.Connection) -> None:
    """Let SQLite roll back an incomplete copy when an external lock times out."""
    deadline = time.monotonic() + COPY_TIMEOUT_SECONDS

    def progress(status: int, remaining: int, total: int) -> None:
        if status != sqlite3.SQLITE_DONE and time.monotonic() >= deadline:
            raise MaintenanceError("DATABASE_COPY_TIMEOUT", "数据库复制等待超时，请关闭占用数据库的其他程序后重试。")

    original_timeout = int(destination.execute("PRAGMA busy_timeout").fetchone()[0])
    destination.execute("PRAGMA busy_timeout=0")
    try:
        source.backup(destination, pages=256, progress=progress, sleep=0.01)
    finally:
        destination.execute(f"PRAGMA busy_timeout={original_timeout}")
