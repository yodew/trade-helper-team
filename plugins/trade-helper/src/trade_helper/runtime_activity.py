"""Protect a runtime family while any of its processes performs SMTP delivery."""

from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import workspace_dir
from .database_lock import database_lock


def activity_root() -> Path:
    """A client can override business HOME without changing its managed interpreter."""
    prefix = Path(sys.prefix).resolve()
    if prefix.name == "runtime" and prefix.parent.parent.name == "runtimes":
        return prefix.parent.parent.parent
    if prefix.name == "runtime":
        return prefix.parent
    return workspace_dir()


@contextmanager
def runtime_activity_lock() -> Iterator[None]:
    """Share the bootstrap's HOME-level activation gate, independent of customer_db."""
    with database_lock(activity_root() / "runtime-activity", timeout=0):
        yield
