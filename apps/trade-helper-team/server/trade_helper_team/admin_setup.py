"""Issue a setup token from the deployment host."""

import hashlib
import secrets
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from .database import database


def digest(value: str) -> str:
    """Hash a randomly generated token before storing it."""
    return hashlib.sha256(value.encode()).hexdigest()


def main() -> int:
    """Display a new setup token in the local terminal."""
    if not sys.stdout.isatty():
        sys.stderr.write("Run this command in a private terminal.\n")
        return 1
    token = secrets.token_urlsafe(32)
    with database().begin() as connection:
        issued = connection.execute(
            text("""
                UPDATE admin_setup SET token_hash = :digest, expires_at = :expires
                WHERE id = 1 AND NOT completed RETURNING id
            """),
            {
                "digest": digest(token),
                "expires": datetime.now(UTC) + timedelta(minutes=15),
            },
        ).scalar_one_or_none()
    if issued is None:
        sys.stderr.write("Administrator setup has already been completed.\n")
        return 1
    sys.stdout.write(f"{token}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
