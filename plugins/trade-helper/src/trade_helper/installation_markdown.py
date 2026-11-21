"""Exercise legacy customer, list and email Markdown fallbacks for installation."""

from __future__ import annotations

import tempfile
from pathlib import Path

from mcp.types import CallToolResult, TextContent
from pydantic import ValidationError

from .card_app import _card_result
from .customer_list_app import _list_result
from .database import CustomerDatabase
from .email_card_app import _preview_result


def _text(result: CallToolResult) -> str:
    """Treat a missing or non-text fallback as a failed installation contract."""
    if not result.content:
        return ""
    try:
        return TextContent.model_validate(result.content[0]).text
    except ValidationError:
        return ""


def check_markdown_fallback() -> tuple[bool, list[str]]:
    errors: list[str] = []
    customer = {
        "id": 1,
        "name": "安装测试客户",
        "company": "Trade Helper",
        "email": "install-check@example.test",
        "country": "China",
        "city": "Shanghai",
        "stage": "follow-up needed",
        "priority": "high",
        "interested_products": "Sample products",
        "next_follow_up_at": "2026-07-14",
        "tags": ["安装验收"],
        "events": [{"event_at": "2026-07-13", "content": "Markdown fallback verified"}],
    }
    customer_result = _card_result(customer)
    customer_text = _text(customer_result)
    if not customer_text.startswith("## ") or "\n- " not in customer_text:
        errors.append("客户降级输出不是可读的 Markdown 结构")
    for expected in ("安装测试客户", "install-check@example.test", "Sample products", "下次跟进"):
        if expected not in customer_text:
            errors.append(f"客户 Markdown 输出缺少：{expected}")

    with tempfile.TemporaryDirectory(prefix="trade-helper-list-fallback-") as home:
        database = CustomerDatabase(Path(home) / "customers.sqlite")
        _ = database.upsert(customer)
        list_result = _list_result(database, {"country": "China"})
    list_text = _text(list_result)
    if not list_text.startswith("## ") or "\n1. **" not in list_text:
        errors.append("客户列表降级输出不是可读的 Markdown 结构")
    for expected in ("客户列表", "安装测试客户", "install-check@example.test", "下次跟进"):
        if expected not in list_text:
            errors.append(f"客户列表 Markdown 输出缺少：{expected}")

    plan = {
        "plan_id": "install-check-plan",
        "status": "previewed",
        "expires_at": "2099-01-01 00:00:00",
        "confirmation_token": "install-check-token",
        "templates": {"subject": "Samples for {name}", "body": "Dear {name},\nPlease review the samples."},
        "messages": [{
            "name": "安装测试客户",
            "company": "Trade Helper",
            "email": "install-check@example.test",
            "subject": "Samples for 安装测试客户",
            "body": "Dear 安装测试客户,\nPlease review the samples.",
        }],
        "attachment": {
            "file_count": 1,
            "total_bytes": 2048,
            "items": [{"name": "sample-one.jpg", "size": 2048}],
        },
    }
    email_result = _preview_result(plan)
    email_text = _text(email_result)
    if not email_text.startswith("## ") or "\n### " not in email_text or "\n- " not in email_text:
        errors.append("邮件降级输出不是可读的 Markdown 结构")
    for expected in ("尚未发送", "install-check@example.test", "Please review the samples", "sample-one.jpg", "逐张添加"):
        if expected not in email_text:
            errors.append(f"邮件 Markdown 输出缺少：{expected}")
    return not errors, errors
