"""Mailbox configuration scoped to the signed-in employee."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .accounts import Account, CsrfHeader, SessionCookie, current_account
from .database import database
from .mail_crypto import seal
from .mail_models import MailboxFields, MailboxUpdate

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
                    "SELECT address,display_name,username,smtp_host,smtp_port,imap_host FROM mailboxes WHERE account_id=:id"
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
        connection.execute(
            text("""
                INSERT INTO mailboxes(account_id,address,display_name,username,encrypted_password,smtp_host,smtp_port,imap_host)
                VALUES(:id,:address,:display_name,:username,:encrypted,:smtp_host,:smtp_port,:imap_host)
                ON CONFLICT(account_id) DO UPDATE SET address=EXCLUDED.address,display_name=EXCLUDED.display_name,
                    username=EXCLUDED.username,encrypted_password=EXCLUDED.encrypted_password,
                    smtp_host=EXCLUDED.smtp_host,smtp_port=EXCLUDED.smtp_port,imap_host=EXCLUDED.imap_host,
                    version=mailboxes.version+1
            """),
            fields.model_dump(exclude={"password"})
            | {"id": actor.id, "encrypted": encrypted},
        )
    return MailboxFields.model_validate(fields.model_dump(exclude={"password"}))
