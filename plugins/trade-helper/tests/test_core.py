from __future__ import annotations

import json
import os
import smtplib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trade_helper.attachments import AttachmentError, collect_sample_attachments
from trade_helper.config import config_path, ensure_workspace, load_config
from trade_helper.database import AmbiguousCustomerError, CustomerDatabase
from trade_helper.email_service import EmailPlanError, create_send_plan, get_send_plan, revise_send_plan, send_plan


class FakeSMTP:
    fail_on: int | None = None
    sent_count = 0
    last_message: object | None = None

    def __init__(self, **_: object) -> None:
        pass

    def __enter__(self) -> "FakeSMTP":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def starttls(self, **_: object) -> None:
        pass

    def login(self, *_: object) -> None:
        pass

    def send_message(self, message: object) -> None:
        type(self).sent_count += 1
        type(self).last_message = message
        if type(self).fail_on == type(self).sent_count:
            raise smtplib.SMTPRecipientsRefused({"buyer@example.test": (550, b"simulated recipient refusal")})


class TradeHelperTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {"TRADE_HELPER_HOME": self.temp.name}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        ensure_workspace()
        config = load_config()
        config["send_delay_seconds"] = 0
        config_path().write_text(json.dumps(config), encoding="utf-8")
        self.db = CustomerDatabase()
        self.db.initialize()

    def sample_dir(self) -> Path:
        path = Path(self.temp.name) / "samples"
        path.mkdir(exist_ok=True)
        (path / "sample.jpg").write_bytes(b"sample-image-content")
        return path

    def smtp_config(self) -> Path:
        path = Path(self.temp.name) / "smtp.json"
        path.write_text(
            json.dumps({
                "host": "smtp.example.test",
                "port": 25,
                "from_email": "sales@example.test",
                "use_tls": False,
                "use_ssl": False,
            }),
            encoding="utf-8",
        )
        return path

    def test_company_only_update_does_not_duplicate_unique_company(self) -> None:
        first = self.db.upsert({"company": "ABC Trading", "country": "USA"})
        second = self.db.upsert({"company": "ABC Trading", "city": "New York"})
        result = self.db.search({"company": "ABC Trading"})
        self.assertEqual(first["customer_id"], second["customer_id"])
        self.assertEqual(1, result["total"])
        self.assertEqual("New York", result["customers"][0]["city"])

    def test_company_only_update_rejects_ambiguous_contacts(self) -> None:
        self.db.upsert({"name": "John", "company": "ABC Trading", "email": "john@example.test"})
        self.db.upsert({"name": "Jane", "company": "ABC Trading", "email": "jane@example.test"})
        with self.assertRaises(AmbiguousCustomerError):
            self.db.upsert({"company": "ABC Trading", "city": "Boston"})

    def test_conflicting_strong_identifiers_are_rejected(self) -> None:
        self.db.upsert({"name": "John", "email": "john@example.test", "phone": "+1-111"})
        self.db.upsert({"name": "Jane", "email": "jane@example.test", "phone": "+1-222"})
        with self.assertRaises(AmbiguousCustomerError):
            self.db.upsert({"email": "john@example.test", "phone": "+1-222", "city": "Boston"})

    def test_sample_attachments_reject_symbolic_links(self) -> None:
        samples = self.sample_dir()
        outside = Path(self.temp.name) / "outside.jpg"
        outside.write_bytes(b"private")
        link = samples / "linked.jpg"
        try:
            link.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"symbolic links unavailable: {exc}")
        with self.assertRaises(AttachmentError):
            collect_sample_attachments(samples, Path(self.temp.name) / "out")

    def test_sample_images_are_attached_individually(self) -> None:
        customer = self.db.upsert({"name": "John Smith", "company": "ABC", "email": "john@example.test"})
        samples = self.sample_dir()
        (samples / "second.png").write_bytes(b"second-image-content")
        plan = create_send_plan(
            sample_dir=samples,
            subject_template="Samples for {company}",
            body_template="Hi {first_name}, please review the samples.",
            customer_ids=[customer["customer_id"]],
        )
        self.assertEqual(2, plan["attachment"]["file_count"])
        self.assertNotIn("archive_bytes", plan["attachment"])
        FakeSMTP.sent_count = 0
        FakeSMTP.fail_on = None
        with patch("trade_helper.email_service.smtplib.SMTP", FakeSMTP):
            send_plan(plan["plan_id"], plan["confirmation_token"], self.smtp_config())
        filenames = sorted(part.get_filename() for part in FakeSMTP.last_message.iter_attachments())
        self.assertEqual(["sample.jpg", "second.png"], filenames)

    def test_preview_rejects_missing_identity_placeholder(self) -> None:
        customer = self.db.upsert({"company": "ABC Trading", "email": "buyer@example.test"})
        with self.assertRaisesRegex(EmailPlanError, "missing template fields: first_name"):
            create_send_plan(
                sample_dir=self.sample_dir(),
                subject_template="Samples for {company}",
                body_template="Hi {first_name}, please review the samples.",
                customer_ids=[customer["customer_id"]],
            )

    def test_send_requires_exact_confirmation_token(self) -> None:
        customer = self.db.upsert({"name": "John Smith", "company": "ABC Trading", "email": "john@example.test"})
        plan = create_send_plan(
            sample_dir=self.sample_dir(),
            subject_template="Samples for {company}",
            body_template="Hi {first_name}, please review the samples.",
            customer_ids=[customer["customer_id"]],
        )
        with self.assertRaisesRegex(EmailPlanError, "Invalid confirmation token"):
            send_plan(plan["plan_id"], "wrong-token", self.smtp_config())

    def test_preview_can_be_reloaded_with_current_token(self) -> None:
        customer = self.db.upsert({"name": "John Smith", "company": "ABC", "email": "john@example.test"})
        plan = create_send_plan(
            sample_dir=self.sample_dir(), subject_template="Samples for {company}",
            body_template="Hi {first_name}, please review.", customer_ids=[customer["customer_id"]],
        )
        loaded = get_send_plan(plan["plan_id"], plan["confirmation_token"])
        self.assertEqual(plan["messages"], loaded["messages"])
        self.assertEqual(plan["attachment"], loaded["attachment"])
        with self.assertRaisesRegex(EmailPlanError, "Invalid confirmation token"):
            get_send_plan(plan["plan_id"], "wrong-token")

    def test_completed_plan_can_be_reloaded_for_card_restore(self) -> None:
        customer = self.db.upsert({"name": "John Smith", "company": "ABC", "email": "john@example.test"})
        plan = create_send_plan(
            sample_dir=self.sample_dir(), subject_template="Samples for {company}",
            body_template="Hi {first_name}, please review.", customer_ids=[customer["customer_id"]],
        )
        FakeSMTP.sent_count = 0
        FakeSMTP.fail_on = None
        with patch("trade_helper.email_service.smtplib.SMTP", FakeSMTP):
            send_plan(plan["plan_id"], plan["confirmation_token"], self.smtp_config())
        loaded = get_send_plan(plan["plan_id"], plan["confirmation_token"])
        self.assertEqual("completed", loaded["status"])
        self.assertEqual(1, loaded["counts"]["sent"])
        self.assertTrue(loaded["completed_at"])

    def test_revise_body_invalidates_old_token_and_preserves_attachments(self) -> None:
        customer = self.db.upsert({"name": "John Smith", "company": "ABC", "email": "john@example.test"})
        plan = create_send_plan(
            sample_dir=self.sample_dir(),
            subject_template="Samples for {company}",
            body_template="Hi {first_name}, original body.",
            customer_ids=[customer["customer_id"]],
        )
        revised = revise_send_plan(plan["plan_id"], body_template="Hi {first_name}, revised body.")
        self.assertEqual(plan["attachment"], revised["attachment"])
        self.assertEqual("Hi John, revised body.", revised["messages"][0]["body"])
        with self.assertRaisesRegex(EmailPlanError, "Invalid confirmation token"):
            send_plan(plan["plan_id"], plan["confirmation_token"], self.smtp_config())
        FakeSMTP.sent_count = 0
        FakeSMTP.fail_on = None
        with patch("trade_helper.email_service.smtplib.SMTP", FakeSMTP):
            result = send_plan(revised["plan_id"], revised["confirmation_token"], self.smtp_config())
        self.assertEqual("completed", result["status"])

    def test_custom_customer_database_is_used_for_send_plan_lookup(self) -> None:
        custom = CustomerDatabase(Path(self.temp.name) / "custom" / "customers.sqlite")
        customer = custom.upsert({"name": "John Smith", "company": "ABC", "email": "john@custom.test"})
        plan = create_send_plan(
            sample_dir=self.sample_dir(),
            subject_template="Samples for {company}",
            body_template="Hi {first_name}, please review the samples.",
            customer_ids=[customer["customer_id"]],
            customer_db=custom.path,
        )
        with self.assertRaisesRegex(EmailPlanError, "Send plan not found"):
            send_plan(plan["plan_id"], "wrong-token", self.smtp_config())
        with self.assertRaisesRegex(EmailPlanError, "Invalid confirmation token"):
            send_plan(plan["plan_id"], "wrong-token", self.smtp_config(), custom.path)

    def test_partial_delivery_is_recorded_and_retry_is_idempotent(self) -> None:
        first = self.db.upsert({"name": "John Smith", "company": "ABC", "email": "john@example.test"})
        second = self.db.upsert({"name": "Jane Doe", "company": "XYZ", "email": "jane@example.test"})
        plan = create_send_plan(
            sample_dir=self.sample_dir(),
            subject_template="Sample options for {company}",
            body_template="Hi {first_name}, please review these sample options.",
            customer_ids=[first["customer_id"], second["customer_id"]],
        )
        FakeSMTP.sent_count = 0
        FakeSMTP.fail_on = 2
        with patch("trade_helper.email_service.smtplib.SMTP", FakeSMTP):
            result = send_plan(plan["plan_id"], plan["confirmation_token"], self.smtp_config())
        self.assertEqual("partial", result["status"])
        self.assertEqual(1, result["counts"]["sent"])
        self.assertEqual(1, result["counts"]["failed"])

        FakeSMTP.sent_count = 0
        FakeSMTP.fail_on = None
        with patch("trade_helper.email_service.smtplib.SMTP", FakeSMTP):
            retry = send_plan(plan["plan_id"], plan["confirmation_token"], self.smtp_config())
        self.assertEqual("completed", retry["status"])
        self.assertEqual(1, FakeSMTP.sent_count)
        self.assertEqual(2, retry["counts"]["sent"])


if __name__ == "__main__":
    unittest.main()
