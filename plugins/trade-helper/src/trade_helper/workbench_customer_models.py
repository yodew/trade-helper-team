"""Typed browser contracts; historical values stay opaque and are never rewritten."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .customer_followups import FollowUpView
from .workbench_models import FrozenModel

CustomerField = Literal[
    "name", "company", "email", "phone", "whatsapp", "country", "region", "city",
    "source", "stage", "priority", "interested_products", "target_price", "quantity",
    "packaging_requirements", "certification_requirements", "payment_terms", "trade_terms",
    "destination_port", "next_follow_up_at", "notes",
]
FieldValue = Annotated[str, Field(max_length=20000)]


class CustomerEventView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")
    event_type: str
    content: str
    event_at: str | None


class CustomerView(BaseModel):
    """Known UI fields only; extra historical columns are kept in SQLite."""

    model_config = ConfigDict(frozen=True, extra="ignore")
    id: int
    name: str | None
    company: str | None
    email: str | None
    phone: str | None
    whatsapp: str | None
    country: str | None
    region: str | None
    city: str | None
    source: str | None
    stage: str | None
    priority: str | None
    interested_products: str | None
    target_price: str | None
    quantity: str | None
    packaging_requirements: str | None
    certification_requirements: str | None
    payment_terms: str | None
    trade_terms: str | None
    destination_port: str | None
    next_follow_up_at: str | None
    notes: str | None
    created_at: str
    updated_at: str
    tags: tuple[str, ...]
    events: tuple[CustomerEventView, ...]


class CustomerPage(FrozenModel):
    total: int
    limit: int
    offset: int
    customers: tuple[CustomerView, ...]


class CustomerQuery(FrozenModel):
    query: str = Field(default="", max_length=500)
    country: str = Field(default="", max_length=100)
    stage: str = Field(default="", max_length=100)
    priority: str = Field(default="", max_length=100)
    tag: str = Field(default="", max_length=100)
    limit: int = Field(default=30, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class FollowUpParameters(FrozenModel):
    query: str = Field(default="", max_length=500)
    view: FollowUpView = FollowUpView.TODAY
    limit: int = Field(default=30, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class FollowUpCounts(FrozenModel):
    overdue: int
    today: int
    next7: int
    later: int
    invalid: int
    unscheduled: int


class FollowUpPage(CustomerPage):
    reference_date: str
    timezone_name: str
    summary: FollowUpCounts


class CustomerPatch(FrozenModel):
    expected_updated_at: str = Field(min_length=1, max_length=200)
    changes: dict[CustomerField, FieldValue | None] = Field(min_length=1, max_length=21)


class EventInput(FrozenModel):
    expected_updated_at: str = Field(min_length=1, max_length=200)
    event_type: str = Field(default="follow-up", min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=20000)
    event_at: str | None = Field(default=None, max_length=100)
    next_follow_up_at: str | None = Field(default=None, max_length=100)


class HistoryQuery(FrozenModel):
    limit: int = Field(default=30, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class HistoryEventView(CustomerEventView):
    id: int


class HistoryPage(FrozenModel):
    total: int
    limit: int
    offset: int
    events: tuple[HistoryEventView, ...]
