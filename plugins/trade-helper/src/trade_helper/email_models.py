"""Typed, immutable boundaries for confirmed email payloads and delivery output."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class FrozenEmailModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


class SMTPSettings(FrozenEmailModel):
    host: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    from_email: str = Field(min_length=1)
    from_name: str = ""
    reply_to: str = ""
    username: str = ""
    password: SecretStr = SecretStr("")
    use_ssl: bool = False
    use_tls: bool = True


class EmailRecipient(FrozenEmailModel):
    customer_id: int = Field(gt=0)
    email: str = Field(min_length=1)
    name: str | None = None
    company: str | None = None
    subject: str
    body: str


class EmailAttachment(FrozenEmailModel):
    path: Path
    name: str
    relative_path: str
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    content_type: str
    byte_count: int = Field(alias="bytes", ge=0)


class AttachmentSelection(FrozenEmailModel):
    items: tuple[EmailAttachment, ...]


class ConfirmedPayload(FrozenEmailModel):
    single_attempt: bool = False
    messages: tuple[EmailRecipient, ...] = Field(min_length=1)
    attachment: AttachmentSelection


class SendLimits(FrozenEmailModel):
    max_batch_recipients: int = Field(default=50, ge=1)
    max_attachment_files: int = Field(default=200, ge=1)
    max_attachment_bytes: int = Field(default=20 * 1024 * 1024, ge=1)
    send_delay_seconds: float = Field(default=1.0, ge=0, allow_inf_nan=False)
    record_send_events: bool = True
    business_timezone: str = "Asia/Shanghai"
    plan_expiry_hours: float = Field(default=24.0, gt=0, allow_inf_nan=False)


class StoredPlan(FrozenEmailModel):
    id: str
    plan_hash: str
    confirmation_hash: str
    status: str
    attachment_path: Path
    attachment_sha256: str
    payload_json: str
    expires_at: datetime


class DeliveryRow(FrozenEmailModel):
    id: int
    customer_id: int
    recipient_email: str
    status: str


@dataclass(frozen=True, slots=True)
class SendRequest:
    plan_id: str
    confirmation_token: str = field(repr=False)
    smtp_config_path: Path | None = None
    customer_db: Path | None = None


DeliveryStatus = Literal["sent", "failed", "unknown"]
PlanStatus = Literal["completed", "partial", "failed", "needs_review"]


class DeliveryResponse(TypedDict, total=False):
    customer_id: int
    status: DeliveryStatus
    message_id: str
    error: str


class SendResponse(TypedDict):
    plan_id: str
    status: PlanStatus
    counts: dict[str, int]
    deliveries: list[DeliveryResponse]
