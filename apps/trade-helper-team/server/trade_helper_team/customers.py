"""Customer ownership, editing and follow-up endpoints."""

import unicodedata
from datetime import datetime
from typing import Annotated, Final, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, EmailStr, Field
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from .accounts import Account, CsrfHeader, SessionCookie, current_account, require_admin
from .customer_models import (
    Customer,
    CustomerFields,
    CustomerUpdate,
    FollowUp,
    FollowUpActivity,
    FollowUpInput,
    Handoff,
    HandoffRecord,
    Stage,
    normalize_tag,
)
from .database import database
from .delivery_rules import lock_contact_address

router = APIRouter(prefix="/api/v1/customers")
CUSTOMER_FIELDS: Final = (
    "id, owner_id, company, market, stage, notes, next_follow_up, version"
)
LATEST_FOLLOW_UP: Final = """(
    SELECT jsonb_build_object('body',f.body,'created_at',f.created_at,'event_type',f.event_type)
    FROM customer_follow_ups AS f WHERE f.customer_id=c.id
    ORDER BY f.created_at DESC,f.id DESC LIMIT 1
) AS latest_follow_up"""
CUSTOMER_TAGS: Final = """ARRAY(
    SELECT t.label FROM customer_tags AS t WHERE t.customer_id=c.id ORDER BY t.tag_key
) AS tags"""
TAG_FILTER: Final = """(
    :tag_key='' OR EXISTS (
        SELECT 1 FROM customer_tags AS t WHERE t.customer_id=c.id AND t.tag_key=:tag_key
    )
)"""


def canonical(value: str) -> str:
    """Normalize full-width characters, case and whitespace for exact deduplication."""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def duplicate_suggestions(connection: Connection, actor: Account, company: str,
                          market: str, email: str) -> list[dict[str, str | None]]:
    """Suggest same-address and punctuation variants without disclosing private clients."""
    rows = connection.execute(text("""
        SELECT CASE WHEN :admin OR c.owner_id=:actor THEN c.company END AS company
        FROM customers c
        WHERE (:email<>'' AND EXISTS (
                SELECT 1 FROM customer_contacts p WHERE p.customer_id=c.id AND lower(p.email)=lower(:email)
            )) OR (
                c.market_key=:market AND c.company_key<>:company AND
                regexp_replace(c.company_key,'[[:space:][:punct:]]','','g') =
                regexp_replace(:company,'[[:space:][:punct:]]','','g')
            )
        ORDER BY (CASE WHEN :admin OR c.owner_id=:actor THEN 0 ELSE 1 END),c.id
        LIMIT 3
    """), {"email": email, "company": canonical(company), "market": canonical(market),
           "admin": actor.role == "admin", "actor": actor.id}).mappings()
    return [{"company": row["company"]} for row in rows]


def customer_values(fields: CustomerFields) -> dict[str, str | datetime | None]:
    """Bind editable columns and their normalization keys."""
    company_key, market_key = canonical(fields.company), canonical(fields.market)
    if (
        not company_key
        or not market_key
        or len(company_key) > 500
        or len(market_key) > 200
    ):
        raise HTTPException(422, "Invalid company or market")
    return {
        "company": fields.company,
        "market": fields.market,
        "stage": fields.stage,
        "notes": fields.notes,
        "next_follow_up": fields.next_follow_up,
        "company_key": company_key,
        "market_key": market_key,
    }


