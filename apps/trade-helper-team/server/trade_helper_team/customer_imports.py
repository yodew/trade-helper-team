"""Customer import preview, confirmation and scoped export."""

import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from anyio import to_thread
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy import text

from .accounts import Account, CsrfHeader, SessionCookie, current_account
from .customer_models import Contact, CustomerFields, normalize_tag
from .customer_sheets import (
    MAX_COLUMNS,
    MAX_FILE_BYTES,
    SheetFormat,
    encode_sheet,
    read_sheet,
    safe_cell,
)
from .customers import TAG_FILTER, canonical, customer_values, duplicate_suggestions, insert_customer
from .database import database

router = APIRouter(prefix="/api/v1/customer-files")
ColumnIndex = Annotated[int, Field(ge=0, lt=MAX_COLUMNS)]
IMPORT_HEADER = ("公司", "市场", "联系人", "邮箱", "电话", "备注", "标签")


class ColumnMapping(BaseModel):
    """Indices explicitly chosen by the employee, counted from zero."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    company: ColumnIndex
    market: ColumnIndex
    contact: ColumnIndex | None = None
    email: ColumnIndex | None = None
    phone: ColumnIndex | None = None
    notes: ColumnIndex | None = None
    tags: ColumnIndex | None = None


class PreviewRow(BaseModel):
    """One input line and its validation outcome."""

    model_config = ConfigDict(frozen=True)

    row: int
    data: CustomerFields | None = None
    possible_duplicate: bool = False
    status: Literal["ready", "invalid", "duplicate"]


class Preview(BaseModel):
    """A snapshot for review before import."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    rows: tuple[PreviewRow, ...]


class RowResult(BaseModel):
    """One confirmation outcome."""

    model_config = ConfigDict(frozen=True)

    row: int
    status: Literal["created", "skipped", "duplicate"]


def employee_account(session: str | None, csrf: str | None) -> Account:
    """Authorize imports before accepting a request body."""
    with database().connect() as connection:
        actor = current_account(connection, session, csrf, write=True)
        if actor.role != "employee":
            raise HTTPException(403, "Employee required")
        return actor


async def upload_bytes(request: Request) -> bytes:
    """Read a small spreadsheet within the configured import limit."""
    collected = bytearray()
    async for chunk in request.stream():
        if len(collected) + len(chunk) > MAX_FILE_BYTES:
            raise HTTPException(413, "Spreadsheet exceeds 2 MiB")
        collected.extend(chunk)
    return bytes(collected)


