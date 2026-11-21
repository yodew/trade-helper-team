"""Concurrent customer mutations share revision and transaction semantics."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from trade_helper.database import CustomerDatabase, CustomerError


@pytest.fixture
def database(tmp_path: Path) -> CustomerDatabase:
    db = CustomerDatabase(tmp_path / "customers.sqlite")
    db.upsert({"name": "Buyer", "company": "Example", "email": "buyer@example.test"})
    return db


def test_all_trade_fields_can_be_edited_without_touching_other_fields(database: CustomerDatabase) -> None:
    original = database.get(1)
    changes = {
        "region": "Europe", "source": "Trade fair", "target_price": "USD 5", "quantity": "5000",
        "packaging_requirements": "Recyclable", "certification_requirements": "CE",
        "payment_terms": "T/T", "trade_terms": "FOB", "destination_port": "Hamburg",
    }

    result = database.update_fields(1, changes, original["updated_at"])

    assert {field: result[field] for field in changes} == changes
    assert result["email"] == original["email"]
    assert result["created_at"] == original["created_at"]


@pytest.mark.parametrize("change", [{"tags": ["new"]}, {"event_type": "inquiry", "event_content": "new inquiry"}])
def test_tag_or_event_upsert_invalidates_a_previous_customer_revision(database: CustomerDatabase, change: dict[str, str | list[str]]) -> None:
    stale = database.get(1)["updated_at"]
    database.upsert({"email": "buyer@example.test", **change})

    with pytest.raises(CustomerError):
        database.update_fields(1, {"city": "stale edit"}, stale)

    assert database.get(1)["city"] is None


def test_stale_event_does_not_append_event_or_reschedule_customer(database: CustomerDatabase) -> None:
    stale = database.get(1)["updated_at"]
    database.update_fields(1, {"city": "new edit"}, stale)

    with pytest.raises(CustomerError):
        database.add_event(1, "follow-up", "stale event", next_follow_up_at="2026-12-01", expected_updated_at=stale)

    result = database.get(1)
    assert result["events"] == []
    assert result["next_follow_up_at"] is None


def test_stale_upsert_cannot_overwrite_a_more_recent_edit(database: CustomerDatabase) -> None:
    stale = database.get(1)["updated_at"]
    database.update_fields(1, {"city": "new edit"}, stale)

    with pytest.raises(CustomerError):
        database.upsert({"email": "buyer@example.test", "city": "stale", "expected_updated_at": stale})

    assert database.get(1)["city"] == "new edit"


def test_revisions_do_not_repeat_when_clock_is_frozen(database: CustomerDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    import trade_helper.customer_time as clock

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2030, 1, 1, tzinfo=timezone.utc)

    monkeypatch.setattr(clock, "datetime", FrozenDateTime)
    first = database.update_fields(1, {"city": "first"})
    second = database.update_fields(1, {"city": "second"}, first["updated_at"])
    third = database.update_fields(1, {"city": "third"}, second["updated_at"])

    assert len({first["updated_at"], second["updated_at"], third["updated_at"]}) == 3
    with pytest.raises(CustomerError):
        database.update_fields(1, {"city": "stale"}, first["updated_at"])


def test_failed_event_date_update_rolls_back_inserted_event(database: CustomerDatabase) -> None:
    with sqlite3.connect(database.path) as connection:
        connection.execute("CREATE TRIGGER reject_date BEFORE UPDATE OF next_follow_up_at ON customers BEGIN SELECT RAISE(ABORT,'test rollback'); END")

    with pytest.raises(CustomerError):
        database.add_event(1, "follow-up", "must roll back", next_follow_up_at="2026-12-01")

    assert database.get(1)["events"] == []


def test_legacy_revision_is_compared_as_an_opaque_value(database: CustomerDatabase) -> None:
    legacy = " 2020-01-01  10:30:00 "
    with database.connect() as connection:
        connection.execute("UPDATE customers SET updated_at=?", (legacy,))
        connection.commit()
    original = database.get(1)

    result = database.upsert({"email": "buyer@example.test", "city": "Shanghai", "expected_updated_at": original["updated_at"]})

    assert result["customer"]["city"] == "Shanghai"
