"""Create, confirm, inspect and cancel outgoing mail snapshots."""

import json
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .accounts import CsrfHeader, SessionCookie
from .customer_models import normalize_tag
from .database import database
from .delivery_rules import ATTEMPTS, WAIT_REASON, contact_is_stopped
from .inbox_preview import resource_preview
from .resource_storage import resource_path
from .mail_models import AttachmentSnapshot, Batch, BatchSummary, DeliveryStatus, MailPreviewInput
from .mailboxes import mail_employee
from .mail_worker import Result, finish_delivery

router = APIRouter(prefix="/api/v1/mail")


class RescheduleInput(BaseModel):
    """Explicit timing for a new confirmation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scheduled_at: AwareDatetime | None = None
    time_zone: str = "UTC"


def get_batch(
    connection: Connection, account_id: UUID, batch_id: UUID, *, lock: bool = False
) -> Batch:
    """Load an outgoing batch only for its owner."""
    row = (
        connection.execute(
            text(f"""
            SELECT id,sender,sender_name,scheduled_at,time_zone,confirmed_at FROM mail_batches
            WHERE id=:id AND account_id=:actor {"FOR UPDATE" if lock else ""}
        """),
            {"id": batch_id, "actor": account_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Mail batch not found")
    deliveries = (
        connection.execute(
            text(f"""
            SELECT d.id,recipient,subject,body,attachments,d.status,
                CASE WHEN d.status='queued' AND b.scheduled_at<=now()
                    THEN COALESCE(d.reason,({WAIT_REASON})) ELSE d.reason END AS reason,
                CASE WHEN r.delivery_id IS NOT NULL THEN jsonb_build_object(
                    'actor',a.display_name,'accepted',r.accepted,'evidence',r.evidence,'created_at',r.created_at
                ) END AS reconciliation FROM mail_deliveries d
                LEFT JOIN mail_reconciliations r ON r.delivery_id=d.id
                LEFT JOIN accounts a ON a.id=r.actor_id
                JOIN mail_batches b ON b.id=d.batch_id LEFT JOIN mailboxes m ON m.account_id=b.account_id
                {ATTEMPTS}
            WHERE d.batch_id=:id ORDER BY recipient
        """),
            {"id": batch_id},
        )
        .mappings()
        .all()
    )
    return Batch.model_validate(dict(row) | {"deliveries": deliveries})


def attachments_for(
    connection: Connection,
    account_id: UUID,
    resources: tuple[UUID, ...],
) -> list[AttachmentSnapshot]:
    """Snapshot authorized resource versions and enforce the batch size limit."""
    selected = []
    for resource_id in dict.fromkeys(resources):
        row = (
            connection.execute(
                text("""
                SELECT id,name,media_type,size_bytes,sha256 FROM resources
                WHERE id=:id AND NOT archived AND (visibility='public' OR owner_id=:actor)
            """),
                {"id": resource_id, "actor": account_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise HTTPException(404, "Attachment not found")
        selected.append(AttachmentSnapshot.model_validate(row))
    if sum(item.size_bytes for item in selected) > 15 * 1024 * 1024:
        raise HTTPException(413, "Selected attachments exceed 15 MiB")
    return selected


@router.post("/previews", status_code=201)
def create_preview(
    fields: MailPreviewInput,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Batch:
    """Prepare each authorized recipient's immutable message before confirmation."""
    try:
        ZoneInfo(fields.time_zone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Unknown time zone") from None
    now = datetime.now(UTC)
    if not fields.recipients or not fields.subject or not fields.body:
        raise HTTPException(422, "Recipients, subject and body are required")
    if fields.scheduled_at is not None and fields.scheduled_at <= now:
        raise HTTPException(422, "Scheduled time must be in the future")
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        mailbox = (
            connection.execute(
                text(
                    "SELECT address,display_name,version,signature FROM mailboxes WHERE account_id=:id"
                ),
                {"id": actor.id},
            )
            .mappings()
            .one_or_none()
        )
        if mailbox is None:
            raise HTTPException(422, "Configure a mailbox first")
        if fields.draft_id is not None:
            draft = connection.execute(
                text("""
                    SELECT content FROM mail_drafts WHERE id=:id AND account_id=:actor AND version=:version FOR UPDATE
                """),
                {
                    "id": fields.draft_id,
                    "actor": actor.id,
                    "version": fields.draft_version,
                },
            ).scalar_one_or_none()
            composition = fields.model_dump(
                mode="json", exclude={"draft_id", "draft_version"}
            )
            if draft is None or draft != composition:
                raise HTTPException(409, "Draft content or version has changed")
            existing = connection.execute(
                text(
                    "SELECT id FROM mail_batches WHERE draft_id=:id AND draft_version=:version"
                ),
                {"id": fields.draft_id, "version": fields.draft_version},
            ).scalar_one_or_none()
            if existing is not None:
                return get_batch(connection, actor.id, existing)
        packed = json.dumps(
            [
                a.model_dump(mode="json")
                for a in attachments_for(connection, actor.id, fields.attachments)
            ]
        )
        batch_id = uuid4()
        connection.execute(
            text("""
                INSERT INTO mail_batches(id,account_id,mailbox_version,sender,sender_name,scheduled_at,time_zone,expires_at,draft_id,draft_version)
                VALUES(:id,:actor,:version,:address,:name,:scheduled,:tz,:expires,:draft_id,:draft_version)
            """),
            {
                "id": batch_id,
                "actor": actor.id,
                "version": mailbox["version"],
                "address": mailbox["address"],
                "name": mailbox["display_name"],
                "scheduled": fields.scheduled_at or now,
                "tz": fields.time_zone,
                "expires": now + timedelta(minutes=15),
                "draft_id": fields.draft_id,
                "draft_version": fields.draft_version,
            },
        )
        in_reply_to = None
        if fields.reply_to is not None:
            if len(fields.recipients) != 1:
                raise HTTPException(422, "A reply requires one recipient")
            original = (
                connection.execute(
                    text(
                        "SELECT sender,message_id FROM inbox_messages WHERE id=:id AND account_id=:actor"
                    ),
                    {"id": fields.reply_to, "actor": actor.id},
                )
                .mappings()
                .one_or_none()
            )
            if (
                original is None
                or str(fields.recipients[0].email).casefold()
                != original["sender"].casefold()
            ):
                raise HTTPException(
                    422, "Reply recipient must match the original sender"
                )
            in_reply_to = original["message_id"] or None
        addresses: set[str] = set()
        for recipient in fields.recipients:
            email = str(recipient.email)
            key = email.casefold()
            if key in addresses:
                raise HTTPException(422, "Duplicate recipient")
            addresses.add(key)
            contact = (
                connection.execute(
                    text("""
                    SELECT c.company,p.name FROM customers AS c JOIN customer_contacts AS p ON c.id=p.customer_id
                    WHERE c.id=:id AND c.owner_id=:actor AND lower(p.email)=lower(:email)
                    ORDER BY p.ordinal LIMIT 1
                """),
                    {"id": recipient.customer_id, "actor": actor.id, "email": email},
                )
                .mappings()
                .one_or_none()
            )
            if contact is None:
                raise HTTPException(422, "A recipient address is unavailable")
            subject = fields.subject.replace("{{company}}", contact["company"]).replace(
                "{{contact}}", contact["name"]
            )
            body = fields.body.replace("{{company}}", contact["company"]).replace(
                "{{contact}}", contact["name"]
            )
            if mailbox["signature"]:
                body = f"{body}\n\n{mailbox['signature']}"
            if (
                len(subject) > 255
                or "\r" in subject
                or "\n" in subject
                or len(body) > 50000
            ):
                raise HTTPException(422, "Personalized message is invalid")
            stopped = contact_is_stopped(connection, email)
            connection.execute(
                text("""
                    INSERT INTO mail_deliveries(id,batch_id,customer_id,recipient,subject,body,attachments,status,in_reply_to,is_reply,reason)
                    VALUES(:id,:batch,:customer,:recipient,:subject,:body,CAST(:attachments AS jsonb),:status,:reply,:is_reply,:reason)
                """),
                {
                    "id": uuid4(),
                    "batch": batch_id,
                    "customer": recipient.customer_id,
                    "recipient": email,
                    "status": "cancelled" if stopped else "preview",
                    "reason": "contact_stopped" if stopped else None,
                    "subject": subject,
                    "body": body,
                    "attachments": packed,
                    "reply": in_reply_to,
                    "is_reply": fields.reply_to is not None,
                },
            )
        return get_batch(connection, actor.id, batch_id)


@router.post("/previews/{batch_id}/confirm")
def confirm(
    batch_id: UUID,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Batch:
    """Queue the selected preview once and return the existing result on retry."""
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        batch = get_batch(connection, actor.id, batch_id, lock=True)
        if batch.confirmed_at is not None:
            return batch
        connection.execute(text("""
            UPDATE mail_deliveries d SET status='cancelled',reason='contact_stopped',finished_at=now()
            FROM mail_contact_preferences p WHERE d.batch_id=:id AND d.status='preview'
               AND p.address_key=lower(d.recipient) AND p.stopped
        """), {"id": batch_id})
        remaining = connection.execute(text("""
            SELECT 1 FROM mail_deliveries WHERE batch_id=:id AND status='preview' LIMIT 1
        """), {"id": batch_id}).scalar_one_or_none()
        if remaining is None:
            raise HTTPException(409, "No recipients available for delivery")
        connection.execute(
            text("""
                SELECT id FROM mail_drafts WHERE id=(SELECT draft_id FROM mail_batches WHERE id=:id) FOR UPDATE
            """),
            {"id": batch_id},
        )
        source = (
            connection.execute(
                text("""
                SELECT d.id,d.status,b.source_status
                FROM mail_batches AS b JOIN mail_deliveries AS d ON d.id=b.source_delivery_id
                WHERE b.id=:id FOR UPDATE OF d
            """),
                {"id": batch_id},
            )
            .mappings()
            .one_or_none()
        )
        if source is not None:
            used = connection.execute(
                text("""
                    SELECT 1 FROM mail_batches WHERE source_delivery_id=:id AND confirmed_at IS NOT NULL
                """),
                {"id": source["id"]},
            ).scalar_one_or_none()
            if used is not None or source["status"] != source["source_status"]:
                raise HTTPException(409, "Original delivery has changed")
        accepted = connection.execute(
            text("""
                UPDATE mail_batches AS b SET confirmed_at=now()
                FROM mailboxes AS m WHERE b.id=:id AND b.account_id=m.account_id
                    AND b.expires_at > clock_timestamp() AND b.mailbox_version=m.version
                    AND (b.draft_id IS NULL OR EXISTS (
                        SELECT 1 FROM mail_drafts AS d WHERE d.id=b.draft_id AND d.version=b.draft_version
                    ))
                RETURNING b.id
            """),
            {"id": batch_id},
        ).scalar_one_or_none()
        if accepted is None:
            raise HTTPException(
                409, "Mail preview has expired or mailbox configuration changed"
            )
        if source is not None and source["status"] in {"queued", "frozen"}:
            connection.execute(
                text(
                    "UPDATE mail_deliveries SET status='cancelled',reason='rescheduled',finished_at=now() WHERE id=:id"
                ),
                {"id": source["id"]},
            )
        connection.execute(
            text(
                "UPDATE mail_deliveries SET status='queued' WHERE batch_id=:id AND status='preview'"
            ),
            {"id": batch_id},
        )
        return get_batch(connection, actor.id, batch_id)


class TaggedRecipient(BaseModel):
    customer_id: UUID
    company: str
    name: str
    email: str


class TaggedRecipients(BaseModel):
    customers: int
    missing: int
    available: int
    duplicates: int
    items: list[TaggedRecipient]


@router.get("/tagged-recipients")
def tagged_recipients(tag: Annotated[str, Query(min_length=1, max_length=40)],
                      offset: Annotated[int, Query(ge=0)] = 0,
                      session: SessionCookie = None) -> TaggedRecipients:
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        row = connection.execute(text("""
            WITH matched AS (
                SELECT c.id,c.company FROM customers c JOIN customer_tags t ON t.customer_id=c.id
                WHERE c.owner_id=:actor AND t.tag_key=:tag
            ), contacts AS (
                SELECT m.id AS customer_id,m.company,p.name,p.email,p.ordinal,lower(p.email) AS address
                FROM matched m JOIN customer_contacts p ON p.customer_id=m.id WHERE p.email<>''
            ), unique_contacts AS (
                SELECT DISTINCT ON (address) customer_id,company,name,email,address
                FROM contacts ORDER BY address,company,customer_id,ordinal
            ), page AS (
                SELECT customer_id,company,name,email FROM unique_contacts
                ORDER BY address LIMIT 25 OFFSET :offset
            )
            SELECT (SELECT count(*) FROM matched) AS customers,
                (SELECT count(*) FROM matched m WHERE NOT EXISTS
                    (SELECT 1 FROM contacts p WHERE p.customer_id=m.id)) AS missing,
                (SELECT count(*) FROM unique_contacts) AS available,
                (SELECT count(*) FROM contacts)-(SELECT count(*) FROM unique_contacts) AS duplicates,
                COALESCE((SELECT jsonb_agg(to_jsonb(page) ORDER BY lower(email)) FROM page),'[]') AS items
        """), {"actor": actor.id, "tag": normalize_tag(tag).casefold(), "offset": offset}).mappings().one()
        return TaggedRecipients.model_validate(row)


class ReconcileInput(BaseModel):
    accepted: bool
    evidence: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


@router.post("/deliveries/{delivery_id}/reconcile", status_code=204)
def reconcile(delivery_id: UUID, fields: ReconcileInput, session: SessionCookie = None,
              csrf: CsrfHeader = None) -> None:
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        params = {"id": delivery_id, "actor": actor.id, **fields.model_dump()}
        state = connection.execute(text("""
            SELECT d.status FROM mail_deliveries d JOIN mail_batches b ON b.id=d.batch_id
            WHERE d.id=:id AND b.account_id=:actor FOR UPDATE OF d
        """), params).scalar_one_or_none()
        if state is None:
            raise HTTPException(404, "Delivery not found")
        if state != "uncertain":
            if connection.execute(text("""
                SELECT 1 FROM mail_reconciliations WHERE delivery_id=:id AND actor_id=:actor
                    AND accepted=:accepted AND evidence=:evidence
            """), params).scalar_one_or_none():
                return
            raise HTTPException(409, "Delivery is no longer uncertain")
        connection.execute(text("""
            INSERT INTO mail_reconciliations(delivery_id,actor_id,accepted,evidence)
            VALUES (:id,:actor,:accepted,:evidence)
        """), params)
        finish_delivery(connection, delivery_id, Result("sent" if fields.accepted else "failed", "provider_verified"),
                        previous="uncertain")


@router.get("/deliveries/{delivery_id}/attachments/{attachment_id}/preview")
def preview_delivery_file(
    delivery_id: UUID,
    attachment_id: UUID,
    page: Annotated[int, Query(ge=1)] = 1,
    thumbnail: bool = False,
    session: SessionCookie = None,
) -> Response:
    """Only the sender may preview an immutable attachment in this delivery."""
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        snapshot = connection.execute(
            text("""
                SELECT item
                FROM mail_deliveries d JOIN mail_batches b ON b.id=d.batch_id
                CROSS JOIN LATERAL jsonb_array_elements(d.attachments) item
                WHERE d.id=:delivery AND b.account_id=:actor AND item->>'id'=:file
            """),
            {"delivery": delivery_id, "actor": actor.id, "file": str(attachment_id)},
        ).scalar_one_or_none()
    path = resource_path(attachment_id)
    if snapshot is None or not path.is_file():
        raise HTTPException(404, "Attachment not found")
    item = AttachmentSnapshot.model_validate(snapshot)
    return resource_preview(path, item.media_type, page, thumbnail, expected_sha256=item.sha256)


@router.get("/batches")
def list_batches(
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    session: SessionCookie = None,
    recipient: Annotated[str, Query(max_length=254)] = "",
    status: DeliveryStatus | None = None,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[BatchSummary]:
    """Summarize confirmed outgoing batches."""
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        rows = connection.execute(
            text("""
                SELECT b.id,b.sender,b.scheduled_at,b.time_zone,b.confirmed_at,count(d.id) AS count,
                    array_agg(d.recipient ORDER BY d.recipient,d.id) AS recipients
                FROM mail_batches AS b JOIN mail_deliveries AS d ON d.batch_id=b.id
                WHERE b.account_id=:actor AND b.confirmed_at IS NOT NULL
                    AND (CAST(:start AS timestamptz) IS NULL OR b.scheduled_at>=:start)
                    AND (CAST(:end AS timestamptz) IS NULL OR b.scheduled_at<:end)
                    AND EXISTS (SELECT 1 FROM mail_deliveries x WHERE x.batch_id=b.id
                        AND strpos(lower(x.recipient),lower(:recipient))>0 AND (:status='' OR x.status=:status))
                GROUP BY b.id
                ORDER BY b.confirmed_at DESC,b.id LIMIT :limit OFFSET :offset
            """),
            {"actor": actor.id, "limit": limit, "offset": offset, "start": start, "end": end, "recipient": recipient, "status": status or ""},
        ).mappings()
        return [BatchSummary.model_validate(row) for row in rows]


@router.get("/batches/{batch_id}")
def batch_detail(batch_id: UUID, session: SessionCookie = None) -> Batch:
    """Read recipient-specific delivery outcomes."""
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        return get_batch(connection, actor.id, batch_id)


@router.post("/batches/{batch_id}/cancel")
def cancel_batch(
    batch_id: UUID,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Batch:
    """Cancel only deliveries that the worker has not started."""
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        batch = get_batch(connection, actor.id, batch_id, lock=True)
        connection.execute(
            text("""
                UPDATE mail_deliveries SET status='cancelled',finished_at=now()
                WHERE batch_id=:id AND status IN ('preview','queued','frozen')
            """),
            {"id": batch_id},
        )
        if batch.confirmed_at is None:
            connection.execute(
                text("UPDATE mail_batches SET expires_at=now() WHERE id=:id"),
                {"id": batch_id},
            )
        return get_batch(connection, actor.id, batch_id)


@router.post("/deliveries/{delivery_id}/reschedule-preview", status_code=201)
def reschedule(
    delivery_id: UUID,
    fields: RescheduleInput,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Batch:
    """Prepare a fresh preview for a queued, frozen or definitively failed delivery."""
    try:
        if len(fields.time_zone) > 80:
            raise ValueError()
        ZoneInfo(fields.time_zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(422, "Unknown time zone") from None
    now = datetime.now(UTC)
    if fields.scheduled_at is not None and fields.scheduled_at <= now:
        raise HTTPException(422, "Scheduled time must be in the future")
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        row = (
            connection.execute(
                text("""
                SELECT d.id,d.status,d.recipient FROM mail_deliveries AS d JOIN mail_batches AS b ON b.id=d.batch_id
                WHERE d.id=:id AND b.account_id=:actor
                    AND d.status IN ('queued','failed','frozen') FOR UPDATE OF d
            """),
                {"id": delivery_id, "actor": actor.id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise HTTPException(404, "Delivery unavailable for rescheduling")
        if contact_is_stopped(connection, row["recipient"]):
            raise HTTPException(409, "Contact has opted out")
        batch_id = uuid4()
        inserted = connection.execute(
            text("""
                INSERT INTO mail_batches(id,account_id,mailbox_version,sender,sender_name,scheduled_at,
                    time_zone,expires_at,source_delivery_id,source_status)
                SELECT :id,m.account_id,m.version,m.address,m.display_name,:scheduled,:tz,:expires,:source,:status
                FROM mailboxes AS m WHERE m.account_id=:actor RETURNING id
            """),
            {
                "id": batch_id,
                "scheduled": fields.scheduled_at or now,
                "tz": fields.time_zone,
                "expires": now + timedelta(minutes=15),
                "source": delivery_id,
                "status": row["status"],
                "actor": actor.id,
            },
        ).scalar_one_or_none()
        if inserted is None:
            raise HTTPException(422, "Configure a mailbox first")
        connection.execute(
            text("""
                INSERT INTO mail_deliveries(id,batch_id,customer_id,recipient,subject,body,attachments,status,in_reply_to,is_reply)
                SELECT :id,:batch,customer_id,recipient,subject,body,attachments,'preview',in_reply_to,is_reply
                FROM mail_deliveries WHERE id=:source
            """),
            {"id": uuid4(), "batch": batch_id, "source": delivery_id},
        )
        return get_batch(connection, actor.id, batch_id)


@router.post("/deliveries/{delivery_id}/cancel", status_code=204)
def cancel_delivery(
    delivery_id: UUID, session: SessionCookie = None, csrf: CsrfHeader = None
) -> None:
    """Cancel an owned, unstarted delivery without affecting its siblings."""
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        updated = connection.execute(
            text("""
                UPDATE mail_deliveries AS d SET status='cancelled',finished_at=now()
                FROM mail_batches AS b WHERE d.id=:id AND b.id=d.batch_id AND b.account_id=:actor
                    AND d.status IN ('queued','frozen','cancelled') RETURNING d.id
            """),
            {"id": delivery_id, "actor": actor.id},
        ).scalar_one_or_none()
        if updated is None:
            raise HTTPException(404, "Delivery is no longer cancellable")
