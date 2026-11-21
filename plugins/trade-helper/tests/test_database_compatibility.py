"""Historical storage and read-only boundaries, using real isolated SQLite files."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Literal, assert_never

import pytest

from trade_helper import database_schema
from trade_helper.cli import healthcheck_result
from trade_helper.database import CustomerDatabase, CustomerError
from trade_helper.email_service import get_send_plan


FIXTURE = Path(__file__).parent / "fixtures" / "schema-v0.2.0.sql"


@pytest.fixture
def historical_db(tmp_path: Path) -> CustomerDatabase:
    path = tmp_path / "历史 客户.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(FIXTURE.read_text(encoding="utf-8"))
        conn.execute(
            "INSERT INTO customers(id,name,company,notes,created_at,updated_at) VALUES(41,?,?,?,?,?)",
            ("旧客户", "Legacy Trading", "保留原始备注", "2020-02-03 08:00:00", "2020-02-03 08:00:00"),
        )
        conn.execute("INSERT INTO customer_events(customer_id,event_type,content,event_at,created_at) VALUES(41,'inquiry','原始询盘','2020-02-03','2020-02-03')")
        conn.execute("INSERT INTO customer_tags(customer_id,tag,created_at) VALUES(41,'VIP','2020-02-03')")
    return CustomerDatabase(path)


@pytest.mark.parametrize("operation", ["search", "get", "email", "connect"])
def test_missing_database_reads_do_not_create_files(tmp_path: Path, operation: Literal["search", "get", "email", "connect"]) -> None:
    db = CustomerDatabase(tmp_path / "不存在" / "customers.sqlite")

    with pytest.raises(CustomerError):
        match operation:
            case "search":
                db.search()
            case "get":
                db.get(1)
            case "email":
                get_send_plan("old-plan", "unused-token", db.path)
            case "connect":
                with db.connect():
                    pytest.fail("missing database connection succeeded")
            case unreachable:
                assert_never(unreachable)

    assert not db.path.parent.exists()


@pytest.mark.parametrize("version", [0, 2])
def test_historical_reads_preserve_bytes_ids_relations_and_version(historical_db: CustomerDatabase, version: int) -> None:
    with sqlite3.connect(historical_db.path) as conn:
        conn.execute(f"PRAGMA user_version = {version}")
        conn.execute("DROP INDEX uq_customer_tags_ci")
        conn.execute("INSERT INTO customer_tags(customer_id,tag,created_at) VALUES(41,' vip ','2021-01-02')")
    before = historical_db.path.read_bytes()

    result = historical_db.search({"company": "Legacy"})

    assert result["customers"][0]["id"] == 41
    assert result["customers"][0]["tags"] == [" vip ", "VIP"]
    assert result["customers"][0]["events"][0]["content"] == "原始询盘"
    assert historical_db.path.read_bytes() == before


def test_initialize_preserves_existing_duplicate_tags_and_unknown_fields(historical_db: CustomerDatabase) -> None:
    with sqlite3.connect(historical_db.path) as conn:
        conn.execute("DROP INDEX uq_customer_tags_ci")
        conn.execute("ALTER TABLE customers ADD COLUMN custom_history TEXT")
        conn.execute("UPDATE customers SET custom_history='原有扩展' WHERE id=41")
        conn.execute("INSERT INTO customer_tags(customer_id,tag,created_at) VALUES(41,' vip ','2021-01-02')")
    before = historical_db.path.read_bytes()

    historical_db.initialize()

    assert historical_db.path.read_bytes() == before


@pytest.mark.parametrize("operation", ["initialize", "upsert", "connect"])
def test_future_schema_refuses_writes_without_version_or_content_changes(historical_db: CustomerDatabase, operation: Literal["initialize", "upsert", "connect"]) -> None:
    with sqlite3.connect(historical_db.path) as conn:
        conn.execute("PRAGMA user_version = 99")
    before = historical_db.path.read_bytes()

    with pytest.raises(CustomerError):
        match operation:
            case "initialize":
                historical_db.initialize()
            case "upsert":
                historical_db.upsert({"company": "New"})
            case "connect":
                with historical_db.connect() as conn:
                    conn.execute("UPDATE customers SET notes='overwritten'")
            case unreachable:
                assert_never(unreachable)

    assert historical_db.path.read_bytes() == before


@pytest.mark.parametrize("version", [0, 2])
def test_partial_schema_refuses_initialization_without_mutation(tmp_path: Path, version: int) -> None:
    path = tmp_path / "partial.sqlite"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE customers(id INTEGER PRIMARY KEY,name TEXT)")
        conn.execute(f"PRAGMA user_version = {version}")
    before = path.read_bytes()

    with pytest.raises(CustomerError):
        CustomerDatabase(path).initialize()

    assert path.read_bytes() == before


@pytest.mark.parametrize(("original", "changed"), [
    ("name TEXT", "name INTEGER"),
    ("id INTEGER PRIMARY KEY AUTOINCREMENT", "id INTEGER"),
    ("REFERENCES customers(id) ON DELETE CASCADE", ""),
])
def test_wrong_column_type_primary_key_or_relationship_refuses_writes(tmp_path: Path, original: str, changed: str) -> None:
    path = tmp_path / "wrong-shape.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(FIXTURE.read_text().replace(original, changed, 1))
    before = path.read_bytes()

    with pytest.raises(CustomerError):
        CustomerDatabase(path).upsert({"company": "New"})

    assert path.read_bytes() == before


def test_invalid_database_is_not_replaced_during_initialization(tmp_path: Path) -> None:
    path = tmp_path / "invalid.sqlite"
    path.write_bytes(b"not a sqlite database")

    with pytest.raises(CustomerError):
        CustomerDatabase(path).initialize()

    assert path.read_bytes() == b"not a sqlite database"


def test_readonly_database_supports_queries(historical_db: CustomerDatabase) -> None:
    historical_db.path.chmod(0o444)
    try:
        result = historical_db.get(41)
        assert result["notes"] == "保留原始备注"
    finally:
        historical_db.path.chmod(0o600)


def test_write_version_policy_is_independent_from_read_policy(historical_db: CustomerDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(database_schema, "SUPPORTED_WRITE_VERSIONS", (0,))
    before = historical_db.path.read_bytes()
    assert historical_db.get(41)["name"] == "旧客户"

    with pytest.raises(database_schema.DatabaseCompatibilityError) as error:
        with historical_db.connect() as conn:
            conn.execute("UPDATE customers SET notes='overwritten'")

    assert error.value.code == "DATABASE_SCHEMA_UNSUPPORTED"
    assert historical_db.path.read_bytes() == before


def test_legacy_writes_retain_version_and_do_not_add_normalized_duplicate_tags(historical_db: CustomerDatabase) -> None:
    with sqlite3.connect(historical_db.path) as conn:
        conn.execute("DROP INDEX uq_customer_tags_ci")
        conn.execute("PRAGMA user_version = 0")

    result = historical_db.upsert({"name": "旧客户", "company": "Legacy Trading", "city": "上海", "tags": ["vip", "新增"]})

    assert result["customer_id"] == 41
    assert result["customer"]["tags"] == ["VIP", "新增"]
    assert result["customer"]["city"] == "上海"
    with sqlite3.connect(historical_db.path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0


def test_healthcheck_on_missing_workspace_is_readonly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "uninitialized"
    monkeypatch.setenv("TRADE_HELPER_HOME", str(workspace))
    monkeypatch.delenv("TRADE_HELPER_CONFIG", raising=False)

    result = healthcheck_result()

    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "WORKSPACE_NOT_INITIALIZED"
    assert not workspace.exists()


def test_healthcheck_keeps_custom_database_and_config_bytes(historical_db: CustomerDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    tmp_path = historical_db.path.parent
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    config = workspace / "config.json"
    config.write_text(json.dumps({"customer_db": str(historical_db.path), "custom_setting": "保留"}), encoding="utf-8")
    monkeypatch.setenv("TRADE_HELPER_HOME", str(workspace))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(config))
    db_before, config_before = historical_db.path.read_bytes(), config.read_bytes()

    result = healthcheck_result()

    assert result["verification"]["checks"]["database"] is True
    assert result["verification"]["status"] == "failed"
    assert "WORKSPACE_PATH_UNAVAILABLE" in {issue["code"] for issue in result["errors"]}
    assert result["verification"]["paths"]["customer_db"] == str(historical_db.path)
    assert historical_db.path.read_bytes() == db_before
    assert config.read_bytes() == config_before
    assert list(workspace.iterdir()) == [config]
