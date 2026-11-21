"""Read-only follow-up selection using explicit business-day boundaries."""

from __future__ import annotations

import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum

from typing_extensions import assert_never

from .customer_time import business_date, business_zone
from .database_values import CUSTOMER_FIELDS, CustomerError


class FollowUpView(str, Enum):
    ALL = "all"
    OVERDUE = "overdue"
    TODAY = "today"
    NEXT7 = "next7"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class FollowUpQuery:
    view: FollowUpView
    reference_at: datetime
    timezone_name: str = "Asia/Shanghai"
    limit: int = 50
    offset: int = 0
    search_text: str = ""


@dataclass(frozen=True, slots=True)
class FollowUpSummary:
    overdue: int
    today: int
    next7: int
    later: int
    invalid: int
    unscheduled: int


@dataclass(frozen=True, slots=True)
class FollowUpSelection:
    customer_ids: tuple[int, ...]
    reference_date: str
    timezone_name: str
    summary: FollowUpSummary
    total: int
    limit: int
    offset: int


def _due_date(value: str, zone_name: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        try:
            parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        except ValueError:
            return None
    zone = business_zone(zone_name)
    try:
        return parsed.replace(tzinfo=zone).date() if parsed.tzinfo is None else parsed.astimezone(zone).date()
    except OverflowError:
        return None


def select_followups(conn: sqlite3.Connection, query: FollowUpQuery) -> FollowUpSelection:
    if query.limit < 1 or query.limit > 100 or query.offset < 0:
        raise CustomerError("跟进列表页大小应在 1 到 100 之间，偏移量不能为负数。")
    today = business_date(query.reference_at, query.timezone_name)
    counts: Counter[str] = Counter()
    selected: list[tuple[bool, date, int, int]] = []
    ranks = {"high": 0, "高": 0, "medium": 1, "中": 1, "low": 2, "低": 2}
    predicate = ""
    parameters: tuple[str, ...] = ()
    if query.search_text.strip():
        terms = [f"lower(c.{field}) LIKE lower(?)" for field in CUSTOMER_FIELDS]
        terms.extend(("EXISTS (SELECT 1 FROM customer_tags t WHERE t.customer_id=c.id AND lower(t.tag) LIKE lower(?))", "c.id IN (SELECT customer_id FROM customer_events WHERE lower(content) LIKE lower(?))"))
        predicate = " WHERE " + " OR ".join(terms)
        parameters = ("%" + query.search_text.strip() + "%",) * len(terms)
    for row in conn.execute("SELECT c.id,c.next_follow_up_at,c.priority FROM customers c" + predicate, parameters):
        raw = row["next_follow_up_at"]
        if raw is None or not str(raw).strip():
            counts["unscheduled"] += 1
            continue
        due = _due_date(str(raw).strip(), query.timezone_name)
        if due is None:
            bucket = "invalid"
        else:
            distance = (due - today).days
            bucket = "overdue" if distance < 0 else "today" if distance == 0 else "next7" if distance <= 7 else "later"
        counts[bucket] += 1
        match query.view:
            case FollowUpView.ALL:
                include = True
            case FollowUpView.OVERDUE | FollowUpView.TODAY | FollowUpView.NEXT7 | FollowUpView.INVALID:
                include = bucket == query.view.value
            case unexpected:
                assert_never(unexpected)
        if include:
            selected.append((due is None, due or date.max, ranks.get(str(row["priority"]).casefold(), 3), int(row["id"])))
    selected.sort()
    ids = tuple(item[3] for item in selected[query.offset:query.offset + query.limit])
    summary = FollowUpSummary(counts["overdue"], counts["today"], counts["next7"], counts["later"], counts["invalid"], counts["unscheduled"])
    return FollowUpSelection(ids, today.isoformat(), query.timezone_name, summary, len(selected), query.limit, query.offset)
