"""Administrator initialization, sessions and employee access."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Final, Literal
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Cookie, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .admin_setup import digest
from .database import database

SESSION_COOKIE: Final = "__Host-team-session"
CSRF_COOKIE: Final = "__Host-team-csrf"
SESSION_SECONDS: Final = 8 * 60 * 60
HASHER: Final = PasswordHasher()
DUMMY_HASH: Final = HASHER.hash(secrets.token_urlsafe(32))

LoginName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, pattern=r"^[a-z0-9][a-z0-9_.-]{2,99}$"
    ),
]
DisplayName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)
]
Password = Annotated[str, StringConstraints(min_length=8, max_length=256)]
Token = Annotated[str, StringConstraints(min_length=1, max_length=128)]
SessionCookie = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]
CsrfHeader = Annotated[str | None, Header(alias="X-CSRF-Token")]
Role = Literal["admin", "employee"]

router = APIRouter(prefix="/api/v1")


class AccountInput(BaseModel):
    """Fields for a new account."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    login_name: LoginName
    display_name: DisplayName
    password: Password


class SetupInput(AccountInput):
    """Credentials and host-issued initialization token."""

    token: Token


class LoginInput(BaseModel):
    """Credentials supplied at sign-in."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    login_name: LoginName
    password: Password


class Account(BaseModel):
    """Account details safe for the API to expose."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    login_name: str
    display_name: str
    role: Role
    is_active: bool


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class EmployeeStatus(BaseModel):
    """Requested access state for an employee."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    is_active: bool


def audit(connection: Connection, actor: UUID, account: UUID, action: str) -> None:
    """Record an account change in its owning transaction."""
    connection.execute(
        text(
            "INSERT INTO account_audit (actor_id, account_id, action) VALUES (:actor, :account, :action)"
        ),
        {"actor": actor, "account": account, "action": action},
    )


def insert_account(
    connection: Connection, fields: AccountInput, role: Role, password_hash: str
) -> Account:
    """Insert an account and return its public fields."""
    record = (
        connection.execute(
            text("""
            INSERT INTO accounts (id, login_name, display_name, password_hash, role)
            VALUES (:id, :login, :display, :password, :role)
            ON CONFLICT (login_name) DO NOTHING
            RETURNING id, login_name, display_name, role, is_active
        """),
            {
                "id": uuid4(),
                "login": fields.login_name,
                "display": fields.display_name,
                "password": password_hash,
                "role": role,
            },
        )
        .mappings()
        .one_or_none()
    )
    if record is None:
        raise HTTPException(409, "Login name already exists")
    return Account.model_validate(record)


def current_account(
    connection: Connection,
    session: str | None,
    csrf: str | None = None,
    *,
    write: bool = False,
) -> Account:
    """Authenticate against the current account state and validate CSRF for writes."""
    if not session or len(session) > 128:
        raise HTTPException(401, "Sign in required")
    record = (
        connection.execute(
            text("""
            SELECT a.id, a.login_name, a.display_name, a.role, a.is_active, s.csrf_hash
            FROM accounts AS a JOIN account_sessions AS s ON a.id = s.account_id
            WHERE s.token_hash = :token AND s.expires_at > now() AND a.is_active
        """),
            {"token": digest(session)},
        )
        .mappings()
        .one_or_none()
    )
    if record is None:
        raise HTTPException(401, "Sign in required")
    if write and (
        not csrf
        or len(csrf) > 128
        or not secrets.compare_digest(record["csrf_hash"], digest(csrf))
    ):
        raise HTTPException(403, "Invalid CSRF token")
    return Account.model_validate(record)


def require_admin(account: Account) -> None:
    """Restrict employee administration to administrators."""
    if account.role != "admin":
        raise HTTPException(403, "Administrator required")


@router.post("/setup/admin", status_code=201)
def setup_admin(fields: SetupInput) -> Account:
    """Consume the token and create the initial administrator atomically."""
    with database().begin() as connection:
        accepted = connection.execute(
            text("""
                UPDATE admin_setup SET completed = true, token_hash = NULL, expires_at = NULL
                WHERE id = 1 AND NOT completed AND token_hash = :token
                    AND expires_at > clock_timestamp()
                RETURNING id
            """),
            {"token": digest(fields.token)},
        ).scalar_one_or_none()
        if accepted is None:
            raise HTTPException(403, "Setup token is invalid or expired")
        account = insert_account(
            connection, fields, "admin", HASHER.hash(fields.password)
        )
        audit(connection, account.id, account.id, "initialize_admin")
        return account


@router.post("/auth/login")
def login(fields: LoginInput, response: Response) -> Account:
    """Verify credentials and create an expiring server-side session."""
    session, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with database().begin() as connection:
        record = (
            connection.execute(
                text("""
                SELECT id, login_name, display_name, role, is_active, password_hash
                FROM accounts WHERE login_name = :login FOR UPDATE
            """),
                {"login": fields.login_name},
            )
            .mappings()
            .one_or_none()
        )
        try:
            HASHER.verify(
                record["password_hash"] if record is not None else DUMMY_HASH,
                fields.password,
            )
        except VerifyMismatchError:
            raise HTTPException(401, "Invalid credentials") from None
        if record is None or not record["is_active"]:
            raise HTTPException(401, "Invalid credentials")
        account = Account.model_validate(record)
        connection.execute(
            text("""
                INSERT INTO account_sessions (token_hash, csrf_hash, account_id, expires_at)
                VALUES (:token, :csrf, :account, :expires)
            """),
            {
                "token": digest(session),
                "csrf": digest(csrf),
                "account": account.id,
                "expires": datetime.now(UTC) + timedelta(seconds=SESSION_SECONDS),
            },
        )
    response.set_cookie(
        SESSION_COOKIE,
        session,
        max_age=SESSION_SECONDS,
        secure=True,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        CSRF_COOKIE, csrf, max_age=SESSION_SECONDS, secure=True, samesite="lax"
    )
    return account


@router.get("/auth/me")
def me(session: SessionCookie = None) -> Account:
    """Return the account owning the current session."""
    with database().connect() as connection:
        return current_account(connection, session)


@router.put("/auth/me")
def update_profile(fields: ProfileUpdate, session: SessionCookie = None,
                   csrf: CsrfHeader = None) -> Account:
    """Allow a signed-in employee to update their own display name."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        if actor.role != "employee":
            raise HTTPException(403, "Employee required")
        row = connection.execute(text("""
            UPDATE accounts SET display_name=:name WHERE id=:actor
            RETURNING id,login_name,display_name,role,is_active
        """), {"name": fields.display_name, "actor": actor.id}).mappings().one()
        audit(connection, actor.id, actor.id, "edit_profile")
        return Account.model_validate(row)


