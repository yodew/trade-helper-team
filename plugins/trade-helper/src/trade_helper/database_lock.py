"""Cross-process write exclusion shared by business and maintenance operations."""

from __future__ import annotations

import errno
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Iterator

from .maintenance_models import MaintenanceError


def _acquire(stream: BinaryIO) -> None:
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _release(stream: BinaryIO) -> None:
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


@contextmanager
def database_lock(path: Path, timeout: float = 10.0) -> Iterator[None]:
    """Hold one database's advisory write lock, failing with a stable timeout."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(f".{path.name}.trade-helper.lock")
    descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    with os.fdopen(descriptor, "r+b") as stream:
        if os.fstat(stream.fileno()).st_size == 0:
            stream.write(b"\0")
            stream.flush()
        deadline = time.monotonic() + timeout
        while True:
            try:
                _acquire(stream)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise MaintenanceError("DATABASE_BUSY", "客户数据库正在执行写入或维护，请稍后重试。") from exc
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        try:
            yield
        finally:
            _release(stream)


@contextmanager
def delivery_maintenance_lock(path: Path) -> Iterator[None]:
    """Exclude irreversible delivery from restore, migration, and runtime switching."""
    canonical = path.expanduser().resolve()
    gate = canonical.with_name(canonical.name + ".delivery-maintenance")
    with database_lock(gate, timeout=0):
        yield
