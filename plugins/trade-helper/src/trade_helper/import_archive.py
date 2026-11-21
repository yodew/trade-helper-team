"""Typed metadata that lets a Trade Helper workbook carry customer history."""

from typing import Final

from pydantic import BaseModel

from .workbench_customer_models import CustomerField

ARCHIVE_PREFIX: Final = "__trade_helper_history_v1_"
ARCHIVE_ERROR: Final = "工作簿中的外贸助手历史资料不完整或格式有误。"


class ArchiveTag(BaseModel, frozen=True, extra="forbid"):
    tag: str
    created_at: str


class ArchiveEvent(BaseModel, frozen=True, extra="forbid"):
    event_type: str
    content: str
    event_at: str
    created_at: str


class CustomerArchive(BaseModel, frozen=True, extra="forbid"):
    created_at: str
    updated_at: str
    empty_fields: tuple[CustomerField, ...] = ()
    tags: tuple[ArchiveTag, ...]
    events: tuple[ArchiveEvent, ...]