@router.post("/columns")
async def columns(
    request: Request,
    filename: Annotated[str, Query(max_length=200)],
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> list[str]:
    """Read the column titles for the mapping UI."""
    await to_thread.run_sync(employee_account, session, csrf)
    records = await to_thread.run_sync(
        read_sheet, await upload_bytes(request), filename
    )
    if not records:
        raise HTTPException(422, "Spreadsheet is empty")
    return records[0]


@router.post("/preview", status_code=201)
async def preview_import(
    request: Request,
    filename: Annotated[str, Query(max_length=200)],
    mapping: Annotated[str, Query(max_length=512)],
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Preview:
    """Parse mapped rows, report conflicts and save exactly what was previewed."""
    actor = await to_thread.run_sync(employee_account, session, csrf)
    try:
        fields = ColumnMapping.model_validate_json(mapping)
    except ValidationError:
        raise HTTPException(422, "Column mapping is invalid") from None
    records = await to_thread.run_sync(
        read_sheet, await upload_bytes(request), filename
    )
    if not records or max(
        value for value in fields.model_dump().values() if value is not None
    ) >= len(records[0]):
        raise HTTPException(422, "Column mapping is outside the spreadsheet")
    if not any(any(value.strip() for value in row) for row in records[1:]):
        raise HTTPException(422, "Spreadsheet has no customer rows")
    return await to_thread.run_sync(persist_preview, records, fields, actor)


def value_at(row: list[str], position: int | None) -> str:
    """Return a mapped cell or blank for an unmapped/missing cell."""
    if position is None or position >= len(row):
        return ""
    return row[position]


def persist_preview(
    records: list[list[str]], fields: ColumnMapping, actor: Account
) -> Preview:
    """Store parsed records and duplicate statuses without exposing other owners."""
    preview_id = uuid4()
    seen: set[tuple[str, str]] = set()
    results: list[PreviewRow] = []
    with database().begin() as connection:
        for row_number, row in enumerate(records[1:], start=2):
            if not any(value.strip() for value in row):
                continue
            try:
                name = value_at(row, fields.contact)
                email = value_at(row, fields.email)
                phone = value_at(row, fields.phone)
                contacts = (
                    (Contact(name=name or "商务联系人", email=email, phone=phone),)
                    if any((name, email, phone))
                    else ()
                )
                customer = CustomerFields(
                    company=value_at(row, fields.company),
                    market=value_at(row, fields.market),
                    notes=value_at(row, fields.notes),
                    contacts=contacts,
                    tags=tuple(
                        tag.strip() for tag in value_at(row, fields.tags).replace("；", ";").split(";")
                        if tag.strip()
                    ),
                )
                normalized = customer_values(customer)
            except (ValidationError, HTTPException):
                results.append(PreviewRow(row=row_number, status="invalid"))
                continue
            key = (canonical(customer.company), canonical(customer.market))
            exists = connection.execute(
                text(
                    "SELECT 1 FROM customers WHERE company_key=:company_key AND market_key=:market_key"
                ),
                {
                    "company_key": normalized["company_key"],
                    "market_key": normalized["market_key"],
                },
            ).scalar_one_or_none()
            duplicate = key in seen or exists is not None
            seen.add(key)
            results.append(
                PreviewRow(
                    row=row_number,
                    data=customer,
                    status="duplicate" if duplicate else "ready",
                    possible_duplicate=not duplicate and bool(duplicate_suggestions(
                        connection, actor, customer.company, customer.market,
                        customer.contacts[0].email if customer.contacts else "",
                    )),
                )
            )
        response = Preview(id=preview_id, rows=tuple(results))
        connection.execute(
            text("""
                INSERT INTO customer_imports(id,owner_id,expires_at,rows)
                VALUES (:id,:owner,:expires,CAST(:rows AS jsonb))
            """),
            {
                "id": preview_id,
                "owner": actor.id,
                "expires": datetime.now(UTC) + timedelta(minutes=30),
                "rows": json.dumps([row.model_dump(mode="json") for row in results]),
            },
        )
    return response


@router.post("/{preview_id}/confirm")
def confirm_import(
    preview_id: UUID, session: SessionCookie = None, csrf: CsrfHeader = None
) -> list[RowResult]:
    """Confirm an owned preview once and report new conflicts row by row."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        if actor.role != "employee":
            raise HTTPException(403, "Employee required")
        record = (
            connection.execute(
                text("""
                SELECT rows,result,expires_at > now() AS valid FROM customer_imports
                WHERE id=:id AND owner_id=:owner FOR UPDATE
            """),
                {"id": preview_id, "owner": actor.id},
            )
            .mappings()
            .one_or_none()
        )
        if record is None or (not record["valid"] and record["result"] is None):
            raise HTTPException(404, "Import preview missing or expired")
        if record["result"] is not None:
            return TypeAdapter(list[RowResult]).validate_python(record["result"])
        rows = TypeAdapter(list[PreviewRow]).validate_python(record["rows"])
        results = {row.row: RowResult(row=row.row, status="skipped") for row in rows}
        ready = sorted(
            (row for row in rows if row.status == "ready" and row.data is not None),
            key=lambda row: (
                (canonical(row.data.company), canonical(row.data.market))
                if row.data
                else ("", "")
            ),
        )
        for row in ready:
            if row.data is None:
                continue
            try:
                insert_customer(connection, actor, row.data)
            except HTTPException as error:
                if error.status_code != 409:
                    raise
                results[row.row] = RowResult(row=row.row, status="duplicate")
            else:
                results[row.row] = RowResult(row=row.row, status="created")
        ordered = list(results.values())
        connection.execute(
            text(
                "UPDATE customer_imports SET result=CAST(:result AS jsonb) WHERE id=:id"
            ),
            {
                "id": preview_id,
                "result": json.dumps([row.model_dump() for row in ordered]),
            },
        )
        return ordered


def spreadsheet_response(content: bytes, file_format: SheetFormat, name: str) -> Response:
    """Return a spreadsheet download without caching employee files."""
    media_type = (
        "text/csv; charset=utf-8"
        if file_format == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name}.{file_format}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/template")
def customer_template(file_format: SheetFormat = "xlsx", session: SessionCookie = None) -> Response:
    """Download a blank input sheet containing the supported column names."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        if actor.role != "employee":
            raise HTTPException(403, "Employee required")
    return spreadsheet_response(
        encode_sheet([list(IMPORT_HEADER)], file_format), file_format, "customer-import-template"
    )


@router.get("/export")
def export_customers(
    file_format: SheetFormat = "xlsx", session: SessionCookie = None,
    tag: Annotated[str, Query(max_length=40)] = "",
) -> Response:
    """Export only the caller's customer rows and record the operation."""
    header = ["公司", "市场", "阶段", "联系人", "邮箱", "电话", "备注", "下次跟进", "标签"]
    with database().begin() as connection:
        actor = current_account(connection, session)
        if actor.role != "employee":
            raise HTTPException(403, "Employee required")
        rows = connection.execute(
            text(f"""
                SELECT c.company,c.market,c.stage,COALESCE(p.name,''),COALESCE(p.email,''),
                    COALESCE(p.phone,''),c.notes,COALESCE(c.next_follow_up::text,''),
                    COALESCE((SELECT string_agg(t.label, '；' ORDER BY t.tag_key)
                        FROM customer_tags AS t WHERE t.customer_id=c.id),'')
                FROM customers AS c LEFT JOIN customer_contacts AS p ON p.customer_id=c.id
                WHERE c.owner_id=:actor AND {TAG_FILTER} ORDER BY c.company_key,c.id,p.ordinal
            """),
            {"actor": actor.id, "tag_key": normalize_tag(tag).casefold()},
        )
        values = [[str(value) for value in row] for row in rows]
        for row in values:
            if safe_cell(row[-1]) != row[-1]:
                row[-1] = "；" + row[-1]
        content = encode_sheet([header, *values], file_format)
        connection.execute(
            text(
                "INSERT INTO customer_exports(actor_id,row_count) VALUES (:actor,:count)"
            ),
            {"actor": actor.id, "count": len(values)},
        )
    return spreadsheet_response(content, file_format, "customers")
