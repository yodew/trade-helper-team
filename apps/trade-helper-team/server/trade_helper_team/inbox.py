"""Employee-only inbox and attachment access."""

import imaplib
from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .accounts import CsrfHeader, SessionCookie
from .customer_models import Company, Contact, Customer, CustomerFields, Market
from .customers import insert_customer, owned_customer, store_contacts
from .database import database
from .delivery_rules import lock_contact_address
from .inbox_layout import LAYOUT_VERSION
from .inbox_preview import preview_response
from .inbox_sync import IncomingMailbox, fetch_one, select_mailbox
from .mail_connection import imap_transport
from .mail_crypto import open_password
from .mailboxes import mail_employee
from .resource_storage import resource_path

router = APIRouter(prefix="/api/v1/mail/inbox")


class IncomingAttachment(BaseModel):
    """Public metadata of one attachment in an authorized message."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    size_bytes: int


class IncomingSummary(BaseModel):
    """One inbox row."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    sender: str
    sender_name: str
    subject: str
    received_at: datetime


class IncomingDetail(IncomingSummary):
    """Original text, display layout, attachments and private customer matches."""

    body: str
    formatted_body: str | None
    layout_outdated: bool = False
    attachments: tuple[IncomingAttachment, ...]
    customers: tuple[UUID, ...]


class SyncState(BaseModel):
    """Last sync timestamps and a generic provider status."""

    model_config = ConfigDict(frozen=True)

    last_attempt: datetime
    last_success: datetime | None
    reason: str | None


