"""Freeze the exact confirmed attachment bytes before any SMTP message is sent."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from email.message import EmailMessage
from email.headerregistry import Address
from email.errors import HeaderParseError
from email.utils import formataddr

from pydantic import JsonValue, TypeAdapter, ValidationError

from .attachments import AttachmentError, sha256_file
from .email_models import ConfirmedPayload, EmailRecipient, SendLimits, SMTPSettings, StoredPlan
from .email_values import EmailPlanError, canonical_json, hash_text


@dataclass(frozen=True, slots=True)
class FrozenAttachment:
    name: str
    content_type: str
    content: bytes


@dataclass(frozen=True, slots=True)
class PreparedBatch:
    recipients: tuple[EmailRecipient, ...]
    attachments: tuple[FrozenAttachment, ...]
    settings: SMTPSettings
    limits: SendLimits
    single_attempt: bool = False


def prepare_batch(plan: StoredPlan, limits: SendLimits, smtp: SMTPSettings) -> PreparedBatch:
    try:
        raw = TypeAdapter(JsonValue).validate_json(plan.payload_json)
        if hash_text(canonical_json(raw)) != plan.plan_hash:
            raise EmailPlanError("The saved preview has changed. Generate and confirm a new preview.")
        payload = ConfirmedPayload.model_validate(raw)
    except ValidationError:
        raise EmailPlanError("This historical preview cannot be sent safely. Preserve it and generate a new preview.") from None
    if len(payload.messages) > limits.max_batch_recipients or len(payload.attachment.items) > limits.max_attachment_files:
        raise EmailPlanError("The preview exceeds the configured recipient or attachment limit.")
    if len({item.customer_id for item in payload.messages}) != len(payload.messages):
        raise EmailPlanError("The preview contains duplicate recipients. Generate a new preview.")
    if not plan.attachment_path.is_file() or sha256_file(plan.attachment_path) != plan.attachment_sha256:
        raise AttachmentError("The previewed attachment manifest is missing or has changed.")
    attachments: list[FrozenAttachment] = []
    total = 0
    for item in payload.attachment.items:
        try:
            with item.path.open("rb") as stream:
                content = stream.read(limits.max_attachment_bytes - total + 1)
        except OSError:
            raise AttachmentError("A previewed image is unavailable. Generate a new preview.") from None
        total += len(content)
        if total > limits.max_attachment_bytes or len(content) != item.byte_count or hashlib.sha256(content).hexdigest() != item.sha256:
            raise AttachmentError("A previewed image has changed or exceeds the attachment limit. Generate a new preview.")
        media_type, separator, subtype = item.content_type.partition("/")
        if not separator or not media_type or not subtype:
            raise AttachmentError("A previewed image has an invalid media type.")
        attachments.append(FrozenAttachment(item.name, item.content_type, content))
    batch = PreparedBatch(payload.messages, tuple(attachments), smtp, limits, payload.single_attempt)
    for item in payload.messages:
        message_header(item, smtp, "<preflight@trade-helper.local>")
    return batch


def message_header(item: EmailRecipient, smtp: SMTPSettings, message_id: str) -> EmailMessage:
    try:
        recipient_address = Address(addr_spec=item.email)
        sender_address = Address(addr_spec=smtp.from_email)
        if not recipient_address.domain or not sender_address.domain:
            raise EmailPlanError("Sender and recipient must each contain one complete email address.")
        message = EmailMessage()
        message["From"] = formataddr((smtp.from_name, smtp.from_email))
        message["To"] = formataddr((item.name or item.company or item.email, item.email))
        message["Subject"] = item.subject
        message["Message-ID"] = message_id
        if smtp.reply_to:
            message["Reply-To"] = smtp.reply_to
        message.set_content(item.body)
    except (ValueError, TypeError, HeaderParseError):
        raise EmailPlanError("The preview contains an invalid email header. Generate a new preview.") from None
    return message


def build_message(item: EmailRecipient, batch: PreparedBatch, message_id: str) -> EmailMessage:
    message = message_header(item, batch.settings, message_id)
    for attachment in batch.attachments:
        maintype, _, subtype = attachment.content_type.partition("/")
        message.add_attachment(attachment.content, maintype=maintype, subtype=subtype, filename=attachment.name)
    return message
