from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


ROOT = Path(__file__).resolve().parents[1]


class MCPServerTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_server_starts_and_lists_trade_tools(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "trade_helper.mcp_server"],
                env={**os.environ, "TRADE_HELPER_HOME": home},
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.list_tools()
        names = {tool.name for tool in result.tools}
        self.assertEqual(
            {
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
                "workbench_open",
                "workbench_status",
                "workbench_stop",
            },
            names,
        )

    async def test_customer_tools_serialize_a_historical_binary_extension(self) -> None:
        from trade_helper.database import CustomerDatabase

        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "data" / "customers.sqlite"
            database = CustomerDatabase(path)
            identity = database.upsert({"company": "Historical Company"})["customer_id"]
            with database.connect() as connection:
                connection.execute("ALTER TABLE customers ADD COLUMN historic_binary BLOB")
                connection.execute("ALTER TABLE customers ADD COLUMN historic_text TEXT")
                connection.execute("UPDATE customers SET historic_binary=?,historic_text=?", (b"\x00\xff", "扩展字段"))
                connection.commit()
            original = path.read_bytes()
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "trade_helper.mcp_server"],
                env={**os.environ, "TRADE_HELPER_HOME": home, "TRADE_HELPER_CONFIG": str(Path(home) / "config.json")},
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool("customer_search", arguments={"filters": {"query": "Historical"}})
                    self.assertFalse(result.isError, result.content)
                    customer, = result.structuredContent["customers"]
                    self.assertEqual(customer["id"], identity)
                    self.assertEqual(customer["historic_text"], "扩展字段")
                    self.assertNotIn("historic_binary", customer)
                    shown = await session.call_tool("customer_show", arguments={"customer_id": identity})
                    self.assertFalse(shown.isError, shown.content)
                    self.assertEqual(shown.structuredContent["customer_id"], identity)
            self.assertEqual(path.read_bytes(), original)
            with database.connect(read_only=True) as connection:
                self.assertEqual(connection.execute("SELECT historic_binary FROM customers").fetchone()[0], b"\x00\xff")

    async def test_stdio_server_exposes_customer_card_resource(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "trade_helper.mcp_server"],
                env={**os.environ, "TRADE_HELPER_HOME": home},
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    resources = await session.list_resources()
                    widget = await session.read_resource("ui://trade-helper/customer-card-v4.html")
                    list_widget = await session.read_resource("ui://trade-helper/customer-list-v1.html")
                    email_widget = await session.read_resource("ui://trade-helper/email-preview-v1.html")
        show_tool = next(tool for tool in tools.tools if tool.name == "show_customer_card")
        universal_show_tool = next(tool for tool in tools.tools if tool.name == "customer_show")
        refresh_tool = next(tool for tool in tools.tools if tool.name == "refresh_customer_card")
        list_tool = next(tool for tool in tools.tools if tool.name == "show_customer_list")
        list_refresh_tool = next(tool for tool in tools.tools if tool.name == "refresh_customer_list")
        update_tool = next(tool for tool in tools.tools if tool.name == "customer_update")
        self.assertEqual("ui://trade-helper/customer-card-v4.html", show_tool.meta["ui"]["resourceUri"])
        self.assertEqual("ui://trade-helper/customer-card-v4.html", universal_show_tool.meta["ui"]["resourceUri"])
        self.assertEqual(["app"], refresh_tool.meta["ui"]["visibility"])
        resource_map = {str(resource.uri): resource for resource in resources.resources}
        self.assertEqual("text/html;profile=mcp-app", resource_map["ui://trade-helper/customer-card-v4.html"].mimeType)
        self.assertEqual("ui://trade-helper/customer-list-v1.html", list_tool.meta["ui"]["resourceUri"])
        self.assertEqual(["app"], list_refresh_tool.meta["ui"]["visibility"])
        self.assertTrue(list_refresh_tool.meta["openai/widgetAccessible"])
        self.assertIn("app", update_tool.meta["ui"]["visibility"])
        self.assertTrue(update_tool.meta["openai/widgetAccessible"])
        self.assertEqual("text/html;profile=mcp-app", resource_map["ui://trade-helper/customer-list-v1.html"].mimeType)
        self.assertIn("ui/notifications/tool-result", widget.contents[0].text)
        self.assertIn("搜索客户、公司或邮箱", list_widget.contents[0].text)
        preview_tool = next(tool for tool in tools.tools if tool.name == "sample_email_preview")
        reload_tool = next(tool for tool in tools.tools if tool.name == "sample_email_get_preview")
        send_tool = next(tool for tool in tools.tools if tool.name == "sample_email_send")
        self.assertEqual("ui://trade-helper/email-preview-v1.html", preview_tool.meta["ui"]["resourceUri"])
        self.assertEqual(["app"], reload_tool.meta["ui"]["visibility"])
        self.assertEqual("ui://trade-helper/email-preview-v1.html", send_tool.meta["ui"]["resourceUri"])
        self.assertIn("重新编辑正文", email_widget.contents[0].text)
        self.assertIn("再次确认并发送", email_widget.contents[0].text)

    async def test_stdio_server_ranks_leads_without_writing_customers(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "trade_helper.mcp_server"],
                env={**os.environ, "TRADE_HELPER_HOME": home},
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool("lead_rank_candidates", arguments={
                        "research_request": {"product": "blankets", "as_of_date": "2026-07-13"},
                        "candidates": [{
                            "company": "Example Buyer",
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
                            "evidence": [],
                            "risk_flags": [],
                        }],
                    })
        self.assertFalse(result.isError)
        self.assertEqual("ranked_not_saved", result.structuredContent["status"])
        self.assertEqual("verified", result.structuredContent["ranked"][0]["email_status"])
        self.assertEqual(["sourcing@buyer.example"], result.structuredContent["ranked"][0]["verified_emails"])
        self.assertIn("尚未写入客户库", result.content[0].text)

    async def test_customer_list_filters_and_refreshes_after_edit(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "trade_helper.mcp_server"],
                env={**os.environ, "TRADE_HELPER_HOME": home},
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    inserted = await session.call_tool("customer_upsert", arguments={"customer": {
                        "name": "US Buyer",
                        "email": "buyer@example.test",
                        "country": "United States",
                        "stage": "potential customer",
                        "priority": "high",
                    }})
                    customer_id = inserted.structuredContent["customer_id"]
                    filtered = await session.call_tool("show_customer_list", arguments={"filters": {"country": "美国", "priority": "高优先级"}})
                    customer = filtered.meta["customer_list"]["customers"][0]
                    await session.call_tool("customer_update", arguments={
                        "customer_id": customer_id,
                        "changes": {"stage": "customer", "company": "Updated Company"},
                    })
                    refreshed = await session.call_tool("refresh_customer_list", arguments={"filters": {"stage": "customer"}})
        self.assertFalse(filtered.isError)
        self.assertEqual(1, filtered.structuredContent["total"])
        self.assertEqual("US Buyer", customer["display_name"])
        self.assertFalse(refreshed.isError)
        self.assertEqual(1, refreshed.structuredContent["total"])
        self.assertEqual("Updated Company", refreshed.meta["customer_list"]["customers"][0]["company"])
