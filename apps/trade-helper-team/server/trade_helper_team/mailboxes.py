"""Mailbox configuration scoped to the signed-in employee."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .accounts import Account, CsrfHeader, SessionCookie, current_account
from .database import database
from .mail_connection import ConnectionCheck, Protocol, check_connection
from .mail_crypto import seal
from .mail_models import DeliveryLimits, MailboxFields, MailboxUpdate

router = APIRouter(prefix="/api/v1/mail")


def mail_employee(
    connection: Connection,
    session: str | None,
    csrf: str | None = None,
    *,
    write: bool = False,
) -> Account:
    """Restrict access to employees and their own mail settings."""
    actor = current_account(connection, session, csrf, write=write)
    if actor.role != "employee":
        raise HTTPException(403, "Employee required")
    return actor


@router.get("/mailbox")
def mailbox(session: SessionCookie = None) -> MailboxFields | None:
    """Show the employee's configuration without its password."""
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        fields = (
            connection.execute(
                text(
                    "SELECT address,display_name,username,smtp_host,smtp_port,imap_host,signature FROM mailboxes WHERE account_id=:id"
                ),
                {"id": actor.id},
            )
            .mappings()
            .one_or_none()
        )
    return MailboxFields.model_validate(fields) if fields else None


@router.put("/mailbox")
def update_mailbox(
    fields: MailboxUpdate, session: SessionCookie = None, csrf: CsrfHeader = None
) -> MailboxFields:
    """Update encrypted settings and invalidate snapshots for older configurations."""
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        old = (
            connection.execute(
                text(
                    "SELECT address,username,encrypted_password FROM mailboxes WHERE account_id=:id FOR UPDATE"
                ),
                {"id": actor.id},
            )
            .mappings()
            .one_or_none()
        )
        if fields.password is None and (
            old is None
            or old["address"] != fields.address
            or old["username"] != fields.username
        ):
            raise HTTPException(
                422, "A password is required for a new mailbox identity"
            )
        encrypted = (
            seal(actor.id, fields.password)
            if fields.password is not None
            else old["encrypted_password"]
        )
        saved = connection.execute(
            text("""
                INSERT INTO mailboxes(account_id,address,display_name,username,encrypted_password,smtp_host,smtp_port,imap_host,signature)
                VALUES(:id,:address,:display_name,:username,:encrypted,:smtp_host,:smtp_port,:imap_host,COALESCE(:signature,''))

                ON CONFLICT(account_id) DO UPDATE SET address=EXCLUDED.address,display_name=EXCLUDED.display_name,
                    username=EXCLUDED.username,encrypted_password=EXCLUDED.encrypted_password,
                    smtp_host=EXCLUDED.smtp_host,smtp_port=EXCLUDED.smtp_port,imap_host=EXCLUDED.imap_host,
                    signature=COALESCE(:signature,mailboxes.signature),
                    version=CASE WHEN
                        (mailboxes.address,mailboxes.display_name,mailboxes.username,mailboxes.encrypted_password,
                         mailboxes.smtp_host,mailboxes.smtp_port,mailboxes.imap_host)
                        IS DISTINCT FROM
                        (EXCLUDED.address,EXCLUDED.display_name,EXCLUDED.username,EXCLUDED.encrypted_password,
                         EXCLUDED.smtp_host,EXCLUDED.smtp_port,EXCLUDED.imap_host)
                    THEN mailboxes.version+1 ELSE mailboxes.version END
                RETURNING address,display_name,username,smtp_host,smtp_port,imap_host,signature
            """),
            fields.model_dump(exclude={"password"})
            | {"id": actor.id, "encrypted": encrypted},
        ).mappings().one()
    return MailboxFields.model_validate(saved)


@router.post("/mailbox/check/{protocol}")
def probe_mailbox(protocol: Protocol, session: SessionCookie = None,
                  csrf: CsrfHeader = None) -> ConnectionCheck:
    """Run the requested check using the employee's saved configuration."""
    with database().connect() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        row = connection.execute(text("""
            SELECT smtp_host,smtp_port,imap_host,username,encrypted_password
            FROM mailboxes WHERE account_id=:id
        """), {"id": actor.id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(422, "Configure a mailbox first")
    host = row["smtp_host"] if protocol == "smtp" else row["imap_host"]
    return check_connection(protocol, actor.id, host, row["smtp_port"], row["username"], row["encrypted_password"])


@router.get("/mailbox/limits")
def delivery_limits(session: SessionCookie = None) -> DeliveryLimits:
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        row = connection.execute(text("""
            SELECT send_interval_seconds,daily_send_limit FROM mailboxes WHERE account_id=:id
        """), {"id": actor.id}).mappings().one_or_none()
    return DeliveryLimits.model_validate(row) if row else DeliveryLimits()


@router.put("/mailbox/limits")
def update_delivery_limits(fields: DeliveryLimits, session: SessionCookie = None,
                           csrf: CsrfHeader = None) -> DeliveryLimits:
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        saved = connection.execute(text("""
            UPDATE mailboxes SET send_interval_seconds=:send_interval_seconds,
                daily_send_limit=:daily_send_limit WHERE account_id=:id RETURNING account_id
        """), fields.model_dump() | {"id": actor.id}).scalar_one_or_none()
        if saved is None:
            raise HTTPException(422, "Configure a mailbox first")
    return fields
