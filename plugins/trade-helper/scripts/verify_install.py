#!/usr/bin/env python3
"""End-to-end installation verification for the Trade Helper MCP server."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from trade_helper.card_app import CARD_MIME_TYPE, CARD_URI, _card_result
from trade_helper.customer_list_app import CUSTOMER_LIST_MIME_TYPE, CUSTOMER_LIST_URI, _list_result
from trade_helper.database import CustomerDatabase
from trade_helper.email_card_app import EMAIL_PREVIEW_MIME_TYPE, EMAIL_PREVIEW_URI, _preview_result


EXPECTED_TOOLS = {
    "customer_upsert",
    "customer_search",
    "customer_show",
    "customer_update",
    "customer_add_event",
    "show_customer_card",
    "refresh_customer_card",
    "show_customer_list",
    "refresh_customer_list",
    "sample_email_preview",
    "sample_email_revise",
    "sample_email_get_preview",
    "sample_email_send",
    "lead_rank_candidates",
}
TOOL_RESOURCES = {
    "customer_show": CARD_URI,
    "show_customer_card": CARD_URI,
    "refresh_customer_card": CARD_URI,
    "show_customer_list": CUSTOMER_LIST_URI,
    "refresh_customer_list": CUSTOMER_LIST_URI,
    "sample_email_preview": EMAIL_PREVIEW_URI,
    "sample_email_revise": EMAIL_PREVIEW_URI,
    "sample_email_get_preview": EMAIL_PREVIEW_URI,
    "sample_email_send": EMAIL_PREVIEW_URI,
}
APP_CALLABLE_TOOLS = {
    "customer_update",
    "customer_add_event",
    "show_customer_card",
    "refresh_customer_card",
    "show_customer_list",
    "refresh_customer_list",
    "sample_email_revise",
    "sample_email_get_preview",
    "sample_email_send",
}


def _markdown_fallback_check() -> tuple[bool, list[str]]:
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
    customer_text = customer_result.content[0].text
    if not customer_text.startswith("## ") or "\n- " not in customer_text:
        errors.append("客户降级输出不是可读的 Markdown 结构")
    for expected in ("安装测试客户", "install-check@example.test", "Sample products", "下次跟进"):
        if expected not in customer_text:
            errors.append(f"客户 Markdown 输出缺少：{expected}")

    with tempfile.TemporaryDirectory(prefix="trade-helper-list-fallback-") as home:
        database = CustomerDatabase(Path(home) / "customers.sqlite")
        database.upsert(customer)
        list_result = _list_result(database, {"country": "China"})
    list_text = list_result.content[0].text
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
    email_text = email_result.content[0].text
    if not email_text.startswith("## ") or "\n### " not in email_text or "\n- " not in email_text:
        errors.append("邮件降级输出不是可读的 Markdown 结构")
    for expected in ("尚未发送", "install-check@example.test", "Please review the samples", "sample-one.jpg", "逐张添加"):
        if expected not in email_text:
            errors.append(f"邮件 Markdown 输出缺少：{expected}")
    return not errors, errors


async def _probe_server() -> dict[str, Any]:
    checks = {
        "runtime": True,
        "mcp_start": False,
        "tools": False,
        "customer_card_resource": False,
        "customer_list_resource": False,
        "email_preview_resource": False,
        "tool_card_bindings": False,
        "lead_skill": False,
        "lead_ranking": False,
        "lead_contact_enrichment": False,
        "markdown_fallback": False,
    }
    errors: list[str] = []
    tool_count = 0
    resource_count = 0

    skill_root = Path(__file__).resolve().parents[1] / "skills" / "find-potential-customers"
    required_skill_files = (
        skill_root / "SKILL.md",
        skill_root / "agents" / "openai.yaml",
        skill_root / "references" / "source-and-evidence-policy.md",
        skill_root / "references" / "candidate-schema.md",
    )
    skill_text = required_skill_files[0].read_text(encoding="utf-8") if required_skill_files[0].is_file() else ""
    schema_text = required_skill_files[-1].read_text(encoding="utf-8") if required_skill_files[-1].is_file() else ""
    if (
        all(path.is_file() for path in required_skill_files)
        and "TODO" not in skill_text
        and "contact_research.attempted" in skill_text
        and '"contact_research"' in schema_text
    ):
        checks["lead_skill"] = True
    else:
        errors.append("潜在客户 Skill 文件不完整")

    try:
        with tempfile.TemporaryDirectory(prefix="trade-helper-install-check-") as home:
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "trade_helper.mcp_server"],
                env={**os.environ, "TRADE_HELPER_HOME": home},
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    checks["mcp_start"] = True
                    tools_result = await session.list_tools()
                    resources_result = await session.list_resources()
                    tools = {tool.name: tool for tool in tools_result.tools}
                    resources = {str(resource.uri): resource for resource in resources_result.resources}
                    tool_count = len(tools)
                    resource_count = len(resources)

                    missing_tools = sorted(EXPECTED_TOOLS - set(tools))
                    checks["tools"] = not missing_tools
                    if missing_tools:
                        errors.append("缺少 MCP 工具：" + "、".join(missing_tools))

                    bindings_ok = True
                    for tool_name, expected_uri in TOOL_RESOURCES.items():
                        tool = tools.get(tool_name)
                        actual_uri = ((tool.meta or {}).get("ui") or {}).get("resourceUri") if tool else None
                        if actual_uri != expected_uri:
                            bindings_ok = False
                            errors.append(f"{tool_name} 未绑定预期卡片资源")
                    for tool_name in APP_CALLABLE_TOOLS:
                        tool = tools.get(tool_name)
                        meta = tool.meta or {} if tool else {}
                        visibility = (meta.get("ui") or {}).get("visibility") or []
                        if "app" not in visibility:
                            bindings_ok = False
                            errors.append(f"{tool_name} 未开放给卡片内部调用")
                    checks["tool_card_bindings"] = bindings_ok

                    for uri, mime_type, check_key, required_text in (
                        (CARD_URI, CARD_MIME_TYPE, "customer_card_resource", "window.openai"),
                        (CUSTOMER_LIST_URI, CUSTOMER_LIST_MIME_TYPE, "customer_list_resource", "搜索客户、公司或邮箱"),
                        (EMAIL_PREVIEW_URI, EMAIL_PREVIEW_MIME_TYPE, "email_preview_resource", "重新编辑正文"),
                    ):
                        resource = resources.get(uri)
                        if resource is None:
                            errors.append(f"缺少卡片资源：{uri}")
                            continue
                        if resource.mimeType != mime_type:
                            errors.append(f"卡片资源 MIME 类型错误：{uri}")
                            continue
                        loaded = await session.read_resource(uri)
                        text = loaded.contents[0].text or ""
                        if required_text not in text:
                            errors.append(f"卡片资源内容不完整：{uri}")
                            continue
                        checks[check_key] = True

                    lead_result = await session.call_tool("lead_rank_candidates", arguments={
                        "research_request": {
                            "product": "installation verification product",
                            "target_country": "United States",
                            "timeframe_months": 12,
                            "max_results": 1,
                            "as_of_date": "2026-07-13",
                        },
                        "candidates": [{
                            "company": "Installation Verification Buyer",
                            "country": "United States",
                            "website": "https://buyer.example",
                            "business_roles": ["importer"],
                            "contacts": [{
                                "type": "email",
                                "value": "sourcing@buyer.example",
                                "source_url": "https://buyer.example/contact",
                                "public_business_contact": True,
                                "verification_status": "verified_official_domain",
                            }],
                            "contact_research": {
                                "attempted": True,
                                "searched_at": "2026-07-13",
                                "email_status": "verified",
                                "channels_checked": ["official_website"],
                                "pages_checked": ["https://buyer.example/contact"],
                            },
                            "evidence": [{
                                "source_type": "product_page",
                                "url": "https://buyer.example/products",
                                "title": "Product page",
                                "product_relevance": "broad",
                                "summary": "Synthetic installation-only evidence.",
                            }],
                            "risk_flags": [],
                        }],
                    })
                    lead_status = (lead_result.structuredContent or {}).get("status")
                    ranked_leads = (lead_result.structuredContent or {}).get("ranked") or []
                    lead_text = lead_result.content[0].text if lead_result.content else ""
                    checks["lead_ranking"] = lead_status == "ranked_not_saved" and "尚未写入客户库" in lead_text
                    if not checks["lead_ranking"]:
                        errors.append("潜在客户评分工具未返回预期结果")
                    checks["lead_contact_enrichment"] = bool(
                        ranked_leads
                        and ranked_leads[0].get("email_status") == "verified"
                        and ranked_leads[0].get("verified_emails") == ["sourcing@buyer.example"]
                        and ranked_leads[0].get("contacts")
                        and "邮箱补全：已验证" in lead_text
                    )
                    if not checks["lead_contact_enrichment"]:
                        errors.append("潜在客户联系方式补全结果未完整透传")
    except Exception as exc:  # pragma: no cover - exercised by installer failures
        errors.append(f"MCP 启动或通信失败：{exc}")

    markdown_ok, markdown_errors = _markdown_fallback_check()
    checks["markdown_fallback"] = markdown_ok
    errors.extend(markdown_errors)
    return {
        "ok": all(checks.values()),
        "checks": checks,
        "tool_count": tool_count,
        "resource_count": resource_count,
        "errors": errors,
    }


def verify_installation() -> dict[str, Any]:
    return asyncio.run(_probe_server())


def main() -> None:
    parser = argparse.ArgumentParser(description="验收外贸助手运行环境、MCP、卡片资源与 Markdown 降级输出")
    parser.add_argument("--json", action="store_true", help="输出机器可读结果")
    args = parser.parse_args()
    result = verify_installation()
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        for key, ok in result["checks"].items():
            print(f"[{'正常' if ok else '失败'}] {key}")
        for error in result["errors"]:
            print(f"[错误] {error}")
    raise SystemExit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
