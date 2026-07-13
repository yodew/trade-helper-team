from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trade_helper.card_app import CARD_MIME_TYPE, CARD_URI, CUSTOMER_CARD_HTML, _card_result, create_card_server
from trade_helper.database import CustomerDatabase


class CustomerCardAppTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {"TRADE_HELPER_HOME": self.temp.name}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.db = CustomerDatabase(Path(self.temp.name) / "customers.sqlite")

    def test_card_keeps_full_customer_in_widget_meta(self) -> None:
        customer_id = self.db.upsert({
            "name": "Rudy",
            "company": "ABC Trading",
            "email": "rudyoo@126.com",
            "notes": "Sensitive sourcing notes",
        })["customer_id"]
        result = _card_result(self.db.get(customer_id))
        self.assertNotIn("notes", result.structuredContent)
        self.assertEqual("Sensitive sourcing notes", result.meta["customer"]["notes"])
        self.assertEqual(customer_id, result.structuredContent["customer_id"])
        self.assertIn("rudyoo@126.com", result.content[0].text)
        self.assertIn("下次跟进", result.content[0].text)

    def test_card_text_is_complete_fallback_for_non_ui_hosts(self) -> None:
        customer_id = self.db.upsert({"name": "Rudy", "company": "ABC", "email": "rudy@example.test", "stage": "follow-up needed"})["customer_id"]
        result = _card_result(self.db.get(customer_id))
        text = result.content[0].text
        self.assertIn("客户：Rudy", text)
        self.assertIn("公司：ABC", text)
        self.assertIn("邮箱：rudy@example.test", text)
        self.assertIn("阶段：follow-up needed", text)

    def test_widget_resource_and_server_are_constructible(self) -> None:
        server = create_card_server(self.db.path)
        self.assertIsNotNone(server)
        self.assertEqual("text/html;profile=mcp-app", CARD_MIME_TYPE)
        self.assertTrue(CARD_URI.startswith("ui://"))
        self.assertIn('rpc("tools/call"', CUSTOMER_CARD_HTML)
        self.assertIn("ui/notifications/tool-result", CUSTOMER_CARD_HTML)
        self.assertIn("toolResponseMetadata", CUSTOMER_CARD_HTML)
        self.assertIn("openai:set_globals", CUSTOMER_CARD_HTML)
        self.assertIn('callTool("refresh_customer_card"', CUSTOMER_CARD_HTML)
        self.assertIn("toolInput", CUSTOMER_CARD_HTML)
        self.assertIn('callTool("customer_update"', CUSTOMER_CARD_HTML)
        self.assertIn('callTool("customer_add_event"', CUSTOMER_CARD_HTML)
        self.assertIn("sendFollowUpMessage", CUSTOMER_CARD_HTML)

    def test_card_edit_uses_optimistic_concurrency(self) -> None:
        inserted = self.db.upsert({"name": "Rudy", "company": "ABC", "email": "rudy@example.test"})
        customer = self.db.get(inserted["customer_id"])
        updated = self.db.update_fields(
            customer["id"],
            {"country": "China", "stage": "follow-up needed"},
            customer["updated_at"],
        )
        self.assertEqual("China", updated["country"])
        self.assertEqual("follow-up needed", updated["stage"])
        with self.assertRaisesRegex(ValueError, "changed after the card was loaded"):
            self.db.update_fields(customer["id"], {"company": "Changed"}, customer["updated_at"])


if __name__ == "__main__":
    unittest.main()
