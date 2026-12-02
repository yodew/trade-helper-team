"""Verify reply context cannot introduce active incoming content."""

from unittest.mock import Mock
from uuid import uuid4

import pytest

from trade_helper_team import inbox_sync
from trade_helper_team.inbox_reader import parse_message


def test_html_message_is_plain_text() -> None:
    message = parse_message(
        b"From: Buyer <buyer@example.com>\r\n"
        b"Subject: Samples\r\n"
        b"Message-ID: <buy@example.com>\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n\r\n"
        b"<head><style>.hidden{display:block}</style></head>"
        b"<p>Please send samples</p><script>steal()</script>"
        b'<img src="https://example.com/tracking">'
    )
    assert message.body == "Please send samples"
    assert message.sender == "buyer@example.com"
    assert message.message_id == "<buy@example.com>"


@pytest.mark.parametrize("requires_identity", [True, False])
def test_sync_opens_inbox_with_or_without_imap_id(
    monkeypatch: pytest.MonkeyPatch, requires_identity: bool
) -> None:
    mailbox = inbox_sync.IncomingMailbox(
        account_id=uuid4(),
        address="user@example.com",
        imap_host="imap.example.com",
        username="user@example.com",
        encrypted_password=b"test",
        version=1,
    )
    server = Mock()
    server.capabilities = ("IMAP4REV1", "ID") if requires_identity else ("IMAP4REV1",)
    server.response.side_effect = lambda name: (name, [b"1"])
    server.uid.return_value = ("OK", [b""])

    def select(folder: str, *, readonly: bool) -> tuple[str, list[bytes]]:
        assert folder == "INBOX" and readonly
        if requires_identity != server.xatom.called:
            return "NO", [b"Mailbox access denied"]
        return "OK", [b"0"]

    server.select.side_effect = select
    transport = Mock()
    transport.return_value.__enter__ = Mock(return_value=server)
    transport.return_value.__exit__ = Mock(return_value=False)
    recorded = Mock()
    monkeypatch.setattr(inbox_sync.imaplib, "IMAP4_SSL", transport)
    monkeypatch.setattr(inbox_sync, "open_password", lambda *_: "test-password")
    monkeypatch.setattr(inbox_sync, "current_position", lambda *_: 0)
    monkeypatch.setattr(inbox_sync, "record", recorded)

    inbox_sync.sync(mailbox)

    recorded.assert_called_once_with(mailbox, 1, 0, None)
