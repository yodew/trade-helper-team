from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trade_helper.customer_list_app import (
    CUSTOMER_LIST_HTML,
    CUSTOMER_LIST_MIME_TYPE,
    CUSTOMER_LIST_URI,
    _list_result,
)
from trade_helper.database import CustomerDatabase


class CustomerListAppTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {"TRADE_HELPER_HOME": self.temp.name}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.db = CustomerDatabase(Path(self.temp.name) / "customers.sqlite")

    def test_result_keeps_list_payload_out_of_model_summary(self) -> None:
        self.db.upsert({
            "name": "Yodew",
            "company": "ABC",
            "email": "rudyoo@126.com",
            "country": "美国",
            "priority": "high",
            "notes": "Private sourcing details",
        })
        result = _list_result(self.db, {"country": "美国"})
        self.assertEqual(1, result.structuredContent["total"])
        self.assertNotIn("customers", result.structuredContent)
        customer = result.meta["customer_list"]["customers"][0]
        self.assertEqual("Yodew", customer["display_name"])
        self.assertNotIn("notes", customer)
        self.assertIn("rudyoo@126.com", result.content[0].text)

    def test_markdown_fallback_covers_multiple_results_and_empty_state(self) -> None:
        for index in range(3):
            self.db.upsert({"name": f"Buyer {index}", "email": f"buyer{index}@example.test", "country": "USA"})
        result = _list_result(self.db, {"country": "USA"}, limit=2)
        self.assertIn("客户列表：共 3 位", result.content[0].text)
        self.assertIn("还有 1 位客户未显示", result.content[0].text)
        clamped = _list_result(self.db, {"country": "USA"}, limit=2, offset=99)
        self.assertEqual(2, clamped.structuredContent["offset"])
        self.assertEqual(1, clamped.structuredContent["returned"])
        empty = _list_result(self.db, {"country": "Nowhere"})
        self.assertIn("未找到匹配记录", empty.content[0].text)
        self.assertIn("country=Nowhere", empty.content[0].text)

    def test_filters_support_ui_aliases_combination_and_partial_tags(self) -> None:
        self.db.upsert({
            "name": "US Buyer",
            "email": "us-buyer@example.test",
            "country": "United States",
            "stage": "follow-up needed",
            "priority": "high",
            "interested_products": "chemical fiber blanket",
            "tags": ["important customer"],
        })
        self.db.upsert({
            "name": "Canadian Buyer",
            "email": "ca-buyer@example.test",
            "country": "Canada",
            "stage": "quoted",
            "priority": "medium",
            "interested_products": "chemical fiber blanket",
            "tags": ["important customer"],
        })
        self.db.upsert({"name": "Closed Buyer", "email": "closed@example.test", "stage": "customer"})
        self.db.upsert({"name": "Prospect Buyer", "email": "prospect@example.test", "stage": "potential customer"})
        result = _list_result(self.db, {
            "country": "美国",
            "stage": "待跟进",
            "priority": "高优先级",
            "product": "fiber blanket",
            "tag": "important",
        })
        self.assertEqual(1, result.structuredContent["total"])
        self.assertEqual("US Buyer", result.meta["customer_list"]["customers"][0]["display_name"])
        closed = _list_result(self.db, {"stage": "customer"})
        self.assertEqual(1, closed.structuredContent["total"])
        self.assertEqual("Closed Buyer", closed.meta["customer_list"]["customers"][0]["display_name"])

    def test_widget_supports_search_filters_pagination_and_details(self) -> None:
        self.assertEqual("text/html;profile=mcp-app", CUSTOMER_LIST_MIME_TYPE)
        self.assertTrue(CUSTOMER_LIST_URI.startswith("ui://"))
        for expected in (
            'callTool("refresh_customer_list"',
            'callTool("show_customer_card"',
            'callTool("customer_update"',
            'callTool("customer_add_event"',
            "ui/notifications/tool-result",
            "toolResponseMetadata",
            "setWidgetState",
            "widgetState",
            "openai:set_globals",
            "搜索客户、公司或邮箱",
            "应用筛选",
            "上一页",
            "下一页",
            "返回列表",
            "编辑客户信息",
            "保存修改",
            "客户信息已更新，列表已刷新",
        ):
            self.assertIn(expected, CUSTOMER_LIST_HTML)

    def test_host_global_updates_cannot_rebootstrap_an_interactive_list(self) -> None:
        self.assertIn('async function bootstrap(globals = window.openai) {\n    if (state) return;', CUSTOMER_LIST_HTML)
        self.assertIn('if (state) return; if (!render(result))', CUSTOMER_LIST_HTML)
        self.assertIn('bootstrap(event.detail?.globals || window.openai)', CUSTOMER_LIST_HTML)
        self.assertNotIn('openai:set_globals", event => { if (!state)', CUSTOMER_LIST_HTML)


if __name__ == "__main__":
    unittest.main()
