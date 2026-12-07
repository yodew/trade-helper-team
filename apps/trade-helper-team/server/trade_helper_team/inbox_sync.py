"""Fetch an incremental, bounded IMAP inbox using TLS."""

import hashlib
import imaplib
import json
import logging
import re
import ssl
from datetime import UTC, datetime, timedelta
from time import sleep
from typing import Final
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidTag
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from .capacity import sample
from .database import database
from .inbox_reader import ParsedMessage, parse_message, store_incoming_attachment
from .mail_crypto import open_password
from .operations import heartbeat

MAX_MESSAGE_BYTES: Final = 20 * 1024 * 1024
MAX_PER_POLL: Final = 25
logger = logging.getLogger(__name__)


class IncomingMailbox(BaseModel):
    """One configured employee mailbox."""

    model_config = ConfigDict(frozen=True)

    account_id: UUID
    address: str
    imap_host: str
    username: str
    encrypted_password: bytes
    version: int

    @property
    def key(self) -> str:
        """Identify a mailbox independently of a password rotation."""
        return hashlib.sha256(
            f"{self.imap_host.lower()}\0{self.username}\0{self.address.lower()}".encode()
        ).hexdigest()


class MailboxChangedError(Exception):
    """The employee disabled or changed a mailbox mid-sync."""


def current_position(mailbox: IncomingMailbox, validity: int) -> int:
    """Reuse a cursor only for the same mailbox and UIDVALIDITY."""
    with database().connect() as connection:
        return (
            connection.execute(
                text("""
                SELECT last_uid FROM inbox_sync WHERE account_id=:actor AND mailbox_key=:key AND uid_validity=:validity
            """),
                {"actor": mailbox.account_id, "key": mailbox.key, "validity": validity},
            ).scalar_one_or_none()
            or 0
        )


def record(
    mailbox: IncomingMailbox,
    validity: int,
    uid: int,
    message: ParsedMessage | None,
    reason: str | None = None,
) -> None:
    """Insert a message and advance its cursor together after rechecking access."""
    values = {
        "account": mailbox.account_id,
        "key": mailbox.key,
        "validity": validity,
        "uid": uid,
        "reason": reason,
    }
    with database().begin() as connection:
        enabled = connection.execute(
            text("""
                SELECT a.id FROM accounts AS a JOIN mailboxes AS m ON m.account_id=a.id
                WHERE a.id=:account AND a.is_active AND m.version=:version FOR UPDATE OF a,m
            """),
            {"account": mailbox.account_id, "version": mailbox.version},
        ).scalar_one_or_none()
        if enabled is None:
            raise MailboxChangedError()
        if message is not None:
            new = connection.execute(
                text("""
                    INSERT INTO inbox_messages(id,account_id,mailbox_key,uid_validity,uid,sender,
                        sender_name,subject,body,message_id,received_at,attachments)
                    VALUES(:id,:account,:key,:validity,:uid,:sender,:name,:subject,:body,:message_id,
                        :received,CAST(:attachments AS jsonb))
                    ON CONFLICT (account_id,mailbox_key,uid_validity,uid) DO NOTHING RETURNING id
                """),
                values
                | {
                    "id": uuid4(),
                    "sender": message.sender,
                    "name": message.sender_name,
                    "subject": message.subject,
                    "body": message.body,
                    "message_id": message.message_id,
                    "received": message.received_at,
                    "attachments": json.dumps(
                        [
                            {
                                "id": str(item.id),
                                "name": item.name,
                                "size_bytes": len(item.data),
                            }
                            for item in message.attachments
                        ]
                    ),
                },
            ).scalar_one_or_none()
            if new is not None:
                for item in message.attachments:
                    store_incoming_attachment(item)
        connection.execute(
            text("""
                INSERT INTO inbox_sync(account_id,mailbox_key,uid_validity,last_uid,last_attempt,last_success,reason)
                VALUES(:account,:key,:validity,:uid,now(),now(),:reason)
                ON CONFLICT (account_id) DO UPDATE SET mailbox_key=EXCLUDED.mailbox_key,
                    uid_validity=EXCLUDED.uid_validity,last_uid=EXCLUDED.last_uid,last_attempt=now(),
                    last_success=now(),consecutive_failures=0,reason=EXCLUDED.reason
            """),
            values,
        )


