"""Validated mailbox, preview and delivery payloads."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
)

Host = Annotated[
    str,
    StringConstraints(
        max_length=253, pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9]$"
    ),
]
DeliveryStatus = Literal[
    "preview", "queued", "sending", "sent", "failed", "uncertain", "cancelled", "frozen"
]


MailSignature = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class MailboxConnection(BaseModel):
    """Connection fields that can safely be displayed to the owner."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    address: EmailStr
    display_name: Annotated[
        str, StringConstraints(max_length=150, pattern=r"^[^\r\n]*$")
    ]
    username: Annotated[str, StringConstraints(min_length=1, max_length=254)]
    smtp_host: Host
    smtp_port: Literal[465, 587]
    imap_host: Host


class MailboxFields(MailboxConnection):
    signature: MailSignature = ""


class MailboxUpdate(MailboxConnection):
    """Connection settings and an optional replacement password."""

    signature: MailSignature | None = None
    password: Annotated[str, StringConstraints(min_length=1, max_length=512)] | None = (
        None
    )


class DeliveryLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    send_interval_seconds: Annotated[int, Field(ge=0, le=3600)] = 0
    daily_send_limit: Annotated[int, Field(ge=1, le=10000)] | None = None


class Recipient(BaseModel):
    """One selected address from an owned customer."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    customer_id: UUID
    email: EmailStr


class MailComposition(BaseModel):
    """An editable outgoing composition, including incomplete drafts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    recipients: Annotated[tuple[Recipient, ...], Field(max_length=100)] = ()
    subject: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=255, pattern=r"^[^\r\n]*$"),
    ] = ""
    body: Annotated[str, StringConstraints(strip_whitespace=True, max_length=50000)] = (
        ""
    )
    attachments: Annotated[tuple[UUID, ...], Field(max_length=12)] = ()
    scheduled_at: AwareDatetime | None = None
    time_zone: Annotated[str, StringConstraints(min_length=1, max_length=80)] = "UTC"
    reply_to: UUID | None = None


class MailPreviewInput(MailComposition):
    """A composition ready to review, optionally tied to a saved revision."""

    draft_id: UUID | None = None
    draft_version: Annotated[int, Field(ge=1)] | None = None


class AttachmentSnapshot(BaseModel):
    """Immutable bytes and the metadata confirmed for one attachment."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    media_type: str
    size_bytes: int
    sha256: str


class Reconciliation(BaseModel):
    actor: str
    accepted: bool
    evidence: str
    created_at: AwareDatetime


class Delivery(BaseModel):
    """One immutable message and its current delivery status."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    recipient: EmailStr
    subject: str
    body: str
    attachments: tuple[AttachmentSnapshot, ...]
    status: DeliveryStatus
    reconciliation: Reconciliation | None = None
    reason: str | None


class Batch(BaseModel):
    """An owner-visible batch snapshot."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    sender: EmailStr
    sender_name: str
    scheduled_at: datetime
    time_zone: str
    confirmed_at: datetime | None
    deliveries: tuple[Delivery, ...]


class BatchSummary(BaseModel):
    """Batch metadata without message bodies."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    sender: EmailStr
    scheduled_at: datetime
    time_zone: str
    confirmed_at: datetime
    count: int
    recipients: tuple[EmailStr, ...]
