#!/usr/bin/env python3
"""Check Trade Helper runtime requirements and workspace status."""

from __future__ import annotations

import importlib
import shutil
import sqlite3
import sys
from pathlib import Path

from trade_helper_config import config_path, ensure_workspace, load_config


REQUIRED_STDLIB = ["sqlite3", "zipfile", "smtplib", "ssl", "email", "json", "argparse"]


def status(ok: bool, label: str, detail: str = "", level: str | None = None) -> None:
    prefix = level or ("OK" if ok else "FAIL")
    suffix = f" - {detail}" if detail else ""
    print(f"[{prefix}] {label}{suffix}")


def can_write(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def main() -> None:
    failures = 0
    config = ensure_workspace()

    python_ok = sys.version_info >= (3, 10)
    status(python_ok, "Python version", sys.version.split()[0])
    failures += 0 if python_ok else 1

    uv_path = shutil.which("uv")
    status(bool(uv_path), "uv available", uv_path or "run scripts/bootstrap.py --install-missing after confirmation", "OK" if uv_path else "WARN")

    for module in REQUIRED_STDLIB:
        try:
            importlib.import_module(module)
            status(True, f"stdlib module {module}")
        except ImportError as exc:
            status(False, f"stdlib module {module}", str(exc))
            failures += 1

    for key in ["workspace_dir", "outbox_dir", "logs_dir", "backups_dir"]:
        path = Path(config[key]).expanduser()
        ok = can_write(path)
        status(ok, f"writable {key}", str(path))
        failures += 0 if ok else 1

    db_path = Path(config["customer_db"]).expanduser()
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE IF NOT EXISTS healthcheck_probe (id INTEGER PRIMARY KEY)")
        conn.execute("DROP TABLE healthcheck_probe")
        conn.close()
        status(True, "customer database", str(db_path))
    except sqlite3.Error as exc:
        status(False, "customer database", str(exc))
        failures += 1

    smtp_path = Path(config["smtp_config"]).expanduser()
    status(smtp_path.exists(), "SMTP config", str(smtp_path) if smtp_path.exists() else "not configured yet; required before sending email", "OK" if smtp_path.exists() else "WARN")
    status(config_path().exists(), "plugin config", str(config_path()))

    if failures:
        raise SystemExit(f"Healthcheck completed with {failures} failure(s).")
    print("Healthcheck completed successfully.")


if __name__ == "__main__":
    main()
