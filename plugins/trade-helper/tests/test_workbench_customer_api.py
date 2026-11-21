"""Browser and plugin edits share one database and reject stale customer revisions."""

from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from trade_helper.database import CustomerDatabase
from trade_helper.workbench_auth import SessionRegistry
from trade_helper.workbench_http import AppContext, create_workbench_app
from trade_helper.workbench_models import ServiceRecord


@pytest.fixture
def database(tmp_path: Path) -> CustomerDatabase:
    db = CustomerDatabase(tmp_path / "历史 客户.sqlite")
    db.upsert({"name": "Alice", "company": "Example", "country": "Germany", "priority": "high", "stage": "潜在客户", "tags": ["样品"], "next_follow_up_at": "2001-01-01"})
    db.upsert({"name": "Bob", "company": "Other", "country": "Japan", "priority": "高", "stage": "potential customer", "next_follow_up_at": "unrecognized legacy date"})
    with db.connect() as connection:
        connection.execute("ALTER TABLE customers ADD COLUMN legacy_private TEXT")
        connection.execute("UPDATE customers SET legacy_private='preserve unknown',created_at=' 2000-01-01  10:00:00 '")
        connection.commit()
    return db


@pytest.fixture
def client(database: CustomerDatabase, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    root = database.path.parent / "workspace"
    monkeypatch.setenv("TRADE_HELPER_HOME", str(root))
    monkeypatch.setenv("TRADE_HELPER_CONFIG", str(root / "config/trade-helper.json"))
    record = ServiceRecord(instance_id="b" * 32, secret=SecretStr(secrets.token_urlsafe(32)), port=19542, pid=123, started_at=datetime.now(timezone.utc), customer_db=database.path)
    sessions = SessionRegistry(record)
    grant = sessions.consume_bootstrap(sessions.issue_bootstrap().nonce.get_secret_value())
    with TestClient(create_workbench_app(AppContext(record, sessions, lambda: None)), base_url=record.origin) as browser:
        browser.cookies.set(sessions.cookie_name, grant.cookie.get_secret_value())
        browser.headers.update({"X-Trade-Session": grant.header.get_secret_value(), "Origin": record.origin})
        yield browser


def test_browser_search_and_followup_classification_leave_historical_data_unchanged(client: TestClient, database: CustomerDatabase) -> None:
    original = database.path.read_bytes()

    found = client.get("/api/customers", params={"query": "Alice", "country": "德国", "limit": 1})
    invalid = client.get("/api/followups", params={"view": "invalid"})
    overdue = client.get("/api/followups", params={"view": "overdue"})
    second_page = client.get("/api/customers", params={"limit": 1, "offset": 1})
    legacy_stage = client.get("/api/customers", params={"stage": "潜在客户"})
    legacy_priority = client.get("/api/customers", params={"priority": "high"})
    searched_followups = client.get("/api/followups", params={"view": "all", "query": "样品"})

    assert found.status_code == 200
    assert found.json()["total"] == 1
    assert found.json()["customers"][0]["tags"] == ["样品"]
    assert found.json()["customers"][0]["created_at"] == " 2000-01-01  10:00:00 "
    assert invalid.json()["customers"][0]["next_follow_up_at"] == "unrecognized legacy date"
    assert overdue.json()["customers"][0]["id"] == 1
    assert invalid.json()["summary"]["invalid"] == 1
    assert second_page.json()["total"] == 2
    assert second_page.json()["customers"][0]["id"] == 2
    assert legacy_stage.json()["total"] == 2
    assert legacy_priority.json()["total"] == 2
    assert searched_followups.json()["total"] == 1
    assert searched_followups.json()["customers"][0]["id"] == 1
    assert database.path.read_bytes() == original


def test_browser_edit_is_visible_to_plugin_and_stale_plugin_revision_conflicts(client: TestClient, database: CustomerDatabase) -> None:
    original = client.get("/api/customers/1").json()
    changed = client.patch("/api/customers/1", json={"expected_updated_at": original["updated_at"], "changes": {"payment_terms": "T/T", "target_price": "USD 5"}})
    assert changed.status_code == 200
    assert database.get(1)["payment_terms"] == "T/T"
    database.update_fields(1, {"city": "plugin edit"}, changed.json()["updated_at"])

    conflict = client.patch("/api/customers/1", json={"expected_updated_at": changed.json()["updated_at"], "changes": {"city": "stale browser"}})

    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "CUSTOMER_CONFLICT"
    assert database.get(1)["city"] == "plugin edit"
    assert database.get(1)["legacy_private"] == "preserve unknown"
    assert database.get(1)["created_at"] == original["created_at"]


def test_followup_event_and_reschedule_commit_together_and_history_paginates(client: TestClient, database: CustomerDatabase) -> None:
    revision = database.get(1)["updated_at"]
    created = client.post("/api/customers/1/events", json={"expected_updated_at": revision, "content": "已确认样品需求", "next_follow_up_at": "2030-01-01"})
    assert created.status_code == 200
    after = database.get(1)
    assert after["next_follow_up_at"] == "2030-01-01"
    assert after["events"][0]["content"] == "已确认样品需求"
    database.add_event(1, "call", "second event", expected_updated_at=after["updated_at"])

    page = client.get("/api/customers/1/events", params={"limit": 1, "offset": 1})
    stale = client.post("/api/customers/1/events", json={"expected_updated_at": revision, "content": "must not append", "next_follow_up_at": "2040-01-01"})

    assert page.status_code == 200
    assert page.json()["total"] == 2
    assert len(page.json()["events"]) == 1
    assert page.json()["events"][0]["content"] == "已确认样品需求"
    assert stale.status_code == 409
    assert database.get(1)["next_follow_up_at"] == "2030-01-01"
    assert len(database.get(1)["events"]) == 2


def test_future_schema_is_rejected_by_browser_without_modification(client: TestClient, database: CustomerDatabase) -> None:
    with sqlite3.connect(database.path) as connection:
        connection.execute("PRAGMA user_version=999")
    original = database.path.read_bytes()

    response = client.patch("/api/customers/1", json={"expected_updated_at": "old revision", "changes": {"city": "refused"}})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DATABASE_FUTURE_SCHEMA"
    assert database.path.read_bytes() == original


@pytest.mark.parametrize("body", [
    {"changes": {"city": "without revision"}},
    {"expected_updated_at": "opaque", "changes": {"legacy_private": "forbidden"}},
    {"expected_updated_at": "opaque", "changes": {"city": "x" * 65537}},
])
def test_invalid_browser_edit_preserves_records(client: TestClient, database: CustomerDatabase, body: dict[str, str | dict[str, str]]) -> None:
    original = database.path.read_bytes()

    response = client.patch("/api/customers/1", json=body)

    assert response.status_code in {413, 422}
    assert database.path.read_bytes() == original
