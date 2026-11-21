"""Customer value normalization and legacy filter aliases."""

from __future__ import annotations

from datetime import datetime
from typing import Any

CUSTOMER_FIELDS = (
    "name", "company", "email", "phone", "whatsapp", "country", "region", "city",
    "source", "stage", "priority", "interested_products", "target_price", "quantity",
    "packaging_requirements", "certification_requirements", "payment_terms", "trade_terms",
    "destination_port", "next_follow_up_at", "notes",
)
APPEND_FIELDS = {"interested_products", "packaging_requirements", "certification_requirements", "notes"}
SEARCH_FIELDS = set(CUSTOMER_FIELDS) - {"interested_products", "packaging_requirements", "certification_requirements"}
COUNTRY_FILTER_GROUPS = (
    {"美国", "美國", "usa", "us", "u.s.", "u.s.a.", "united states", "united states of america", "america"},
    {"英国", "英國", "uk", "u.k.", "united kingdom", "great britain", "britain"},
    {"德国", "德國", "germany", "deutschland"},
    {"法国", "法國", "france"},
    {"加拿大", "canada"},
    {"澳大利亚", "澳大利亞", "澳洲", "australia"},
    {"日本", "japan"},
    {"韩国", "韓國", "south korea", "korea", "republic of korea"},
)
FILTER_VALUE_ALIASES = {
    "stage": {
        "潜在客户": "potential customer", "潛在客戶": "potential customer",
        "新客户": "new customer", "新客戶": "new customer",
        "待跟进": "follow-up needed", "待跟進": "follow-up needed",
        "已报价": "quoted", "已報價": "quoted",
        "样品阶段": "sample sent", "樣品階段": "sample sent", "已寄样": "sample sent", "已寄樣": "sample sent",
        "已成交": "customer", "沉默客户": "inactive", "沉默客戶": "inactive",
    },
    "priority": {
        "高": "high", "高优先级": "high", "高優先級": "high",
        "中": "medium", "中优先级": "medium", "中優先級": "medium",
        "低": "low", "低优先级": "low", "低優先級": "low",
    },
}


class CustomerError(ValueError):
    pass


class AmbiguousCustomerError(CustomerError):
    pass


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def normalize(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(item).strip() for item in value if str(item).strip())
    text = " ".join(str(value).strip().split())
    return text or None


def split_tags(value: Any) -> list[str]:
    values = value if isinstance(value, list) else [value]
    result: list[str] = []
    seen: set[str] = set()
    for item in values:
        if item is None:
            continue
        for part in str(item).replace("，", ",").split(","):
            tag = normalize(part)
            if tag and tag.casefold() not in seen:
                seen.add(tag.casefold())
                result.append(tag)
    return result


def append_unique(existing: str | None, incoming: str | None) -> str | None:
    if not incoming:
        return existing
    if not existing:
        return incoming
    parts = [part.strip() for part in existing.split(" | ") if part.strip()]
    seen = {part.casefold() for part in parts}
    if incoming.casefold() not in seen:
        parts.append(incoming)
    return " | ".join(parts)


def filter_terms(field: str, value: str) -> list[str]:
    """Expand common UI filter aliases while keeping unknown values unchanged."""
    if field == "country":
        folded = value.casefold()
        for group in COUNTRY_FILTER_GROUPS:
            if folded in {item.casefold() for item in group}:
                return sorted(group, key=str.casefold)
    aliases = FILTER_VALUE_ALIASES.get(field, {})
    canonical = aliases.get(value, value)
    equivalents = {value, canonical}
    equivalents.update(label for label, target in aliases.items() if target.casefold() == canonical.casefold())
    return sorted(equivalents, key=str.casefold)