def owned_customer(
    connection: Connection, customer_id: UUID, actor: Account, *, lock: bool = False
) -> Customer:
    """Read authorized data and optionally lock ownership for a mutation."""
    query = text(f"""
        SELECT {CUSTOMER_FIELDS}, (SELECT display_name FROM accounts WHERE accounts.id=owner_id) AS owner_name,
            {LATEST_FOLLOW_UP}, {CUSTOMER_TAGS}
        FROM customers AS c WHERE id=:id AND (owner_id=:actor OR :admin)
        {"FOR UPDATE" if lock else ""}
    """)
    row = (
        connection.execute(
            query,
            {"id": customer_id, "actor": actor.id, "admin": actor.role == "admin"},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Customer not found")
    contacts = (
        connection.execute(
            text(
                "SELECT name,email,phone FROM customer_contacts WHERE customer_id=:id ORDER BY ordinal"
            ),
            {"id": customer_id},
        )
        .mappings()
        .all()
    )
    return Customer.model_validate(dict(row) | {"contacts": contacts})


def store_contacts(
    connection: Connection, customer_id: UUID, fields: CustomerFields
) -> None:
    """Replace contacts as part of the locked customer transaction."""
    connection.execute(
        text("DELETE FROM customer_contacts WHERE customer_id=:id"), {"id": customer_id}
    )
    if fields.contacts:
        connection.execute(
            text("""
                INSERT INTO customer_contacts(id,customer_id,ordinal,name,email,phone)
                VALUES (:id,:customer_id,:ordinal,:name,:email,:phone)
            """),
            [
                contact.model_dump()
                | {"id": uuid4(), "customer_id": customer_id, "ordinal": ordinal}
                for ordinal, contact in enumerate(fields.contacts)
            ],
        )


def store_tags(connection: Connection, customer_id: UUID, tags: tuple[str, ...]) -> None:
    """Replace the tags inside the same transaction as the customer edit."""
    connection.execute(
        text("DELETE FROM customer_tags WHERE customer_id=:id"), {"id": customer_id}
    )
    if tags:
        connection.execute(
            text("INSERT INTO customer_tags(customer_id,tag_key,label) VALUES (:id,:key,:label)"),
            [{"id": customer_id, "key": tag.casefold(), "label": tag} for tag in tags],
        )


def insert_customer_record(
    connection: Connection, fields: CustomerFields, owner_id: UUID | None
) -> UUID | None:
    """Insert a company and its contacts, or report a normalized duplicate."""
    customer_id = uuid4()
    inserted = connection.execute(
        text("""
            INSERT INTO customers(id,owner_id,company,market,company_key,market_key,stage,notes,next_follow_up)
            VALUES (:id,:owner,:company,:market,:company_key,:market_key,:stage,:notes,:next_follow_up)
            ON CONFLICT (company_key,market_key) DO NOTHING RETURNING id
        """),
        customer_values(fields) | {"id": customer_id, "owner": owner_id},
    ).scalar_one_or_none()
    if inserted is not None:
        store_contacts(connection, customer_id, fields)
        if fields.tags:
            store_tags(connection, customer_id, fields.tags)
    return inserted


def insert_customer(
    connection: Connection, actor: Account, fields: CustomerFields
) -> Customer:
    """Create an employee-owned customer."""
    customer_id = insert_customer_record(connection, fields, actor.id)
    if customer_id is None:
        raise HTTPException(409, "Customer name and market conflict")
    return owned_customer(connection, customer_id, actor)


@router.get("")
def list_customers(
    session: SessionCookie = None,
    search: Annotated[str, Query(max_length=200)] = "",
    stage: Stage | None = None,
    market: Annotated[str, Query(max_length=80)] = "",
    tag: Annotated[str, Query(max_length=40)] = "",
    due_before: AwareDatetime | None = None,
    due_from: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Customer]:
    """Search and filter customers within the current account's scope."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        rows = connection.execute(
            text(f"""
                SELECT {CUSTOMER_FIELDS}, (SELECT display_name FROM accounts WHERE accounts.id=c.owner_id) AS owner_name,
                    {LATEST_FOLLOW_UP}, {CUSTOMER_TAGS},
                    COALESCE((SELECT jsonb_agg(jsonb_build_object(
                        'name',p.name,'email',p.email,'phone',p.phone) ORDER BY p.ordinal)
                        FROM customer_contacts AS p WHERE p.customer_id=c.id), '[]'::jsonb) AS contacts
                FROM customers AS c
                WHERE (owner_id=:actor OR :admin)
                    AND {TAG_FILTER}
                    AND (CAST(:stage AS text) IS NULL OR stage=:stage)
                    AND (:market='' OR market_key=:market)
                    AND (CAST(:due AS timestamptz) IS NULL OR next_follow_up < CAST(:due AS timestamptz))
                    AND (CAST(:due_from AS timestamptz) IS NULL OR next_follow_up >= CAST(:due_from AS timestamptz))
                    AND (:search='' OR strpos(company_key,:search)>0 OR strpos(market_key,:search)>0
                        OR EXISTS (SELECT 1 FROM customer_contacts AS p WHERE p.customer_id=c.id
                            AND (strpos(lower(p.name),:search)>0 OR strpos(lower(p.email),:search)>0))
                        OR EXISTS (SELECT 1 FROM customer_tags AS t WHERE t.customer_id=c.id AND strpos(t.tag_key,:tag_search)>0))
                ORDER BY next_follow_up NULLS LAST, company_key, id LIMIT :limit OFFSET :offset
            """),
            {
                "actor": actor.id,
                "admin": actor.role == "admin",
                "stage": stage,
                "market": canonical(market),
                "due": due_before,
                "due_from": due_from,
                "search": canonical(search),
                "tag_search": normalize_tag(search).casefold(),
                "tag_key": normalize_tag(tag).casefold(),
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
        return [Customer.model_validate(row) for row in rows]


@router.post("", status_code=201)
def create_customer(
    fields: CustomerFields, session: SessionCookie = None, csrf: CsrfHeader = None
) -> Customer:
    """Create a customer owned by the signed-in employee."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        if actor.role != "employee":
            raise HTTPException(403, "Employee required")
        return insert_customer(connection, actor, fields)


@router.get("/tags")
def list_customer_tags(
    session: SessionCookie = None,
    search: Annotated[str, Query(max_length=40)] = "",
) -> list[str]:
    """Suggest labels from customers the caller can access."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        return list(connection.execute(
            text("""
                SELECT min(t.label) FROM customer_tags AS t JOIN customers AS c ON c.id=t.customer_id
                WHERE (c.owner_id=:actor OR :admin) AND strpos(t.tag_key,:search)>0
                GROUP BY t.tag_key ORDER BY t.tag_key LIMIT 50
            """),
            {"actor": actor.id, "admin": actor.role == "admin", "search": normalize_tag(search).casefold()},
        ).scalars())


@router.get("/follow-up-activity")
def follow_up_activity(
    start: AwareDatetime,
    end: AwareDatetime,
    session: SessionCookie = None,
    tag: Annotated[str, Query(max_length=40)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[FollowUpActivity]:
    """Show recorded activity for currently owned customers in the selected day."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        if actor.role != "employee":
            raise HTTPException(403, "Employee required")
        rows = connection.execute(
            text(f"""
                SELECT f.id,f.customer_id,c.company,f.body,f.created_at,f.event_type
                FROM customer_follow_ups AS f JOIN customers AS c ON c.id=f.customer_id
                WHERE c.owner_id=:actor AND f.created_at>=:start AND f.created_at<:end
                    AND {TAG_FILTER}
                ORDER BY f.created_at DESC,f.id DESC LIMIT :limit OFFSET :offset
            """),
            {"actor": actor.id, "start": start, "end": end, "limit": limit, "offset": offset,
             "tag_key": normalize_tag(tag).casefold()},
        ).mappings()
        return [FollowUpActivity.model_validate(row) for row in rows]


@router.get("/{customer_id}")
def customer_detail(customer_id: UUID, session: SessionCookie = None) -> Customer:
    """Get a customer the caller can view."""
    with database().begin() as connection:
        return owned_customer(
            connection, customer_id, current_account(connection, session), lock=True
        )


@router.put("/{customer_id}")
def update_customer(
    customer_id: UUID,
    fields: CustomerUpdate,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Customer:
    """Save an employee's changes only if the displayed version is still current."""
    try:
        with database().begin() as connection:
            actor = current_account(connection, session, csrf, write=True)
            if actor.role != "employee":
                raise HTTPException(403, "Employee required")
            current = owned_customer(connection, customer_id, actor, lock=True)
            if current.version != fields.version:
                raise HTTPException(409, "Customer has changed")
            connection.execute(
                text("""
                    UPDATE customers SET company=:company,market=:market,company_key=:company_key,
                        market_key=:market_key,stage=:stage,notes=:notes,next_follow_up=:next_follow_up,
                        version=version+1 WHERE id=:id
                """),
                customer_values(fields) | {"id": customer_id},
            )
            store_contacts(connection, customer_id, fields)
            if "tags" in fields.model_fields_set:
                store_tags(connection, customer_id, fields.tags)
            return owned_customer(connection, customer_id, actor)
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) == "23505":
            raise HTTPException(409, "Customer name and market conflict") from None
        raise


@router.get("/{customer_id}/follow-ups")
def follow_ups(
    customer_id: UUID,
    session: SessionCookie = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[FollowUp]:
    """List follow-up history without crossing customer boundaries."""
    with database().begin() as connection:
        owned_customer(
            connection, customer_id, current_account(connection, session), lock=True
        )
        rows = connection.execute(
            text("""
                SELECT id,actor_id,body,created_at,event_type FROM customer_follow_ups WHERE customer_id=:id
                ORDER BY created_at DESC,id LIMIT 25 OFFSET :offset
            """),
            {"id": customer_id, "offset": offset},
        ).mappings()
        return [FollowUp.model_validate(row) for row in rows]


@router.post("/{customer_id}/follow-ups", status_code=201)
def record_follow_up(
    customer_id: UUID,
    fields: FollowUpInput,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> FollowUp:
    """Append a follow-up and optionally update or clear the reminder."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        if actor.role != "employee":
            raise HTTPException(403, "Employee required")
        owned_customer(connection, customer_id, actor, lock=True)
        if "next_follow_up" in fields.model_fields_set:
            connection.execute(
                text(
                    "UPDATE customers SET next_follow_up=:next,version=version+1 WHERE id=:id"
                ),
                {"next": fields.next_follow_up, "id": customer_id},
            )
        row = (
            connection.execute(
                text("""
                INSERT INTO customer_follow_ups(id,customer_id,actor_id,body,event_type)
                VALUES (:id,:customer,:actor,:body,:event_type)
                RETURNING id,actor_id,body,created_at,event_type
            """),
                {
                    "id": uuid4(),
                    "customer": customer_id,
                    "actor": actor.id,
                    "body": fields.body,
                    "event_type": fields.event_type,
                },
            )
            .mappings()
            .one()
        )
        return FollowUp.model_validate(row)


@router.post("/handoffs", status_code=204)
def transfer(
    fields: Handoff, session: SessionCookie = None, csrf: CsrfHeader = None
) -> None:
    """Transfer selected companies atomically and preserve a handoff audit trail."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        require_admin(actor)
        enabled = connection.execute(
            text(
                "SELECT id FROM accounts WHERE id=:id AND role='employee' AND is_active FOR UPDATE"
            ),
            {"id": fields.owner_id},
        ).scalar_one_or_none()
        if enabled is None:
            raise HTTPException(422, "Destination must be an active employee")
        rows = (
            connection.execute(
                text(
                    "SELECT id,owner_id FROM customers WHERE id IN :ids ORDER BY id FOR UPDATE"
                ).bindparams(bindparam("ids", expanding=True)),
                {"ids": list(fields.customer_ids)},
            )
            .mappings()
            .all()
        )
        if len(rows) != len(fields.customer_ids):
            raise HTTPException(404, "Customer not found")
        for row in rows:
            if row["owner_id"] == fields.owner_id:
                continue
            connection.execute(
                text(
                    "UPDATE customers SET owner_id=:owner,version=version+1 WHERE id=:id"
                ),
                {"id": row["id"], "owner": fields.owner_id},
            )
            connection.execute(
                text("""
                    INSERT INTO customer_handoffs(customer_id,actor_id,previous_owner_id,owner_id)
                    VALUES(:id,:actor,:previous,:owner)
                """),
                {
                    "id": row["id"],
                    "actor": actor.id,
                    "previous": row["owner_id"],
                    "owner": fields.owner_id,
                },
            )


@router.get("/{customer_id}/handoffs")
def handoff_history(
    customer_id: UUID,
    session: SessionCookie = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[HandoffRecord]:
    """Show ownership history to administrators."""
    with database().begin() as connection:
        actor = current_account(connection, session)
        require_admin(actor)
        owned_customer(connection, customer_id, actor, lock=True)
        rows = connection.execute(
            text("""
                SELECT h.id, p.display_name AS previous_owner, n.display_name AS owner,
                    a.display_name AS actor, h.created_at
                FROM customer_handoffs AS h
                LEFT JOIN accounts AS p ON p.id=h.previous_owner_id
                JOIN accounts AS n ON n.id=h.owner_id
                JOIN accounts AS a ON a.id=h.actor_id
                WHERE h.customer_id=:id ORDER BY h.created_at DESC,h.id DESC
                LIMIT 25 OFFSET :offset
            """),
            {"id": customer_id, "offset": offset},
        ).mappings()
        return [HandoffRecord.model_validate(row) for row in rows]

class ContactPreference(BaseModel):
    email: EmailStr
    stopped: bool


@router.get("/{customer_id}/contact-preferences")
def contact_preferences(customer_id: UUID, session: SessionCookie = None) -> dict[str, bool]:
    with database().connect() as connection:
        actor = current_account(connection, session)
        owned_customer(connection, customer_id, actor)
        rows = connection.execute(text("""
            SELECT lower(c.email),COALESCE(p.stopped,false)
            FROM customer_contacts c LEFT JOIN mail_contact_preferences p ON p.address_key=lower(c.email)
            WHERE c.customer_id=:id AND c.email <> ''
        """), {"id": customer_id})
        return {email: stopped for email, stopped in rows}


@router.put("/{customer_id}/contact-preferences")
def update_contact_preference(customer_id: UUID, fields: ContactPreference,
                              session: SessionCookie = None, csrf: CsrfHeader = None) -> ContactPreference:
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        customer = owned_customer(connection, customer_id, actor, lock=True)
        if not any(c.email.lower() == fields.email.lower() for c in customer.contacts):
            raise HTTPException(404, "Customer contact not found")
        lock_contact_address(connection, fields.email)
        if not fields.stopped and actor.role != "admin":
            raise HTTPException(403, "Ask an administrator to resume contact")
        connection.execute(text("""
            INSERT INTO mail_contact_preferences(address_key,stopped,actor_id)
            VALUES(lower(:email),:stopped,:actor)
            ON CONFLICT(address_key) DO UPDATE SET stopped=EXCLUDED.stopped,actor_id=EXCLUDED.actor_id,updated_at=now()
        """), fields.model_dump() | {"actor": actor.id})
    return fields


class CustomerReminder(BaseModel):
    version: Annotated[int, Field(ge=1)]
    next_follow_up: AwareDatetime | None


@router.put("/{customer_id}/reminder")
def set_customer_reminder(customer_id: UUID, fields: CustomerReminder,
                          session: SessionCookie = None, csrf: CsrfHeader = None) -> Customer:
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        if actor.role != "employee":
            raise HTTPException(403, "Employee required")
        current = owned_customer(connection, customer_id, actor, lock=True)
        if current.version != fields.version:
            raise HTTPException(409, "Customer has changed")
        connection.execute(text("""
            UPDATE customers SET next_follow_up=:next_follow_up,version=version+1 WHERE id=:id
        """), {"id": customer_id, "next_follow_up": fields.next_follow_up})
        return owned_customer(connection, customer_id, actor)


class CustomerMail(BaseModel):
    id: UUID
    direction: Literal["received", "sent"]
    subject: str
    address: str
    at: datetime


@router.get("/{customer_id}/mail")
def customer_mail(customer_id: UUID, offset: Annotated[int, Query(ge=0)] = 0,
                  session: SessionCookie = None) -> list[CustomerMail]:
    with database().connect() as connection:
        actor = current_account(connection, session)
        if actor.role != "employee":
            raise HTTPException(403, "Employee required")
        owned_customer(connection, customer_id, actor)
        rows = connection.execute(text("""
            SELECT id,direction,subject,address,at FROM (
                SELECT i.id,'received' AS direction,i.subject,i.sender AS address,i.received_at AS at
                FROM inbox_messages i
                WHERE i.account_id=:actor AND EXISTS (
                    SELECT 1 FROM customers c JOIN customer_contacts p ON p.customer_id=c.id
                    WHERE c.id=:id AND c.owner_id=:actor AND lower(p.email)=lower(i.sender)
                )
                UNION ALL
                SELECT b.id,'sent' AS direction,d.subject,d.recipient AS address,d.finished_at AS at
                FROM mail_batches b JOIN mail_deliveries d ON d.batch_id=b.id
                JOIN customers c ON c.id=d.customer_id
                WHERE b.account_id=:actor AND c.id=:id AND c.owner_id=:actor AND d.status='sent'
            ) threads ORDER BY at DESC,id,address LIMIT 26 OFFSET :offset
        """), {"actor": actor.id, "id": customer_id, "offset": offset}).mappings()
        return [CustomerMail.model_validate(row) for row in rows]
