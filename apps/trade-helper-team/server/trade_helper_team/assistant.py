"""Submit, inspect and cancel permission-scoped assistant jobs."""

import json
from typing import Annotated
from uuid import UUID, uuid4

import anyio
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .accounts import CsrfHeader, SessionCookie, audit, current_account, require_admin
from .assistant_attachments import MailAttachment
from .assistant_models import (
    DraftTask,
    Job,
    Kind,
    LeadJob,
    LeadJobPage,
    LeadProgress,
    LeadTask,
)
from .codex_rpc import (
    AssistantProtocolError,
    ModelCatalog,
    configured_endpoint,
    configured_model,
    discover_models,
)
from .database import database
from .mail_models import MailComposition
from .mail_queue import attachments_for
from .mailboxes import mail_employee

router = APIRouter(prefix="/api/v1/assistant")


class ModelChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = Field(min_length=1, max_length=128)
    effort: str | None = Field(default=None, min_length=1, max_length=32)


def selected_model(connection: Connection) -> ModelChoice:
    row = connection.execute(
        text("SELECT assistant_model AS model, assistant_effort AS effort FROM operations_control WHERE id=1")
    ).mappings().one()
    return ModelChoice.model_validate(row)


def task_settings(connection: Connection) -> dict[str, str | None]:
    choice = selected_model(connection)
    return {"model": choice.model or configured_model(), "effort": choice.effort}


def enqueue(connection: Connection, actor: UUID, kind: Kind, payload: str) -> Job:
    """Persist an authorized job before returning its identifier."""
    row = (
        connection.execute(
            text("""
            INSERT INTO assistant_jobs(id,account_id,kind,payload,lead_criteria,requested_model,requested_effort)
            VALUES (:id,:actor,:kind,CAST(:payload AS jsonb),CAST(:criteria AS jsonb),:model,:effort)
            RETURNING id,kind,status,reason,created_at,requested_effort
        """),
            {
                "id": uuid4(), "actor": actor, "kind": kind, "payload": payload,
                "criteria": payload if kind == "leads" else None,
                **task_settings(connection),
            },
        )
        .mappings()
        .one()
    )
    return Job.model_validate(row)


@router.post("/drafts", status_code=202)
def generate_draft(
    fields: DraftTask, session: SessionCookie = None, csrf: CsrfHeader = None
) -> Job:
    """Enqueue generation using only the employee's selected draft and context."""
    with database().begin() as connection:
        actor = mail_employee(connection, session, csrf, write=True)
        draft = (
            connection.execute(
                text(
                    "SELECT content,version FROM mail_drafts WHERE id=:id AND account_id=:actor"
                ),
                {"id": fields.draft_id, "actor": actor.id},
            )
            .mappings()
            .one_or_none()
        )
        if draft is None:
            raise HTTPException(404, "Draft not found")
        composition = MailComposition.model_validate(draft["content"])
        attachments = [
            MailAttachment(
                **item.model_dump(),
                description=connection.execute(
                    text("SELECT description FROM resources WHERE id=:id"), {"id": item.id},
                ).scalar_one(),
            ).model_dump(mode="json")
            for item in attachments_for(connection, actor.id, composition.attachments)
        ]
        contacts = []
        for recipient in composition.recipients[:10]:
            contact = (
                connection.execute(
                    text("""
                    SELECT c.company,c.market,p.name FROM customers AS c JOIN customer_contacts AS p ON p.customer_id=c.id
                    WHERE c.id=:id AND c.owner_id=:actor AND lower(p.email)=lower(:email)
                    ORDER BY p.ordinal LIMIT 1
                """),
                    {
                        "id": recipient.customer_id,
                        "actor": actor.id,
                        "email": str(recipient.email),
                    },
                )
                .mappings()
                .one_or_none()
            )
            if contact is not None:
                contacts.append(dict(contact))
        incoming = None
        if composition.reply_to is not None:
            reply = (
                connection.execute(
                    text(
                        "SELECT subject,body FROM inbox_messages WHERE id=:id AND account_id=:actor"
                    ),
                    {"id": composition.reply_to, "actor": actor.id},
                )
                .mappings()
                .one_or_none()
            )
            if reply is not None:
                incoming = {"subject": reply["subject"], "body": reply["body"][:8000]}
        payload = fields.model_dump(mode="json") | {
            "draft_version": draft["version"],
            "subject": composition.subject,
            "body": composition.body[:10000],
            "contacts": contacts,
            "incoming": incoming,
            "attachments": attachments,
        }
        return enqueue(
            connection, actor.id, "mail", json.dumps(payload, ensure_ascii=False)
        )


