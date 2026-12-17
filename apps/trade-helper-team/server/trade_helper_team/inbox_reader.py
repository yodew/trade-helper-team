"""Parse received MIME messages as inert text and opaque attachments."""

from dataclasses import dataclass
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from uuid import UUID, uuid4

from .inbox_layout import layout
from .resource_storage import resource_path


@dataclass(frozen=True, slots=True)
class InboxAttachment:
    """Metadata and bytes for an opaque incoming attachment."""

    id: UUID
    name: str
    data: bytes


@dataclass(frozen=True, slots=True)
class ParsedMessage:
    """Body and headers ready for private storage."""

    sender: str
    sender_name: str
    subject: str
    body: str
    message_id: str
    received_at: datetime
    attachments: tuple[InboxAttachment, ...]
    formatted_body: str = ""


def decode_text(part: EmailMessage | None) -> str:
    if part is None:
        return ""
    try:
        content = part.get_content()
    except (LookupError, UnicodeError):
        content = (part.get_payload(decode=True) or b"").decode(
            "utf-8", errors="replace"
        )
    return content.replace("\x00", "").strip() if isinstance(content, str) else ""


def parse_message(raw: bytes) -> ParsedMessage:
    """Decode headers and text without enabling HTML or remote images."""
    message = BytesParser(policy=policy.default).parsebytes(raw)
    sender_name, sender = parseaddr(str(message.get("From", "")))
    plain = decode_text(message.get_body(preferencelist=("plain",)))
    html = decode_text(message.get_body(preferencelist=("html",)))
    extracted, formatted = layout(html) if html else ("", "")
    body = plain or extracted
    try:
        date = parsedate_to_datetime(str(message.get("Date", "")))
        received = (
            date.astimezone(UTC)
            if date.tzinfo is not None
            else date.replace(tzinfo=UTC)
        )
    except (TypeError, ValueError, OverflowError):
        received = datetime.now(UTC)
    attachments = []
    for attachment in message.iter_attachments():
        data = attachment.get_payload(decode=True)
        if not data:
            continue
        name = Path(attachment.get_filename() or "attachment").name
        safe_name = (
            "".join(ch for ch in name if ch.isprintable()).replace("\\", "_")[:200]
            or "attachment"
        )
        attachments.append(InboxAttachment(uuid4(), safe_name, data))
    return ParsedMessage(
        sender[:254],
        sender_name[:150],
        str(message.get("Subject", ""))[:255],
        body.strip()[:60000],
        str(message.get("Message-ID", ""))[:998].replace("\r", "").replace("\n", ""),
        received,
        tuple(attachments),
        formatted,
    )


def store_incoming_attachment(item: InboxAttachment) -> None:
    """Store private attachment bytes under an application-generated ID."""
    path = resource_path(item.id)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(item.data)
