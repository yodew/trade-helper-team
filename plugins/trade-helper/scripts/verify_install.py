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

from trade_helper.card_app import CARD_MIME_TYPE, CARD_URI
from trade_helper.customer_list_app import CUSTOMER_LIST_MIME_TYPE, CUSTOMER_LIST_URI
from trade_helper.installation_contracts import APP_CALLABLE_TOOLS, EXPECTED_TOOLS, TOOL_RESOURCES
from trade_helper.email_card_app import EMAIL_PREVIEW_MIME_TYPE, EMAIL_PREVIEW_URI
from trade_helper.installation_markdown import check_markdown_fallback as _markdown_fallback_check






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
        "workbench_status": False,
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
                env={**os.environ, "TRADE_HELPER_HOME": home, "TRADE_HELPER_CONFIG": str(Path(home) / "config/trade-helper.json")},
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

                    status_result = await session.call_tool("workbench_status")
                    checks["workbench_status"] = not status_result.isError and (status_result.structuredContent or {}).get("status") == "stopped"
                    if not checks["workbench_status"]:
                        errors.append("工作台状态入口未返回预期结果")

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
