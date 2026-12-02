"""Employee password reset issued by an administrator."""

import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from .accounts import (
    HASHER,
    CsrfHeader,
    Password,
    SessionCookie,
    Token,
    audit,
    current_account,
    require_admin,
)
from .admin_setup import digest
from .database import database

router = APIRouter(prefix="/api/v1")


class ResetGrant(BaseModel):
    """A token shown to the issuing administrator once."""

    model_config = ConfigDict(frozen=True)

    token: str
    expires_at: datetime


class ResetRequest(BaseModel):
    """A token and the new password chosen by the employee."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    token: Token
    password: Password


@router.post("/employees/{employee_id}/password-reset", status_code=201)
def issue_reset(
    employee_id: UUID,
    response: Response,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> ResetGrant:
    """Replace any pending reset for an active employee."""
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + timedelta(minutes=15)
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        require_admin(actor)
        changed = connection.execute(
            text("""
                UPDATE accounts SET reset_token_hash = :token, reset_expires_at = :expiry
                WHERE id = :id AND role = 'employee' AND is_active
                RETURNING id
            """),
            {"id": employee_id, "token": digest(token), "expiry": expires_at},
        ).scalar_one_or_none()
        if changed is None:
            raise HTTPException(404, "Active employee not found")
        audit(connection, actor.id, employee_id, "issue_password_reset")
    response.headers["Cache-Control"] = "no-store"
    return ResetGrant(token=token, expires_at=expires_at)


@router.post("/auth/password-reset", status_code=204)
def reset_password(fields: ResetRequest) -> None:
    """Consume the reset token, change the password and revoke existing sessions."""
    with database().begin() as connection:
        employee_id = connection.execute(
            text("""
                SELECT id FROM accounts
                WHERE reset_token_hash = :token AND reset_expires_at > clock_timestamp()
                    AND role = 'employee' AND is_active FOR UPDATE
            """),
            {"token": digest(fields.token)},
        ).scalar_one_or_none()
        if employee_id is None:
            raise HTTPException(403, "Reset token is invalid or expired")
        connection.execute(
            text("""
                UPDATE accounts SET password_hash = :password,
                    reset_token_hash = NULL, reset_expires_at = NULL
                WHERE id = :id
            """),
            {"id": employee_id, "password": HASHER.hash(fields.password)},
        )
        connection.execute(
            text("DELETE FROM account_sessions WHERE account_id = :id"),
            {"id": employee_id},
        )
        audit(connection, employee_id, employee_id, "complete_password_reset")
