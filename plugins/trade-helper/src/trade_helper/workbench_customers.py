"""Browser adapter over the shared customer core and read-only history snapshots."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone

from .customer_followups import FollowUpQuery, select_followups
from .customer_operations import CustomerEdit, CustomerEvent
from .database import CustomerDatabase
from .database_values import CustomerError
from .workbench_customer_models import (
    CustomerPage, CustomerPatch, CustomerQuery, CustomerView, EventInput,
    FollowUpCounts, FollowUpPage, FollowUpParameters, HistoryPage, HistoryQuery,
)


def list_customers(database: CustomerDatabase, query: CustomerQuery) -> CustomerPage:
    return CustomerPage.model_validate(database.search(query.model_dump(exclude={"limit", "offset"}), query.limit, query.offset))


def get_customer(database: CustomerDatabase, customer_id: int) -> CustomerView:
    return CustomerView.model_validate(database.get(customer_id))


def edit_customer(database: CustomerDatabase, customer_id: int, patch: CustomerPatch) -> CustomerView:
    request = CustomerEdit(customer_id, tuple(patch.changes.items()), patch.expected_updated_at)
    return CustomerView.model_validate(database.edit(request))


def record_followup(database: CustomerDatabase, customer_id: int, event: EventInput) -> CustomerView:
    request = CustomerEvent(customer_id, event.event_type, event.content, event.event_at, event.next_follow_up_at, event.expected_updated_at, database.timezone_name)
    return CustomerView.model_validate(database.record_event(request))


def list_followups(database: CustomerDatabase, parameters: FollowUpParameters) -> FollowUpPage:
    query = FollowUpQuery(parameters.view, datetime.now(timezone.utc), database.timezone_name, parameters.limit, parameters.offset, parameters.query)
    with database.connect(read_only=True) as connection:
        selected = select_followups(connection, query)
        # All rows belong to the same read snapshot as the classification/counts.
        customers = []
        for customer_id in selected.customer_ids:
            row = connection.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone()
            customers.append(CustomerView.model_validate(database._enrich(connection, row)))
    return FollowUpPage(total=selected.total, limit=selected.limit, offset=selected.offset, customers=tuple(customers), reference_date=selected.reference_date, timezone_name=selected.timezone_name, summary=FollowUpCounts.model_validate(asdict(selected.summary)))


def customer_history(database: CustomerDatabase, customer_id: int, query: HistoryQuery) -> HistoryPage:
    with database.connect(read_only=True) as connection:
        if connection.execute("SELECT 1 FROM customers WHERE id=?", (customer_id,)).fetchone() is None:
            raise CustomerError("客户不存在，请刷新客户列表。")
        total = connection.execute("SELECT COUNT(*) FROM customer_events WHERE customer_id=?", (customer_id,)).fetchone()[0]
        events = tuple(dict(row) for row in connection.execute("SELECT id,event_type,content,event_at FROM customer_events WHERE customer_id=? ORDER BY event_at DESC,id DESC LIMIT ? OFFSET ?", (customer_id, query.limit, query.offset)))
    return HistoryPage.model_validate({"total": total, "limit": query.limit, "offset": query.offset, "events": events})
