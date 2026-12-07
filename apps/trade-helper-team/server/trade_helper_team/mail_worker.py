"""Conservatively deliver queued messages with SMTP."""

import hashlib
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage
from time import sleep
from typing import Literal
from uuid import UUID

from cryptography.exceptions import InvalidTag
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .database import database
from .delivery_rules import ATTEMPTS, WAIT_REASON, contact_is_stopped, lock_contact_address
from .mail_crypto import open_password
from .mail_models import AttachmentSnapshot
from .operations import heartbeat
from .resource_storage import resource_path

logger = logging.getLogger(__name__)
Outcomes = Literal["sent", "failed", "uncertain"]


class DeliveryJob(BaseModel):
    """Claimed queue record and the connection settings it may use."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    account_id: UUID
    sender: str
    sender_name: str
    recipient: str
    subject: str
    body: str
    in_reply_to: str | None
    attachments: tuple[AttachmentSnapshot, ...]
    smtp_host: str
    smtp_port: int
    username: str
    encrypted_password: bytes


@dataclass(frozen=True, slots=True)
class Result:
    """SMTP verdict and a safe status hint."""

    status: Outcomes
    reason: str | None = None


def claim(connection: Connection) -> DeliveryJob | None:
    """Claim one due delivery after checking current access and recipient."""
    paused = connection.execute(
        text("SELECT delivery_paused FROM operations_control WHERE id=1 FOR SHARE"),
    ).scalar_one()
    if paused:
        return None
    row = (
        connection.execute(
            text(f"""
            SELECT d.id,b.account_id,b.sender,b.sender_name,d.recipient,d.subject,d.body,d.attachments,d.in_reply_to,
                m.smtp_host,m.smtp_port,m.username,m.encrypted_password,
                a.is_active AND m.version=b.mailbox_version AND c.owner_id=b.account_id AND
                EXISTS (SELECT 1 FROM customer_contacts AS p
                    WHERE p.customer_id=d.customer_id AND lower(p.email)=lower(d.recipient)) AS valid
            FROM mail_deliveries AS d JOIN mail_batches AS b ON b.id=d.batch_id
            JOIN accounts AS a ON a.id=b.account_id JOIN customers AS c ON c.id=d.customer_id
            LEFT JOIN mailboxes AS m ON m.account_id=b.account_id
            LEFT JOIN mail_contact_preferences AS preference ON preference.address_key=lower(d.recipient)
            {ATTEMPTS}
            WHERE d.status='queued' AND b.confirmed_at IS NOT NULL AND b.scheduled_at<=now()
                AND (preference.stopped OR ({WAIT_REASON}) IS NULL)
            ORDER BY b.scheduled_at,d.id LIMIT 1 FOR UPDATE OF d,a,c SKIP LOCKED
        """),
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return None
    lock_contact_address(connection, row["recipient"])
    if contact_is_stopped(connection, row["recipient"]):
        connection.execute(text("""
            UPDATE mail_deliveries SET status='cancelled',reason='contact_stopped',finished_at=now() WHERE id=:id
        """), {"id": row["id"]})
        return None
    status = "sending" if row["valid"] else "frozen"
    connection.execute(
        text("""
            UPDATE mail_deliveries SET status=:status,reason=:reason,
                started_at=CASE WHEN CAST(:status AS varchar)='sending' THEN now() ELSE started_at END WHERE id=:id
        """),
        {
            "status": status,
            "id": row["id"],
            "reason": None if row["valid"] else "access_or_mailbox_changed",
        },
    )
    return DeliveryJob.model_validate(row) if row["valid"] else None


def build_message(job: DeliveryJob) -> EmailMessage:
    """Build the confirmed MIME message from immutable, verified bytes."""
    message = EmailMessage()
    message["From"] = Address(display_name=job.sender_name, addr_spec=job.sender)
    message["To"] = job.recipient
    message["Subject"] = job.subject
    message["Message-ID"] = f"<{job.id}@{job.sender.rsplit('@', 1)[1]}>"
    if job.in_reply_to:
        message["In-Reply-To"] = job.in_reply_to
        message["References"] = job.in_reply_to
    message.set_content(job.body)
    for item in job.attachments:
        with resource_path(item.id).open("rb") as stream:
            data = stream.read(item.size_bytes + 1)
        if (
            len(data) != item.size_bytes
            or hashlib.sha256(data).hexdigest() != item.sha256
        ):
            raise OSError("Attachment no longer matches the snapshot")
        maintype, subtype = item.media_type.split("/", 1)
        message.add_attachment(
            data, maintype=maintype, subtype=subtype, filename=item.name
        )
    return message


def deliver(job: DeliveryJob) -> Result:
    """Distinguish a known rejection from a disconnect after delivery begins."""
    try:
        message = build_message(job)
        password = open_password(job.account_id, job.encrypted_password)
    except (OSError, KeyError, InvalidTag, ValueError):
        return Result("failed", "message_or_key_unavailable")
    tls = ssl.create_default_context()
    started = False
    accepted = False
    try:
        transport = (
            smtplib.SMTP_SSL(job.smtp_host, job.smtp_port, timeout=15, context=tls)
            if job.smtp_port == 465
            else smtplib.SMTP(job.smtp_host, job.smtp_port, timeout=15)
        )
        with transport as smtp:
            if job.smtp_port == 587:
                smtp.starttls(context=tls)
            smtp.login(job.username, password)
            started = True
            smtp.send_message(message, from_addr=job.sender, to_addrs=[job.recipient])
            accepted = True
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPResponseException):
        if not accepted:
            return Result("failed", "smtp_rejected")
    except OSError:
        if not accepted:
            return (
                Result("uncertain", "smtp_connection_lost")
                if started
                else Result("failed", "connection_failed")
            )
    return Result("sent")


def finish_delivery(connection: Connection, job_id: UUID, result: Result, *,
                    previous: Literal["sending", "uncertain"] = "sending") -> None:
    """Record the transport verdict and corresponding customer activity together."""
    connection.execute(
        text("""
            WITH finished AS (
                UPDATE mail_deliveries SET status=:status,reason=:reason,finished_at=now()
                WHERE id=:id AND status=:previous
                RETURNING id,batch_id,customer_id,recipient,finished_at,status,is_reply
            )
            INSERT INTO customer_follow_ups(id,customer_id,actor_id,body,created_at,mail_delivery_id,event_type)
            SELECT gen_random_uuid(),d.customer_id,b.account_id,'已发送邮件至 ' || d.recipient,
                d.finished_at,d.id,
                CASE WHEN d.is_reply THEN 'email_reply_sent' ELSE 'email_sent' END
            FROM finished AS d JOIN mail_batches AS b ON b.id=d.batch_id
            WHERE d.status='sent'
            ON CONFLICT (mail_delivery_id) DO NOTHING
        """),
        {"id": job_id, "status": result.status, "reason": result.reason, "previous": previous},
    )


def run() -> None:
    """Run one worker per database and avoid replay of interrupted SMTP sends."""
    with database().connect() as controller:
        acquired = controller.execute(
            text("SELECT pg_try_advisory_lock(54017621)")
        ).scalar_one()
        controller.commit()
        if not acquired:
            logger.error("A mail worker already holds the database lock")
            return
        try:
            with controller.begin():
                controller.execute(
                    text("""
                    UPDATE mail_deliveries SET status='uncertain',reason='worker_interrupted',finished_at=now()
                    WHERE status='sending'
                """)
                )
            while True:
                with controller.begin():
                    heartbeat(controller, "smtp")
                    job = claim(controller)
                if job is None:
                    sleep(1)
                    continue
                result = deliver(job)
                with controller.begin():
                    finish_delivery(controller, job.id, result)
        finally:
            if not controller.invalidated:
                controller.rollback()
                controller.execute(text("SELECT pg_advisory_unlock(54017621)"))
                controller.commit()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
