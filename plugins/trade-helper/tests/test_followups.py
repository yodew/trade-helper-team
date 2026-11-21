"""Follow-up classification respects business dates without rewriting old text."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from trade_helper.database import CustomerDatabase, CustomerError


@pytest.mark.parametrize("zone,expected", [("Asia/Shanghai", (1, 1, 2)), ("UTC", (0, 2, 1))])
def test_followup_counts_use_business_day_and_retained_original_dates(tmp_path: Path, zone: str, expected: tuple[int, int, int]) -> None:
    from trade_helper.customer_followups import FollowUpQuery, FollowUpView, select_followups

    db = CustomerDatabase(tmp_path / "customers.sqlite")
    dates = ["2026-11-16", "2026-11-16T17:30:00Z", "2026-11-18", "2026-11-24", "2026-12-01", "不确定日期", None]
    for index, value in enumerate(dates, 1):
        db.upsert({"company": f"Customer {index}", "next_follow_up_at": value})
    before = db.path.read_bytes()
    query = FollowUpQuery(FollowUpView.ALL, datetime(2026, 11, 16, 18, tzinfo=timezone.utc), zone)

    with db.connect(read_only=True) as connection:
        result = select_followups(connection, query)

    assert (result.summary.overdue, result.summary.today, result.summary.next7) == expected
    assert result.summary.invalid == result.summary.unscheduled == 1
    assert result.total == 6
    assert result.customer_ids == (1, 2, 3, 4, 5, 6)
    assert db.path.read_bytes() == before
    assert db.get(2)["next_follow_up_at"] == "2026-11-16T17:30:00Z"


def test_followup_pagination_and_invalid_filter_are_stable(tmp_path: Path) -> None:
    from trade_helper.customer_followups import FollowUpQuery, FollowUpView, select_followups

    db = CustomerDatabase(tmp_path / "customers.sqlite")
    for company, due in [("first", "2026-11-17"), ("second", "2026-11-18"), ("invalid", "tomorrow maybe")]:
        db.upsert({"company": company, "next_follow_up_at": due})
    reference = datetime(2026, 11, 17, tzinfo=timezone.utc)

    with db.connect(read_only=True) as connection:
        page = select_followups(connection, FollowUpQuery(FollowUpView.ALL, reference, "Asia/Shanghai", limit=1, offset=1))
        invalid = select_followups(connection, FollowUpQuery(FollowUpView.INVALID, reference, "Asia/Shanghai"))

    assert page.customer_ids == (2,)
    assert (page.total, page.limit, page.offset) == (3, 1, 1)
    assert invalid.customer_ids == (3,)


@pytest.mark.parametrize("zone", ["../outside", "Unknown/City"])
def test_unknown_business_timezone_is_rejected_without_changing_data(tmp_path: Path, zone: str) -> None:
    from trade_helper.customer_followups import FollowUpQuery, FollowUpView, select_followups

    db = CustomerDatabase(tmp_path / "customers.sqlite")
    db.initialize()
    before = db.path.read_bytes()

    with db.connect(read_only=True) as connection, pytest.raises(CustomerError):
        select_followups(connection, FollowUpQuery(FollowUpView.ALL, datetime.now(timezone.utc), zone))

    assert db.path.read_bytes() == before


def test_cli_followups_returns_invalid_dates_without_rewriting_them(tmp_path: Path) -> None:
    import json
    import os
    import subprocess
    import sys

    db = CustomerDatabase(tmp_path / "客户 资料.sqlite")
    db.upsert({"company": "Needs date review", "next_follow_up_at": "after exhibition"})
    db.upsert({"company": "Scheduled", "next_follow_up_at": "2026-11-18"})
    before = db.path.read_bytes()

    result = subprocess.run(
        [sys.executable, "-m", "trade_helper.cli", "customer", "--db", str(db.path), "follow-ups", "--view", "invalid", "--timezone", "Asia/Shanghai", "--json"],
        capture_output=True, text=True, check=False,
        env={**os.environ, "TRADE_HELPER_HOME": str(tmp_path / "isolated"), "TRADE_HELPER_CONFIG": str(tmp_path / "isolated/config.json")},
    )

    assert result.returncode == 0, result.stderr
    selection = json.loads(result.stdout)
    assert selection["customer_ids"] == [1]
    assert selection["summary"]["invalid"] == 1
    assert db.path.read_bytes() == before


def test_extreme_legacy_timestamp_is_listed_as_invalid(tmp_path: Path) -> None:
    from trade_helper.customer_followups import FollowUpQuery, FollowUpView, select_followups

    db = CustomerDatabase(tmp_path / "customers.sqlite")
    raw = "9999-12-31T23:59:59-12:00"
    db.upsert({"company": "Historical sentinel", "next_follow_up_at": raw})
    db.upsert({"company": "Valid future", "next_follow_up_at": "9999-12-31"})

    with db.connect(read_only=True) as connection:
        selection = select_followups(connection, FollowUpQuery(FollowUpView.INVALID, datetime.now(timezone.utc)))

    assert selection.customer_ids == (1,)
    assert selection.summary.later == 1
    assert db.get(1)["next_follow_up_at"] == raw
