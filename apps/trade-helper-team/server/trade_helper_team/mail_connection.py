"""Run bounded, read-only checks against a saved mailbox."""

import imaplib
import smtplib
import ssl
from typing import Literal
from uuid import UUID

from cryptography.exceptions import InvalidTag
from pydantic import BaseModel

from .mail_crypto import open_password

Protocol = Literal["smtp", "imap"]
Stage = Literal["credentials", "connection", "tls", "authentication", "inbox", "ready"]


class ConnectionCheck(BaseModel):
    ok: bool
    stage: Stage


def imap_transport(host: str) -> imaplib.IMAP4_SSL:
    """Use the same certificate validation and timeouts as the inbox worker."""
    return imaplib.IMAP4_SSL(host, ssl_context=ssl.create_default_context(), timeout=15)


def open_inbox(server: imaplib.IMAP4_SSL) -> None:
    """Some providers require client identification before read-only EXAMINE."""
    if "ID" in server.capabilities:
        server.xatom("ID", '("name" "Trade Helper Team")')
    code, _ = server.select("INBOX", readonly=True)
    if code != "OK":
        raise imaplib.IMAP4.error("Cannot open INBOX")


def check_connection(
    protocol: Protocol,
    account: UUID,
    address: str,
    port: int,
    username: str,
    encrypted_password: bytes,
) -> ConnectionCheck:
    """Check SMTP AUTH or read-only IMAP EXAMINE without sending or reading mail."""
    stage: Stage = "credentials"
    try:
        password = open_password(account, encrypted_password)
        stage = "connection"
        if protocol == "smtp":
            tls = ssl.create_default_context()
            transport = (
                smtplib.SMTP_SSL(address, port, timeout=5, context=tls)
                if port == 465
                else smtplib.SMTP(address, port, timeout=5)
            )
            with transport as smtp:
                if port != 465:
                    stage = "tls"
                    smtp.starttls(context=tls)
                stage = "authentication"
                smtp.login(username, password)
                stage = "ready"
        else:
            with imap_transport(address) as imap:
                stage = "authentication"
                imap.login(username, password)
                stage = "inbox"
                open_inbox(imap)
                stage = "ready"
    except ssl.SSLError:
        if stage == "ready":
            return ConnectionCheck(ok=True, stage=stage)
        return ConnectionCheck(ok=False, stage="tls")
    except (InvalidTag, KeyError, ValueError, OSError, imaplib.IMAP4.error):
        if stage == "ready":
            return ConnectionCheck(ok=True, stage=stage)
        return ConnectionCheck(ok=False, stage=stage)
    return ConnectionCheck(ok=True, stage="ready")
