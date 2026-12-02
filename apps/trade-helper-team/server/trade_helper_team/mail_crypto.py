"""Encrypt mailbox credentials using a deployment key outside the database."""

import base64
import os
import secrets
from pathlib import Path
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def cipher() -> AESGCM:
    """Read the deployment key from the service-account key file."""
    key_path = Path(os.environ["TRADE_HELPER_MAIL_KEY_FILE"])
    return AESGCM(base64.b64decode(key_path.read_bytes().strip(), validate=True))


def seal(account_id: UUID, password: str) -> bytes:
    """Bind an encrypted password to its mailbox owner."""
    nonce = secrets.token_bytes(12)
    return nonce + cipher().encrypt(nonce, password.encode(), account_id.bytes)


def open_password(account_id: UUID, ciphertext: bytes) -> str:
    """Decrypt the password for an authenticated transport operation."""
    return cipher().decrypt(ciphertext[:12], ciphertext[12:], account_id.bytes).decode()
