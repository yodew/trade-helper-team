#!/usr/bin/env python3
"""Initialize the Trade Helper workspace."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from trade_helper_config import ensure_workspace, write_smtp_template


CUSTOMER_DB_SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "customer-info-manager" / "scripts" / "customer_db.py"


def init_customer_db(db_path: Path) -> None:
    namespace: dict[str, object] = {"__file__": str(CUSTOMER_DB_SCRIPT), "__name__": "trade_helper_customer_db_setup"}
    exec(CUSTOMER_DB_SCRIPT.read_text(encoding="utf-8"), namespace)
    connect = namespace["connect"]
    init_db = namespace["init_db"]
    conn = connect(db_path)  # type: ignore[misc]
    try:
        init_db(conn)  # type: ignore[misc]
    finally:
        conn.close()


def main() -> None:
    if sys.version_info < (3, 10):
        raise SystemExit("Python 3.10+ is required. Use uv to create a managed environment.")

    config = ensure_workspace()
    smtp_template = write_smtp_template()
    db_path = Path(config["customer_db"]).expanduser()
    init_customer_db(db_path)

    print("Trade Helper workspace initialized.")
    print(f"Workspace: {config['workspace_dir']}")
    print(f"Config: {Path(config['workspace_dir']).expanduser() / 'config' / 'trade-helper.json'}")
    print(f"Customer DB: {db_path}")
    print(f"SMTP template: {smtp_template}")
    print("Next step: copy smtp.example.json to smtp.json and fill in your SMTP settings when email sending is needed.")


if __name__ == "__main__":
    main()