def detail(
    connection: Connection, account_id: UUID, message_id: UUID
) -> IncomingDetail:
    """Read an owned message without exposing another mailbox."""
    row = (
        connection.execute(
            text("""
            SELECT id,sender,sender_name,subject,received_at,body,formatted_body,attachments FROM inbox_messages
            WHERE id=:id AND account_id=:actor
        """),
            {"id": message_id, "actor": account_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Message not found")
    customers = (
        connection.execute(
            text("""
            SELECT DISTINCT c.id FROM customers AS c JOIN customer_contacts AS p ON p.customer_id=c.id
            WHERE c.owner_id=:actor AND lower(p.email)=lower(:sender) AND p.email<>''
        """),
            {"actor": account_id, "sender": row["sender"]},
        )
        .scalars()
        .all()
    )
    outdated = bool(row["formatted_body"] and not row["formatted_body"].startswith(LAYOUT_VERSION))
    return IncomingDetail.model_validate(dict(row) | {"customers": customers, "layout_outdated": outdated})


@router.get("")
def list_messages(
    session: SessionCookie = None,
    search: Annotated[str, Query(max_length=200)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[IncomingSummary]:
    """Search and paginate inbox rows for the current employee."""
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        rows = connection.execute(
            text("""
                SELECT id,sender,sender_name,subject,received_at FROM inbox_messages WHERE account_id=:actor
                    AND (:search='' OR strpos(lower(sender),lower(:search))>0 OR strpos(lower(subject),lower(:search))>0)
                ORDER BY received_at DESC,id LIMIT 25 OFFSET :offset
            """),
            {"actor": actor.id, "search": search, "offset": offset},
        ).mappings()
        return [IncomingSummary.model_validate(row) for row in rows]


@router.get("/status")
def sync_status(session: SessionCookie = None) -> SyncState | None:
    """Expose a status without logging or returning credentials."""
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        row = (
            connection.execute(
                text(
                    "SELECT last_attempt,last_success,reason FROM inbox_sync WHERE account_id=:actor"
                ),
                {"actor": actor.id},
            )
            .mappings()
            .one_or_none()
        )
        return SyncState.model_validate(row) if row else None


@router.get("/{message_id}")
def message_detail(message_id: UUID, session: SessionCookie = None) -> IncomingDetail:
    """Show inert inbox content and matching owned customers."""
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        return detail(connection, actor.id, message_id)


@router.post("/{message_id}/layout")
def restore_layout(
    message_id: UUID, session: SessionCookie = None, csrf: CsrfHeader = None
) -> IncomingDetail:
    """Fetch only a legacy message's missing layout without moving the sync cursor."""
    with database().connect() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        original = detail(connection, actor.id, message_id)
        if original.formatted_body is not None and not original.layout_outdated:
            return original
        row = (
            connection.execute(
                text("""
            SELECT i.mailbox_key,i.uid_validity,i.uid,i.message_id,m.account_id,m.address,
                   m.imap_host,m.username,m.encrypted_password,m.version
            FROM inbox_messages i JOIN mailboxes m ON m.account_id=i.account_id
            WHERE i.account_id=:account AND i.id=:id
        """),
                {"account": actor.id, "id": message_id},
            )
            .mappings()
            .one_or_none()
        )
    if row is None:
        raise HTTPException(409, "Mailbox unavailable")
    mailbox = IncomingMailbox.model_validate(row)
    if row["mailbox_key"] != mailbox.key:
        raise HTTPException(409, "Mailbox changed")
    try:
        password = open_password(actor.id, mailbox.encrypted_password)
        with imap_transport(mailbox.imap_host) as server:
            server.login(mailbox.username, password)
            if select_mailbox(server) != row["uid_validity"]:
                raise HTTPException(409, "Mailbox changed")
            incoming, _ = fetch_one(server, row["uid"])
    except (InvalidTag, KeyError, OSError, ValueError, imaplib.IMAP4.error):
        raise HTTPException(502, "Original message unavailable") from None
    if (
        incoming is None
        or incoming.message_id != row["message_id"]
        or incoming.sender != original.sender
    ):
        raise HTTPException(409, "Original message changed")
    if original.formatted_body and not incoming.formatted_body:
        raise HTTPException(409, "Original layout unavailable")
    with database().begin() as connection:
        current = mail_employee(connection, session, csrf, write=True)
        updated = connection.execute(
            text("""
            UPDATE inbox_messages i SET formatted_body=:layout FROM mailboxes m
            WHERE i.id=:id AND i.account_id=:actor AND m.account_id=i.account_id
              AND m.version=:version AND i.mailbox_key=:key AND i.uid_validity=:validity
              AND i.uid=:uid AND i.formatted_body IS NOT DISTINCT FROM :old
        """),
            {
                "layout": incoming.formatted_body,
                "old": original.formatted_body,
                "id": message_id,
                "actor": current.id,
                "version": mailbox.version,
                "key": mailbox.key,
                "validity": row["uid_validity"],
                "uid": row["uid"],
            },
        )
        result = detail(connection, current.id, message_id)
        if not updated.rowcount and (result.formatted_body is None or result.layout_outdated):
            raise HTTPException(409, "Mailbox changed")
        return result


def owned_attachment(
    message_id: UUID, attachment_id: UUID, session: SessionCookie
) -> tuple[Path, IncomingAttachment]:
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        message = detail(connection, actor.id, message_id)
    item = next(
        (part for part in message.attachments if part.id == attachment_id), None
    )
    path = resource_path(attachment_id)
    if item is None or not path.is_file():
        raise HTTPException(404, "Attachment not found")
    return path, item


@router.get("/{message_id}/attachments/{attachment_id}/preview")
def preview_attachment(
    message_id: UUID,
    attachment_id: UUID,
    page: Annotated[int, Query(ge=1)] = 1,
    thumbnail: bool = False,
    session: SessionCookie = None,
) -> Response:
    path, item = owned_attachment(message_id, attachment_id, session)
    return preview_response(path, item.name, page, thumbnail)


@router.get("/{message_id}/attachments/{attachment_id}")
def download_attachment(
    message_id: UUID,
    attachment_id: UUID,
    session: SessionCookie = None,
) -> FileResponse:
    """Download an opaque inbox attachment only through its authorized message."""
    path, item = owned_attachment(message_id, attachment_id, session)
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=item.name,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


class NewCustomerFromMessage(BaseModel):
    """A company and market confirmed by the employee."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    company: Company
    market: Market


def sender_contact(message: IncomingDetail) -> Contact:
    try:
        contact = Contact(name=(message.sender_name or message.sender)[:150], email=message.sender)
    except ValidationError:
        raise HTTPException(422, "Sender address is invalid") from None
    if not contact.email:
        raise HTTPException(422, "Sender address is required")
    return contact


class LinkCustomerFromMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: UUID


@router.put("/{message_id}/customer")
def link_customer_from_inbox(message_id: UUID, fields: LinkCustomerFromMessage,
                             session: SessionCookie = None, csrf: CsrfHeader = None) -> IncomingDetail:
    """Associate a sender by adding them to a customer the employee owns."""
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        message = detail(connection, actor.id, message_id)
        customer = owned_customer(connection, fields.customer_id, actor, lock=True)
        contact = sender_contact(message)
        lock_contact_address(connection, contact.email)
        message = detail(connection, actor.id, message_id)
        if any(existing.email.lower() == contact.email.lower() for existing in customer.contacts):
            return detail(connection, actor.id, message_id)
        if message.customers:
            raise HTTPException(409, "Sender already matches an owned customer")
        if len(customer.contacts) >= 30:
            raise HTTPException(409, "Customer contact list is full")
        updated = CustomerFields(company=customer.company, market=customer.market,
                                 contacts=(*customer.contacts, contact))
        store_contacts(connection, customer.id, updated)
        connection.execute(text("UPDATE customers SET version=version+1 WHERE id=:id"), {"id": customer.id})
        return detail(connection, actor.id, message_id)


@router.post("/{message_id}/customer", status_code=201)
def create_from_inbox(
    message_id: UUID,
    fields: NewCustomerFromMessage,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Customer:
    """Create a new owned customer using the verified mailbox boundary."""
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        message = detail(connection, actor.id, message_id)
        contact = sender_contact(message)
        lock_contact_address(connection, contact.email)
        if detail(connection, actor.id, message_id).customers:
            raise HTTPException(409, "Sender already matches an owned customer")
        return insert_customer(
            connection,
            actor,
            CustomerFields(
                company=fields.company,
                market=fields.market,
                contacts=(contact,),
            ),
        )