@router.post("/auth/logout", status_code=204)
def logout(
    response: Response, session: SessionCookie = None, csrf: CsrfHeader = None
) -> None:
    """Revoke the current session and remove its cookies."""
    with database().begin() as connection:
        current_account(connection, session, csrf, write=True)
        if session is not None:
            connection.execute(
                text("DELETE FROM account_sessions WHERE token_hash = :token"),
                {"token": digest(session)},
            )
    response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_COOKIE, secure=True, samesite="lax")


@router.get("/employees")
def list_employees(
    session: SessionCookie = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Account]:
    """List employees for the administrator."""
    with database().connect() as connection:
        require_admin(current_account(connection, session))
        rows = connection.execute(
            text("""
                SELECT id, login_name, display_name, role, is_active FROM accounts
                WHERE role = 'employee' ORDER BY login_name LIMIT :limit OFFSET :offset
            """),
            {"limit": limit, "offset": offset},
        ).mappings()
        return [Account.model_validate(row) for row in rows]


@router.post("/employees", status_code=201)
def create_employee(
    fields: AccountInput, session: SessionCookie = None, csrf: CsrfHeader = None
) -> Account:
    """Open an employee account and audit the change."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        require_admin(actor)
        employee = insert_account(
            connection, fields, "employee", HASHER.hash(fields.password)
        )
        audit(connection, actor.id, employee.id, "create_employee")
        return employee


@router.patch("/employees/{employee_id}/status")
def set_employee_status(
    employee_id: UUID,
    fields: EmployeeStatus,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Account:
    """Change access and revoke existing sessions on deactivation."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        require_admin(actor)
        record = (
            connection.execute(
                text("""
                UPDATE accounts SET is_active = :active,
                    reset_token_hash = CASE WHEN :active THEN reset_token_hash END,
                    reset_expires_at = CASE WHEN :active THEN reset_expires_at END
                WHERE id = :id AND role = 'employee'
                RETURNING id, login_name, display_name, role, is_active
            """),
                {"id": employee_id, "active": fields.is_active},
            )
            .mappings()
            .one_or_none()
        )
        if record is None:
            raise HTTPException(404, "Employee not found")
        if not fields.is_active:
            connection.execute(
                text("DELETE FROM account_sessions WHERE account_id = :id"),
                {"id": employee_id},
            )
            connection.execute(
                text("""
                    UPDATE mail_deliveries AS d SET status='frozen',reason='employee_disabled'
                    FROM mail_batches AS b WHERE d.batch_id=b.id AND b.account_id=:id
                        AND d.status='queued'
                """),
                {"id": employee_id},
            )
            connection.execute(
                text("""
                    UPDATE assistant_jobs SET status='cancelled',reason='employee_disabled',payload='{}'::jsonb
                    WHERE account_id=:id AND status IN ('queued','running')
                """),
                {"id": employee_id},
            )
        audit(
            connection,
            actor.id,
            employee_id,
            "enable_employee" if fields.is_active else "disable_employee",
        )
        return Account.model_validate(record)
