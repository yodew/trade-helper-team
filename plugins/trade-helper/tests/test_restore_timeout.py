"""A raw SQLite writer must not leave the public restore operation hanging."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from trade_helper.database import CustomerDatabase
from trade_helper.maintenance import create_backup, preview_restore


def test_restore_with_unmanaged_sqlite_writer_times_out_without_overwriting_current_data(tmp_path: Path) -> None:
    database = CustomerDatabase(tmp_path / "customers.sqlite")
    database.upsert({"company": "Original"})
    backup = create_backup(database.path, tmp_path / "backups")
    database.update_fields(1, {"notes": "current committed data"})
    preview = preview_restore(database.path, backup.path)
    program = """
from pathlib import Path
import sys
import trade_helper.sqlite_copy as copying
from trade_helper.maintenance import RestoreRequest, restore_database, MaintenanceError
copying.COPY_TIMEOUT_SECONDS = 0.03
try:
    restore_database(RestoreRequest(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])))
except MaintenanceError as error:
    print(error.code)
"""
    with closing(sqlite3.connect(database.path)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE customers SET notes='uncommitted data'")
        result = subprocess.run(
            [sys.executable, "-c", program, str(database.path), str(backup.path), preview.confirmation_token, str(tmp_path / "backups")],
            capture_output=True, text=True, timeout=5, check=False,
        )
        writer.rollback()

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "DATABASE_COPY_TIMEOUT"
    assert database.get(1)["notes"] == "current committed data"
