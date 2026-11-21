"""Explicit business dates and monotonic customer revision timestamps."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .database_values import CustomerError


def business_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise CustomerError("业务时区无法识别，请在设置中选择有效时区。") from exc


def business_date(reference: datetime, zone_name: str) -> date:
    if reference.tzinfo is None:
        raise CustomerError("日期计算需要带时区的参考时间。")
    return reference.astimezone(business_zone(zone_name)).date()


def next_customer_timestamp(previous: str | None = None) -> str:
    candidate = datetime.now(timezone.utc)
    if previous:
        try:
            parsed = datetime.fromisoformat(previous)
        except ValueError:
            parsed = None
        if parsed is not None and parsed.tzinfo is not None and parsed >= candidate:
            candidate = parsed.astimezone(timezone.utc) + timedelta(microseconds=1)
    return candidate.isoformat(timespec="microseconds")