@router.get("/leads")
def list_lead_jobs(
    session: SessionCookie = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LeadJobPage:
    """Page only the administrator's research jobs in descending submission order."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        require_admin(actor)
        rows = connection.execute(
            text("""
                SELECT id,kind,status,reason,created_at,lead_criteria AS criteria,
                    (status='failed' AND lead_criteria IS NOT NULL) AS can_retry
                FROM assistant_jobs WHERE account_id=:actor AND kind='leads'
                ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset
            """),
            {"actor": actor.id, "limit": limit + 1, "offset": offset},
        ).mappings().all()
        return LeadJobPage(
            items=tuple(LeadJob.model_validate(row) for row in rows[:limit]),
            has_more=len(rows) > limit,
        )


@router.post("/leads", status_code=202)
def search_leads(
    fields: LeadTask, session: SessionCookie = None, csrf: CsrfHeader = None
) -> Job:
    """Queue the administrator's assistant-run public-source research."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        require_admin(actor)
        return enqueue(connection, actor.id, "leads", fields.model_dump_json())


class ConnectionSettings(BaseModel):
    endpoint: str | None
    model: str | None
    override: str | None
    effort: str | None
    deployment_model: str | None
    catalog: ModelCatalog | None


def current_catalog() -> ModelCatalog | None:
    if not configured_endpoint():
        return None
    try:
        return anyio.run(discover_models)
    except (AssistantProtocolError, OSError, ValueError):
        return None


@router.get("/connection")
def connection_settings(session: SessionCookie = None) -> ConnectionSettings:
    """Report the team choice even if the provider is temporarily offline."""
    with database().connect() as connection:
        require_admin(current_account(connection, session))
        choice = selected_model(connection)
    catalog = current_catalog()
    return ConnectionSettings(
        endpoint=configured_endpoint(),
        model=choice.model or configured_model() or (catalog.default if catalog else None),
        override=choice.model,
        effort=choice.effort,
        deployment_model=configured_model(),
        catalog=catalog,
    )


@router.put("/connection/model", status_code=204)
def set_model(
    choice: ModelChoice, session: SessionCookie = None, csrf: CsrfHeader = None
) -> None:
    """Change the team default without editing the shared Codex configuration."""
    with database().connect() as connection:
        require_admin(current_account(connection, session, csrf, write=True))
    if choice.model is not None or choice.effort is not None:
        catalog = current_catalog()
        if catalog is None:
            raise HTTPException(503, "Model catalog unavailable")
        selected = choice.model or configured_model() or catalog.default
        option = next((item for item in catalog.models if item.id == selected), None)
        if option is None:
            raise HTTPException(422, "Unknown or unavailable model")
        if choice.effort is not None and choice.effort not in option.efforts:
            raise HTTPException(422, "Unsupported reasoning effort for this model")
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        require_admin(actor)
        connection.execute(
            text("UPDATE operations_control SET assistant_model=:model,assistant_effort=:effort WHERE id=1"),
            choice.model_dump(),
        )
        audit(connection, actor.id, actor.id, "change_assistant_model")


@router.get("/connection-check")
def latest_connection_check(session: SessionCookie = None) -> Job | None:
    """Return the current administrator's latest connection test."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        require_admin(actor)
        row = (
            connection.execute(
                text("""
                SELECT id,kind,created_at,actual_model,requested_effort,
                    CASE WHEN status='queued' AND created_at < now()-interval '5 minutes'
                        THEN 'failed' ELSE status END AS status,
                    CASE WHEN status='queued' AND created_at < now()-interval '5 minutes'
                        THEN 'connection_queue_timeout' ELSE reason END AS reason
                FROM assistant_jobs
                WHERE account_id=:actor AND kind='connection_check'
                ORDER BY created_at DESC,id DESC LIMIT 1
            """),
                {"actor": actor.id},
            )
            .mappings()
            .one_or_none()
        )
        return Job.model_validate(row) if row else None


@router.post("/connection-check", status_code=202)
def start_connection_check(
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Job:
    """Queue an isolated probe and reuse a currently active one."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        require_admin(actor)
        connection.execute(
            text("SELECT id FROM accounts WHERE id=:id FOR UPDATE"), {"id": actor.id}
        )
        row = (
            connection.execute(
                text("""
                SELECT id,kind,status,reason,created_at,requested_effort FROM assistant_jobs
                WHERE account_id=:actor AND kind='connection_check'
                    AND (status='running' OR (status='queued' AND created_at >= now()-interval '5 minutes'))
                ORDER BY created_at DESC,id DESC LIMIT 1
            """),
                {"actor": actor.id},
            )
            .mappings()
            .one_or_none()
        )
        return (
            Job.model_validate(row)
            if row
            else enqueue(connection, actor.id, "connection_check", "{}")
        )


@router.get("/jobs")
def list_jobs(
    session: SessionCookie = None, offset: Annotated[int, Query(ge=0)] = 0
) -> list[Job]:
    """List jobs owned by the authenticated caller."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        rows = connection.execute(
            text("""
                SELECT id,kind,status,reason,created_at,
                    (kind='leads' AND status='failed' AND lead_criteria IS NOT NULL) AS can_retry
                FROM assistant_jobs WHERE account_id=:actor AND kind<>'connection_check'
                ORDER BY created_at DESC,id LIMIT 25 OFFSET :offset
            """),
            {"actor": actor.id, "offset": offset},
        ).mappings()
        return [Job.model_validate(row) for row in rows]


@router.get("/jobs/{job_id}")
def job_state(job_id: UUID, session: SessionCookie = None) -> Job:
    """Report task state without exposing its prompt or internal credentials."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        row = (
            connection.execute(
                text(
                    """SELECT id,kind,status,reason,created_at,
                        CASE WHEN kind='mail' THEN result->>'attachment_note' END AS attachment_note
                        FROM assistant_jobs WHERE id=:id AND account_id=:actor"""
                ),
                {"id": job_id, "actor": actor.id},
            )
            .mappings()
            .one_or_none()
        )
    if row is None:
        raise HTTPException(404, "Assistant job not found")
    return Job.model_validate(row)


