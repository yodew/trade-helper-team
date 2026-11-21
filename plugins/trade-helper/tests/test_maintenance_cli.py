"""Drive data protection through the real CLI with isolated business data."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def run_cli(home: Path, arguments: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "trade_helper.cli", *arguments],
        capture_output=True, text=True, check=False,
        env={
            **os.environ, "HOME": str(home), "TRADE_HELPER_HOME": str(home / "workspace"),
            "TRADE_HELPER_CONFIG": str(home / "workspace/config/trade-helper.json"),
        },
    )


def test_backup_and_confirmed_restore_roundtrip_through_cli(tmp_path: Path) -> None:
    database = tmp_path / "客户 资料/custom.sqlite"
    initial = run_cli(tmp_path, [
        "customer", "--db", str(database), "upsert", "--data",
        json.dumps({"company": "Example Buyer", "email": "buyer@example.test", "notes": "before backup"}),
    ])
    assert initial.returncode == 0, initial.stderr
    backup = run_cli(tmp_path, ["data", "backup", "--db", str(database), "--backups-dir", str(tmp_path / "备份"), "--json"])
    assert backup.returncode == 0, backup.stdout + backup.stderr
    backup_path = json.loads(backup.stdout)["result"]["path"]
    verified = run_cli(tmp_path, ["data", "verify", "--backup", backup_path, "--json"])
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert json.loads(verified.stdout)["status"] == "verified"
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE customers SET notes='new business data'")
    preview = run_cli(tmp_path, ["data", "restore-preview", "--db", str(database), "--backup", backup_path, "--json"])
    assert preview.returncode == 0, preview.stdout + preview.stderr
    token = json.loads(preview.stdout)["result"]["confirmation_token"]

    rejected = run_cli(tmp_path, ["data", "restore", "--db", str(database), "--backup", backup_path, "--json"])
    assert rejected.returncode == 1
    assert json.loads(rejected.stdout)["status"] == "failed"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT notes FROM customers").fetchone()[0] == "new business data"

    restored = run_cli(tmp_path, [
        "data", "restore", "--db", str(database), "--backup", backup_path,
        "--backups-dir", str(tmp_path / "备份"), "--confirm", token, "--json",
    ])
    assert restored.returncode == 0, restored.stdout + restored.stderr
    result = json.loads(restored.stdout)
    assert result["status"] == "restored"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT id,notes FROM customers").fetchall() == [(1, "before backup")]
    with sqlite3.connect(result["result"]["safety_backup"]["path"]) as connection:
        assert connection.execute("SELECT notes FROM customers").fetchone()[0] == "new business data"


def test_verify_invalid_backup_has_structured_failure_and_preserves_input(tmp_path: Path) -> None:
    invalid = tmp_path / "damaged.sqlite"
    invalid.write_bytes(b"not a customer database")

    result = run_cli(tmp_path, ["data", "verify", "--backup", str(invalid), "--json"])

    assert result.returncode == 1
    assert json.loads(result.stdout)["status"] == "failed"
    assert invalid.read_bytes() == b"not a customer database"
