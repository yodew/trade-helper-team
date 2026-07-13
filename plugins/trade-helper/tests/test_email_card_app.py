from __future__ import annotations

import unittest

from trade_helper.email_card_app import EMAIL_PREVIEW_HTML, _preview_result, _preview_text


class EmailPreviewCardTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.plan = {
            "plan_id": "plan-1", "status": "previewed", "expires_at": "2026-07-13 12:00:00",
            "confirmation_token": "secret-token",
            "templates": {"subject": "Hello {name}", "body": "Dear {name}"},
            "messages": [{"name": "Rudy", "email": "rudy@example.test", "subject": "Hello Rudy", "body": "Dear Rudy"}],
            "attachment": {"file_count": 2, "total_bytes": 4096, "items": [{"name": "one.jpg", "size": 2048}, {"name": "two.jpg", "size": 2048}]},
        }

    def test_preview_has_readable_non_ui_fallback(self) -> None:
        text = _preview_text(self.plan)
        self.assertIn("尚未发送", text)
        self.assertIn("rudy@example.test", text)
        self.assertIn("one.jpg", text)
        self.assertIn("逐张添加", text)

    def test_confirmation_token_remains_available_to_non_ui_hosts(self) -> None:
        result = _preview_result(self.plan)
        self.assertEqual("secret-token", result.structuredContent["confirmation_token"])
        self.assertEqual("secret-token", result.meta["email_plan"]["confirmation_token"])
        self.assertIn("Dear Rudy", result.content[0].text)
        self.assertEqual("Dear Rudy", result.structuredContent["preview"]["messages"][0]["body"])
        self.assertNotIn("path", result.structuredContent["preview"]["attachment"]["items"][0])

    def test_widget_supports_revision_and_two_step_send(self) -> None:
        self.assertIn("sample_email_revise", EMAIL_PREVIEW_HTML)
        self.assertIn("sample_email_get_preview", EMAIL_PREVIEW_HTML)
        self.assertIn("sample_email_send", EMAIL_PREVIEW_HTML)
        self.assertIn("重新编辑正文", EMAIL_PREVIEW_HTML)
        self.assertIn("再次确认并发送", EMAIL_PREVIEW_HTML)
        self.assertIn("邮件发送成功", EMAIL_PREVIEW_HTML)
        self.assertIn("structuredContent?.preview", EMAIL_PREVIEW_HTML)


if __name__ == "__main__":
    unittest.main()