@router.get("/leads/{job_id}/progress")
def lead_progress(job_id: UUID, session: SessionCookie = None) -> LeadProgress:
    """Return execution events only to the administrator who submitted the job."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        require_admin(actor)
        row = connection.execute(
            text("""
                SELECT id,kind,status,reason,created_at,
                    (status='failed' AND lead_criteria IS NOT NULL) AS can_retry,
                    CASE WHEN jsonb_typeof(result)='array' THEN result ELSE '[]'::jsonb END AS events
                FROM assistant_jobs WHERE id=:id AND account_id=:actor AND kind='leads'
            """),
            {"id": job_id, "actor": actor.id},
        ).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Lead task not found")
    return LeadProgress.model_validate(row)


@router.post("/leads/{job_id}/retry", status_code=202)
def retry_leads(
    job_id: UUID, session: SessionCookie = None, csrf: CsrfHeader = None
) -> Job:
    """Requeue an owned failed lead task with its original conditions."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        require_admin(actor)
        row = (
            connection.execute(
                text("""
                SELECT status,lead_criteria FROM assistant_jobs
                WHERE id=:id AND account_id=:actor AND kind='leads' FOR UPDATE
            """),
                {"id": job_id, "actor": actor.id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise HTTPException(404, "Lead task not found")
        if row["status"] != "failed":
            raise HTTPException(409, "Lead task is no longer failed")
        try:
            LeadTask.model_validate(row["lead_criteria"])
        except ValidationError:
            raise HTTPException(409, "Original search conditions are missing") from None
        queued = (
            connection.execute(
                text("""
                UPDATE assistant_jobs SET status='queued',reason=NULL,thread_id=NULL,turn_id=NULL,
                    result=NULL,payload=lead_criteria,requested_model=:model,requested_effort=:effort,actual_model=NULL
                WHERE id=:id RETURNING id,kind,status,reason,created_at,requested_effort
            """),
                {"id": job_id, **task_settings(connection)},
            )
            .mappings()
            .one()
        )
        return Job.model_validate(queued)


@router.post("/jobs/{job_id}/cancel", status_code=204)
def cancel(
    job_id: UUID, session: SessionCookie = None, csrf: CsrfHeader = None
) -> None:
    """Stop a job or prevent it from starting."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        updated = connection.execute(
            text("""
                UPDATE assistant_jobs SET status='cancelled',payload='{}'::jsonb WHERE id=:id AND account_id=:actor
                    AND status IN ('queued','running','cancelled') RETURNING id
            """),
            {"id": job_id, "actor": actor.id},
        ).scalar_one_or_none()
        if updated is None:
            raise HTTPException(404, "Assistant job is no longer cancellable")
