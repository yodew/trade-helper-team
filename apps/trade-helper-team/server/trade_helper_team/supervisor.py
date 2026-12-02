"""Supervise the three task processes as one deployment service."""

import os
import signal
import subprocess
import sys
from contextlib import ExitStack
from time import sleep
from typing import Final

from sqlalchemy.exc import SQLAlchemyError

from .database import database
from .operations import schema_ready

MODULES: Final = ("mail_worker", "inbox_sync", "assistant_worker")


def start() -> int:
    """Wait for the release schema and restart the service if any worker exits."""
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
    with ExitStack() as cleanup:
        workers = [
            cleanup.enter_context(
                subprocess.Popen(
                    [sys.executable, "-m", f"trade_helper_team.{module}"],
                    env=os.environ,
                    start_new_session=True,
                )
            )
            for module in MODULES
        ]
        try:
            while not stopping and all(worker.poll() is None for worker in workers):
                sleep(1)
            return 0 if stopping else 1
        finally:
            for worker in workers:
                if worker.poll() is None:
                    os.killpg(worker.pid, signal.SIGTERM)
            for worker in workers:
                try:
                    worker.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    os.killpg(worker.pid, signal.SIGKILL)


if __name__ == "__main__":
    raise SystemExit(start())