def fetch_one(
    server: imaplib.IMAP4_SSL, uid: int
) -> tuple[ParsedMessage | None, str | None]:
    """Check RFC822.SIZE before retrieving or storing a message."""
    code, metadata = server.uid("FETCH", str(uid), "(RFC822.SIZE)")
    match = (
        re.search(rb"RFC822.SIZE (\d+)", metadata[0] or b"")
        if code == "OK" and metadata
        else None
    )
    if not match:
        raise imaplib.IMAP4.error("Message metadata missing")
    if int(match.group(1)) > MAX_MESSAGE_BYTES:
        return None, "message_exceeds_limit"
    code, data = server.uid(
        "FETCH", str(uid), f"(BODY.PEEK[]<0.{MAX_MESSAGE_BYTES + 1}>)"
    )
    if code != "OK":
        raise imaplib.IMAP4.error("Message unavailable")
    for item in data:
        if isinstance(item, tuple):
            if len(item[1]) > MAX_MESSAGE_BYTES:
                return None, "message_exceeds_limit"
            return parse_message(item[1]), None
    raise imaplib.IMAP4.error("Message body missing")


def sync(mailbox: IncomingMailbox) -> None:
    """Synchronize unseen UIDs without modifying the server mailbox."""
    password = open_password(mailbox.account_id, mailbox.encrypted_password)
    with imaplib.IMAP4_SSL(
        mailbox.imap_host, ssl_context=ssl.create_default_context(), timeout=15
    ) as server:
        server.login(mailbox.username, password)
        if "ID" in server.capabilities:
            server.xatom("ID", '("name" "Trade Helper Team")')
        code, _ = server.select("INBOX", readonly=True)
        validity_field = server.response("UIDVALIDITY")[1]
        if code != "OK" or not validity_field or not validity_field[0]:
            raise imaplib.IMAP4.error("UIDVALIDITY missing")
        validity = int(validity_field[0])
        start = current_position(mailbox, validity)
        next_field: list[bytes] | None = None
        if start == 0:
            next_field = server.response("UIDNEXT")[1]
            code, uids = server.uid(
                "SEARCH",
                None,
                "SINCE",
                (datetime.now(UTC) - timedelta(days=30)).strftime("%d-%b-%Y"),
            )
        else:
            code, uids = server.uid("SEARCH", None, f"UID {start + 1}:*")
        if code != "OK":
            raise imaplib.IMAP4.error("UID search failed")
        pending = sorted(
            {int(uid) for uid in (uids[0] or b"").split() if int(uid) > start}
        )
        if not pending:
            if start == 0 and next_field and next_field[0]:
                start = max(0, int(next_field[0]) - 1)
            record(mailbox, validity, start, None)
        for uid in pending[:MAX_PER_POLL]:
            message, reason = fetch_one(server, uid)
            record(mailbox, validity, uid, message, reason)


def report_failure(mailbox: IncomingMailbox) -> None:
    """Record a safe generic error without logging provider output or credentials."""
    with database().begin() as connection:
        connection.execute(
            text("""
                INSERT INTO inbox_sync(account_id,mailbox_key,last_attempt,reason,consecutive_failures)
                SELECT account_id,:key,now(),'imap_unavailable',1 FROM mailboxes
                WHERE account_id=:account AND version=:version
                ON CONFLICT (account_id) DO UPDATE SET last_attempt=now(),reason=EXCLUDED.reason,
                    consecutive_failures=CASE WHEN inbox_sync.mailbox_key=EXCLUDED.mailbox_key
                        THEN inbox_sync.consecutive_failures+1 ELSE 1 END
            """),
            {"account": mailbox.account_id, "key": mailbox.key, "version": mailbox.version},
        )


def run() -> None:
    """Poll active employee mailboxes through a single IMAP worker."""
    with database().connect() as controller:
        acquired = controller.execute(
            text("SELECT pg_try_advisory_lock(54017622)")
        ).scalar_one()
        controller.commit()
        if not acquired:
            logger.error("An inbox worker already holds the database lock")
            return
        try:
            while True:
                with controller.begin():
                    heartbeat(controller, "imap")
                    sample(controller)
                with database().connect() as connection:
                    rows = (
                        connection.execute(
                            text("""
                        SELECT m.account_id,m.address,m.imap_host,m.username,m.encrypted_password,m.version
                        FROM mailboxes AS m JOIN accounts AS a ON a.id=m.account_id WHERE a.is_active
                    """)
                        )
                        .mappings()
                        .all()
                    )
                for row in rows:
                    mailbox = IncomingMailbox.model_validate(row)
                    try:
                        sync(mailbox)
                    except MailboxChangedError:
                        continue
                    except (
                        imaplib.IMAP4.error,
                        OSError,
                        InvalidTag,
                        ValueError,
                        KeyError,
                    ):
                        report_failure(mailbox)
                sleep(30)
        finally:
            if not controller.invalidated:
                controller.execute(text("SELECT pg_advisory_unlock(54017622)"))
                controller.commit()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
