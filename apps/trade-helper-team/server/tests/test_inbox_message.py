"""Verify reply context cannot introduce active incoming content."""

from unittest.mock import Mock
from uuid import uuid4

import pytest

from trade_helper_team import inbox_sync, mail_connection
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

    monkeypatch.setattr(mail_connection, "open_password", lambda *_: "test-password")
    result = mail_connection.check_connection(
        "imap",
        mailbox.account_id,
        mailbox.imap_host,
        993,
        mailbox.username,
        mailbox.encrypted_password,
    )
    assert result.ok and result.stage == "ready"
    server.uid.assert_not_called()
    assert server.xatom.called == requires_identity
    assert transport.call_args.kwargs["timeout"] == 15
    server.reset_mock()
    inbox_sync.sync(mailbox)

    recorded.assert_called_once_with(mailbox, 1, 0, None)


def test_multipart_layout_is_inert_and_plain_reply_preserved():
    from email.message import EmailMessage

    item = EmailMessage()
    item.set_content("Reply as plain text")
    item.add_alternative(
        '<html><head><style>bad</style></head><body onload="bad()">'
        '<div style="display:none">tracking</div><h2>Order</h2>'
        '<table width="900"><tr><th colspan="2">Fabric</th></tr>'
        "<tr><td>Blue</td><td>100m</td></tr></table>"
        '<img src="https://example.test/tracker"><script>alert(1)</script>'
        '<a href="javascript:bad()">link</a><svg onload="bad()"></svg>'
        '&lt;iframe src="external"&gt;</body></html>',
        subtype="html",
    )
    parsed = parse_message(item.as_bytes())
    assert parsed.body == "Reply as plain text"
    assert '<th colspan="2">Fabric</th>' in parsed.formatted_body
    assert "<td>Blue</td><td>100m</td>" in parsed.formatted_body
    assert "link" in parsed.formatted_body
    assert 'data-mail-src="https://example.test/tracker"' in parsed.formatted_body
    assert 'width="900"' in parsed.formatted_body
    for fragment in [
        '<img src=',
        "javascript:",
        "bad",
        "tracking",
        "<script",
        "<svg",
        "<iframe",
    ]:
        assert fragment not in parsed.formatted_body


def test_preview_rasterizes_image_and_pdf_and_rejects_fake_content(tmp_path):
    import subprocess
    from base64 import b64decode

    from PIL import Image

    from trade_helper_team.inbox_preview import preview

    from io import BytesIO

    path = tmp_path / "incoming"
    with (
        Image.new("RGB", (400, 320), "navy") as first,
        Image.new("RGB", (42, 35), "blue") as second,
    ):
        first.save(path, "PNG")
        png = preview(path, "test.PNG", 1)
        assert b64decode(png["jpeg"]).startswith(b"\xff\xd8")
        assert png["pages"] == 1
        with pytest.raises(ValueError, match="snapshot"):
            preview(path, "test.png", 1, thumbnail=True, expected_sha256="0" * 64)
        thumb = preview(path, "test.png", 1, thumbnail=True)
        with Image.open(BytesIO(b64decode(thumb["jpeg"]))) as image:
            assert image.size == (128, 102)
        first.save(path, "PDF", save_all=True, append_images=[second])
        pdf = preview(path, "test.pdf", 2)
        assert pdf["pages"] == 2
        thumb = preview(path, "test.pdf", 1, thumbnail=True)
        with Image.open(BytesIO(b64decode(thumb["jpeg"]))) as image:
            assert max(image.size) == 128
        with pytest.raises(ValueError):
            preview(path, "test.pdf", 2, thumbnail=True)
        assert b64decode(pdf["jpeg"]).startswith(b"\xff\xd8")
    path.write_bytes(b"<script>alert(1)</script>")
    assert preview(path, "readme.txt", 1)["text"] == "<script>alert(1)</script>"
    with pytest.raises(subprocess.CalledProcessError):
        preview(path, "fake.png", 1)
    with pytest.raises(ValueError):
        preview(path, "test.html", 1)


def test_mail_template_styles_and_inert_images():
    from trade_helper_team.inbox_layout import LAYOUT_VERSION, layout

    plain, markup = layout(
        '<head><style>.highlight { color:#843; font-weight:bold; }'
        'td{background-image:url(https://bad.invalid/);position:fixed}</style></head>'
        '<body bgcolor="#eee"><table cellspacing="0" cellpadding="4" align="center">'
        '<tr><td background="https://cdn.example.com/header?a=1&amp;b=2">'
        '<table><tr><td class="highlight" style="padding:4px 8px;line-height:22px;'
        'background:#fff; border:1px solid #ccc; behavior:bad()">'
        '<font color="#123456" size="3">Totals</font></td></tr></table></td></tr></table>'
        '<img src="//cdn.example.com/logo" onerror="bad()">'
        '<img src="http://127.0.0.1:8080/x"><img src="https://server.local/file">'
        '<img src="https://user:pass@example.com/file"><img src="javascript:bad()">'
        '<img src="data:image/svg+xml;base64,AAAA"></body>'
    )
    assert plain == "Totals"
    assert markup.startswith(LAYOUT_VERSION)
    assert '.highlight{color:#843;font-weight:bold}' in markup
    assert 'cellspacing="0" cellpadding="4" align="center"' in markup
    assert 'class="highlight"' in markup and 'bgcolor="#eee"' in markup
    assert 'padding:4px 8px;line-height:22px;background-color:#fff;border:1px solid #ccc' in markup
    assert '<font color="#123456" size="3">' in markup
    assert 'data-mail-bg="https://cdn.example.com/header?a=1&amp;b=2"' in markup
    assert 'data-mail-src="https://cdn.example.com/logo"' in markup
    assert markup.count("<img") == 1
    for forbidden in ("url(", "bad", "onerror", "fixed", " src=", " background="):
        assert forbidden not in markup
