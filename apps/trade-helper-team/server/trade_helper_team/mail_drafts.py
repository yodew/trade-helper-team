"""Save and reopen private employee mail compositions."""

from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from .accounts import CsrfHeader, SessionCookie
from .database import database
from .mail_models import MailComposition
from .mailboxes import mail_employee

router = APIRouter(prefix="/api/v1/mail/drafts")


class DraftInput(BaseModel):
    """Composition with an optional expected version when saving an edit."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    content: MailComposition
    version: Annotated[int, Field(ge=1)] | None = None


class Draft(BaseModel):
    """An employee's current private draft."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    version: int
    content: MailComposition
    updated_at: datetime


@router.get("")
def list_drafts(
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    session: SessionCookie = None, offset: Annotated[int, Query(ge=0)] = 0
) -> list[Draft]:
    """List drafts in most recently edited order."""
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        rows = connection.execute(
            text("""
                SELECT id,version,content,updated_at FROM mail_drafts WHERE account_id=:id
                ORDER BY updated_at DESC,id LIMIT :limit OFFSET :offset
            """),
            {"id": actor.id, "limit": limit, "offset": offset},
        ).mappings()
        return [Draft.model_validate(row) for row in rows]


@router.post("", status_code=201)
def create_draft(
    fields: DraftInput,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Draft:
    """Start a new private draft."""
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        row = (
            connection.execute(
                text("""
                INSERT INTO mail_drafts(id,account_id,content)
                VALUES(:id,:actor,CAST(:content AS jsonb)) RETURNING id,version,content,updated_at
            """),
                {
                    "id": uuid4(),
                    "actor": actor.id,
                    "content": fields.content.model_dump_json(),
                },
            )
            .mappings()
            .one()
        )
        return Draft.model_validate(row)


@router.get("/{draft_id}")
def read_draft(draft_id: UUID, session: SessionCookie = None) -> Draft:
    with database().connect() as connection:
        actor = mail_employee(connection, session)
        row = connection.execute(text("""
            SELECT id,version,content,updated_at FROM mail_drafts WHERE id=:id AND account_id=:actor
        """), {"id": draft_id, "actor": actor.id}).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Draft not found")
        return Draft.model_validate(row)


@router.put("/{draft_id}")
def update_draft(
    draft_id: UUID,
    fields: DraftInput,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Draft:
    """Replace only the draft revision the employee previously opened."""
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        row = (
            connection.execute(
                text("""
                UPDATE mail_drafts SET content=CAST(:content AS jsonb),version=version+1,updated_at=now()
                WHERE id=:id AND account_id=:actor AND version=:version
                RETURNING id,version,content,updated_at
            """),
                {
                    "id": draft_id,
                    "actor": actor.id,
                    "version": fields.version,
                    "content": fields.content.model_dump_json(),
                },
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise HTTPException(409, "Draft unavailable or revised")
        return Draft.model_validate(row)
