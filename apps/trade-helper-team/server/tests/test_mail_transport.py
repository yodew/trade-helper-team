"""Test the boundary after SMTP message acceptance can become uncertain."""

import smtplib
from email.message import EmailMessage
from uuid import uuid4

import pytest

from trade_helper_team import mail_worker
from trade_helper_team.mail_worker import DeliveryJob


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ("accepted", "sent"),
        ("reject", "failed"),
        ("lost_before_data", "failed"),
        ("lost_during_data", "uncertain"),
        ("lost_after_accept", "sent"),
    ],
)
def test_delivery_does_not_equate_disconnect_with_rejection(
    outcome: str,
    expected: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Once DATA starts, losing the socket cannot justify automatic retry."""

    class FakeSMTP:
        def __init__(self, host: str, port: int, *, timeout: int) -> None:
            assert (host, port, timeout) == ("smtp.example.com", 587, 15)

        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> None:
            if outcome == "lost_after_accept":
                raise smtplib.SMTPServerDisconnected()

        def starttls(self, *, context: object) -> None:
            assert context is not None

        def login(self, username: str, password: str) -> None:
            assert (username, password) == ("sender", "isolated-test")
            if outcome == "lost_before_data":
                raise smtplib.SMTPServerDisconnected()

        def send_message(
            self, message: EmailMessage, *, from_addr: str, to_addrs: list[str]
        ) -> None:
            assert from_addr == "sender@example.com"
            assert to_addrs == ["buyer@example.com"]
            assert message.get_content().strip() == "Sample details"
            if outcome == "reject":
                raise smtplib.SMTPDataError(550, b"Rejected")
            if outcome == "lost_during_data":
                raise smtplib.SMTPServerDisconnected()

    monkeypatch.setattr(mail_worker.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(
        mail_worker, "open_password", lambda _account, _ciphertext: "isolated-test"
    )
    job = DeliveryJob(
        id=uuid4(),
        account_id=uuid4(),
        sender="sender@example.com",
        sender_name="Samples",
        recipient="buyer@example.com",
        subject="Sample",
        body="Sample details",
        in_reply_to=None,
        attachments=(),
        smtp_host="smtp.example.com",
        smtp_port=587,
        username="sender",
        encrypted_password=b"opaque",
    )
    assert mail_worker.deliver(job).status == expected


def test_mailbox_probe_uses_authentication_and_read_only_folder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Probe attempts never issue SMTP DATA or download an IMAP message."""
    from unittest.mock import MagicMock

    from trade_helper_team import mail_connection

    smtp = MagicMock()
    imap = MagicMock()
    imap.select.return_value = ("OK", [b"1"])
    monkeypatch.setattr(mail_connection, "open_password", lambda *args: "fixture")
    monkeypatch.setattr(mail_connection.smtplib, "SMTP", lambda *args, **kwargs: smtp)
    monkeypatch.setattr(mail_connection.imaplib, "IMAP4_SSL", lambda *args, **kwargs: imap)
    smtp.__enter__.return_value = smtp
    imap.__enter__.return_value = imap

    credentials = (uuid4(), "mail.example.com", 587, "tester", b"fixture")
    assert mail_connection.check_connection("smtp", *credentials).ok
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("tester", "fixture")
    smtp.send_message.assert_not_called()
    smtp.sendmail.assert_not_called()
    assert mail_connection.check_connection("imap", *credentials).ok
    imap.select.assert_called_once_with("INBOX", readonly=True)
    imap.fetch.assert_not_called()
    imap.uid.assert_not_called()
    imap.login.side_effect = mail_connection.imaplib.IMAP4.error("private reply")
    failure = mail_connection.check_connection("imap", *credentials)
    assert failure.model_dump() == {"ok": False, "stage": "authentication"}
