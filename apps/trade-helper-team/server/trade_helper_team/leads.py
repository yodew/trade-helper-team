"""Review researched companies and record them as unassigned customers."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .accounts import CsrfHeader, SessionCookie, current_account, require_admin
from .assistant_models import Candidate, CandidateDetails, CandidatePage
from .customer_models import Contact, CustomerFields
from .customers import duplicate_suggestions, insert_customer_record
from .database import database

router = APIRouter(prefix="/api/v1/assistant/leads")
logger = logging.getLogger(__name__)


@router.get("/{job_id}/candidates")
def candidates(
    job_id: UUID,
    session: SessionCookie = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 5,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CandidatePage:
    """Page candidates from one completed administrator-owned research request."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        require_admin(actor)
        found = connection.execute(
            text("""
                SELECT id FROM assistant_jobs
                WHERE id=:id AND account_id=:actor AND kind='leads' AND status='succeeded'
            """),
            {"id": job_id, "actor": actor.id},
        ).scalar_one_or_none()
        if found is None:
            raise HTTPException(404, "Completed lead task not found")
        rows = connection.execute(
            text("""
                SELECT id,details,status,customer_id FROM lead_candidates
                WHERE job_id=:id ORDER BY company_key,market_key,id LIMIT :limit OFFSET :offset
            """),
            {"id": job_id, "limit": limit + 1, "offset": offset},
        ).mappings().all()
        items: list[Candidate] = []
        for row in rows[:limit]:
            candidate = Candidate.model_validate(row)
            if candidate.status in ("unreviewed", "failed"):
                details = candidate.details
                matches = duplicate_suggestions(connection, actor, details.company, details.market, details.email)
                candidate = candidate.model_copy(update={
                    "similar_companies": tuple(match["company"] for match in matches if match["company"]),
                })
            items.append(candidate)
        return CandidatePage(items=tuple(items), has_more=len(rows) > limit)


@router.post("/candidates/{candidate_id}/review")
def review(
    candidate_id: UUID,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Candidate:
    """Record an approved candidate and its result atomically."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        require_admin(actor)
        row = connection.execute(
            text("""
                SELECT c.id,c.details,c.status,c.customer_id FROM lead_candidates AS c
                JOIN assistant_jobs AS j ON j.id=c.job_id
                WHERE c.id=:id AND j.account_id=:actor AND j.kind='leads' AND j.status='succeeded'
                FOR UPDATE OF c
            """),
            {"id": candidate_id, "actor": actor.id},
        ).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Candidate unavailable")
        candidate = Candidate.model_validate(row)
        if candidate.status in ("recorded", "exists"):
            return candidate

        customer_id = None
        try:
            with connection.begin_nested():
                customer_id = insert_customer_record(
                    connection, customer_fields(candidate.details), owner_id=None
                )
            status = "recorded" if customer_id is not None else "exists"
        except (ValidationError, HTTPException, SQLAlchemyError) as error:
            logger.warning("Lead %s could not be recorded (%s)", candidate_id, type(error).__name__)
            status = "failed"
            customer_id = None
        updated = connection.execute(
            text("""
                UPDATE lead_candidates SET status=:status,customer_id=:customer,
                    reviewed_by=:actor,reviewed_at=now() WHERE id=:id
                RETURNING id,details,status,customer_id
            """),
            {"id": candidate_id, "status": status, "customer": customer_id, "actor": actor.id},
        ).mappings().one()
        return Candidate.model_validate(updated)


def customer_fields(candidate: CandidateDetails) -> CustomerFields:
    """Copy the reviewed company's available business contact."""
    contacts = ()
    name = candidate.contact.strip()
    if name or candidate.email.strip():
        contact_name = name or "公开商务联系"
        try:
            contacts = (Contact(name=contact_name, email=candidate.email),)
        except ValidationError:
            if name:
                contacts = (Contact(name=name),)
    return CustomerFields(
        company=candidate.company,
        market=candidate.market,
        contacts=contacts,
        notes=candidate.relevance,
    )
