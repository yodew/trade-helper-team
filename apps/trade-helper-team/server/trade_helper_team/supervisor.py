"""Supervise the three task processes as one deployment service."""

import logging
import os
import signal
import subprocess
import sys
from contextlib import suppress
from time import sleep
from typing import Final

from sqlalchemy.exc import SQLAlchemyError

from .database import database
from .operations import schema_ready

MODULES: Final = ("mail_worker", "inbox_sync", "assistant_worker")


def start() -> int:
    """Wait for the release schema and restart only the child process that exited."""
    stopping = False

    def stop(_signal: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not stopping:
        try:
            with database().connect() as connection:
                if schema_ready(connection):
                    break
        except SQLAlchemyError:
            sleep(2)
        else:
            sleep(2)
    if stopping:
        return 0
    workers: dict[str, subprocess.Popen[bytes]] = {}
    try:
        while not stopping:
            for module in MODULES:
                worker = workers.get(module)
                if worker is not None and worker.poll() is None:
                    continue
                if worker is not None:
                    logging.warning("%s exited with %s, restarting", module, worker.returncode)
                workers[module] = subprocess.Popen(
                    [sys.executable, "-m", f"trade_helper_team.{module}"],
                    start_new_session=True,
                )
            sleep(1)
    finally:
        for worker in workers.values():
            if worker.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(worker.pid, signal.SIGTERM)
        for worker in workers.values():
            try:
                worker.wait(timeout=25)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(worker.pid, signal.SIGKILL)
                worker.wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(start())
