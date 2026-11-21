"""HTTP restore requires an unchanged preview and explicit, one-use confirmation."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from test_workbench_settings import client as client, root as root
from trade_helper.database import CustomerDatabase
from trade_helper.database_backup import inspect_backup


@pytest.fixture
def database(root: Path) -> CustomerDatabase:
    database = CustomerDatabase(root / "data/customers.sqlite")
    database.upsert({"name": "Historical Buyer", "notes": "original"})
    with database.connect() as connection:
        connection.execute("CREATE TABLE vendor_extension (payload TEXT)")
        connection.execute("INSERT INTO vendor_extension VALUES ('keep unknown history')")
        connection.commit()
    return database


def test_backup_preview_and_confirm_restore_keep_safety_snapshot(client: TestClient, database: CustomerDatabase, root: Path) -> None:
    created = client.post("/api/backups")
    assert created.status_code == 200
    backup_id = created.json()["id"]
    assert client.get("/api/backups").json()["items"][0]["id"] == backup_id
    database.upsert({"name": "New Buyer"})
    preview = client.post("/api/backups/preview", json={"backup_id": backup_id})
    assert preview.status_code == 200
    assert next(item["rows"] for item in preview.json()["current_counts"] if item["table"] == "customers") == 2
    assert next(item["rows"] for item in preview.json()["backup_counts"] if item["table"] == "customers") == 1
    confirmation = {"backup_id": backup_id, "preview_id": preview.json()["preview_id"]}
    refused = client.post("/api/backups/restore", json=confirmation)
    assert refused.status_code == 422
    assert database.search()["total"] == 2

    restored = client.post("/api/backups/restore", json={**confirmation, "confirmed": True})
    replay = client.post("/api/backups/restore", json={**confirmation, "confirmed": True})

    assert restored.status_code == 200
    assert replay.status_code == 409
    assert database.search()["total"] == 1
    with database.connect(read_only=True) as connection:
        assert connection.execute("SELECT payload FROM vendor_extension").fetchone()[0] == "keep unknown history"
    safety = inspect_backup(root / "backups" / restored.json()["safety_backup_id"])
    assert next(item.rows for item in safety.counts if item.table == "customers") == 2


def test_changed_database_invalidates_restore_proposal(client: TestClient, database: CustomerDatabase) -> None:
    backup_id = client.post("/api/backups").json()["id"]
    preview = client.post("/api/backups/preview", json={"backup_id": backup_id}).json()
    database.update_fields(1, {"notes": "new independent edit"})

    refused = client.post("/api/backups/restore", json={"backup_id": backup_id, "preview_id": preview["preview_id"], "confirmed": True})

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "RESTORE_PREVIEW_STALE"
    assert database.get(1)["notes"] == "new independent edit"


@pytest.mark.parametrize("selection", ["../customers.sqlite", "/tmp/customers.sqlite", "customers-invalid.sqlite"])
def test_restore_rejects_paths_outside_managed_backup_names(client: TestClient, database: CustomerDatabase, selection: str) -> None:
    before = database.path.read_bytes()

    response = client.post("/api/backups/preview", json={"backup_id": selection})

    assert response.status_code == 422
    assert database.path.read_bytes() == before


def test_future_backup_is_refused_before_modifying_live_database(client: TestClient, database: CustomerDatabase, root: Path) -> None:
    backup_id = client.post("/api/backups").json()["id"]
    path = root / "backups" / backup_id
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version=999")
    from trade_helper.database_backup import file_digest
    path.with_name(path.name + ".sha256").write_text(file_digest(path) + "\n")
    before = database.path.read_bytes()

    response = client.post("/api/backups/preview", json={"backup_id": backup_id})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DATABASE_FUTURE_SCHEMA"
    assert database.path.read_bytes() == before
