"""Public and employee-private resource access."""

from base64 import b64decode
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from anyio import Path as AsyncPath
from anyio import to_thread
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from .accounts import Account, CsrfHeader, SessionCookie, current_account, require_admin
from .database import database
from .inbox_preview import resource_preview
from .resource_storage import MediaType, resource_path, store_upload

router = APIRouter(prefix="/api/v1/resources")
Visibility = Literal["public", "private"]
Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
        pattern=r"^[^\x00-\x1f\x7f/\\]+$",
    ),
]
Category = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000, pattern=r"^[^\x00]*$")]


class ResourceFields(BaseModel):
    """Editable resource information."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Name
    category: Category = ""
    description: Description = ""


class Resource(ResourceFields):
    """Metadata exposed to authorized users."""

    id: UUID
    visibility: Visibility
    media_type: MediaType
    size_bytes: int
    sha256: str


class ResourceCategory(BaseModel):
    """An active category and the number of files that the caller can see."""

    name: str
    count: int


class CategoryChange(BaseModel):
    """Move a selection within one library."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    visibility: Visibility
    ids: Annotated[frozenset[UUID], Field(min_length=1, max_length=100)]
    category: Category


def authorize_upload(
    session: str | None, csrf: str | None, visibility: Visibility
) -> Account:
    """Check identity before accepting a file body."""
    with database().connect() as connection:
        account = current_account(connection, session, csrf, write=True)
        if visibility == "public":
            require_admin(account)
        return account


def register_resource(
    session: str | None,
    csrf: str | None,
    resource: Resource,
    uploader: Account,
    replaces: UUID | None,
    description_supplied: bool,
) -> Resource:
    """Commit metadata and any public audit record together."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        if actor.id != uploader.id:
            raise HTTPException(401, "Sign in required")
        if resource.visibility == "public":
            require_admin(actor)
        if replaces is not None:
            replaced = connection.execute(
                text("""
                    UPDATE resources SET archived = true
                    WHERE id = :id AND visibility = 'public' AND NOT archived
                    RETURNING description
                """),
                {"id": replaces},
            ).scalar_one_or_none()
            if replaced is None:
                raise HTTPException(404, "Public resource not found")
            audit_resource(connection, actor.id, replaces, "replace")
            if not description_supplied:
                resource = resource.model_copy(update={"description": replaced})
        fields = resource.model_dump()
        fields["owner_id"] = actor.id if resource.visibility == "private" else None
        connection.execute(
            text("""
                INSERT INTO resources (id, visibility, owner_id, name, category, description, media_type, size_bytes, sha256)
                VALUES (:id, :visibility, :owner_id, :name, :category, :description, :media_type, :size_bytes, :sha256)
            """),
            fields,
        )
        if resource.visibility == "public":
            audit_resource(connection, actor.id, resource.id, "upload")
        return resource


def audit_resource(
    connection: Connection, actor_id: UUID, resource_id: UUID, action: str
) -> None:
    """Record a public resource change."""
    connection.execute(
        text("""
            INSERT INTO resource_audit (actor_id, resource_id, action)
            VALUES (:actor, :resource, :action)
        """),
        {"actor": actor_id, "resource": resource_id, "action": action},
    )


@router.post("", status_code=201)
async def upload(
    request: Request,
    visibility: Visibility,
    name: Annotated[Name, Query()],
    category: Annotated[Category, Query()] = "",
    replaces: UUID | None = None,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Resource:
    """Create a resource from a raw binary request body."""
    if replaces is not None and visibility != "public":
        raise HTTPException(422, "Only public resources can be replaced")
    actor = await to_thread.run_sync(authorize_upload, session, csrf, visibility)
    encoded_description = request.headers.get("X-Resource-Description")
    try:
        if encoded_description is not None and len(encoded_description) > 5400:
            raise ValueError
        description = TypeAdapter(Description).validate_python(
            b64decode(encoded_description, validate=True).decode("utf-8")
            if encoded_description is not None else ""
        )
    except ValueError:
        raise HTTPException(422, "Invalid resource description") from None
    resource_id = uuid4()
    path = resource_path(resource_id)
    media_type, size, digest = await store_upload(request, path)
    resource = Resource(
        id=resource_id,
        visibility=visibility,
        name=name,
        category=category,
        description=description,
        media_type=media_type,
        size_bytes=size,
        sha256=digest,
    )
    try:
        return await to_thread.run_sync(
            register_resource, session, csrf, resource, actor, replaces, encoded_description is not None
        )
    except HTTPException:
        await AsyncPath(path).unlink(missing_ok=True)
        raise


@router.get("")
def list_resources(
    visibility: Visibility,
    session: SessionCookie = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
    search: Annotated[str, Query(max_length=200)] = "",
    category: Annotated[Category | None, Query()] = None,
) -> list[Resource]:
    """List resources visible in the requested library."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        rows = connection.execute(
            text("""
                SELECT id, visibility, name, category, description, media_type, size_bytes, sha256
                FROM resources WHERE visibility = :visibility AND NOT archived
                    AND (visibility = 'public' OR owner_id = :actor)
                    AND (CAST(:category AS text) IS NULL OR lower(btrim(category))=lower(:category))
                    AND (strpos(lower(name), lower(:search)) > 0
                        OR strpos(lower(category), lower(:search)) > 0)
                ORDER BY name, id LIMIT :limit OFFSET :offset
            """),
            {
                "visibility": visibility,
                "actor": actor.id,
                "limit": limit,
                "offset": offset,
                "search": search,
                "category": category,
            },
        ).mappings()
        return [Resource.model_validate(row) for row in rows]


@router.get("/categories")
def list_categories(visibility: Visibility, session: SessionCookie = None) -> list[ResourceCategory]:
    """Count only active files in the caller's chosen library."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        rows = connection.execute(
            text("""
                SELECT min(btrim(category)) AS name, count(*) AS count
                FROM resources WHERE visibility=:visibility AND NOT archived
                    AND (visibility='public' OR owner_id=:actor)
                GROUP BY lower(btrim(category))
                ORDER BY lower(btrim(category))
            """),
            {"visibility": visibility, "actor": actor.id},
        ).mappings()
        return [ResourceCategory.model_validate(row) for row in rows]


@router.get("/metadata")
def selected_resources(
    # Up to two thumbnails for each of 25 drafts. Sending is still limited to 12 files.
    ids: Annotated[list[UUID], Query(min_length=1, max_length=50)],
    session: SessionCookie = None,
) -> list[Resource]:
    """Resolve saved attachment references independently of the current page."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        rows = connection.execute(
            text("""
                SELECT id,visibility,name,category,description,media_type,size_bytes,sha256
                FROM resources WHERE id IN :ids AND NOT archived
                    AND (visibility='public' OR owner_id=:actor)
            """).bindparams(bindparam("ids", expanding=True)),
            {"ids": ids, "actor": actor.id},
        ).mappings()
        return [Resource.model_validate(row) for row in rows]


@router.patch("/categories", status_code=204)
def change_categories(
    fields: CategoryChange, session: SessionCookie = None, csrf: CsrfHeader = None,
) -> None:
    """Reclassify the full selection or reject it without making partial changes."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        if fields.visibility == "public":
            require_admin(actor)
        changed = connection.execute(
            text("""
                UPDATE resources SET category=:category WHERE id IN (
                    SELECT id FROM resources WHERE id IN :ids AND visibility=:visibility
                        AND NOT archived AND (visibility='public' OR owner_id=:actor)
                    ORDER BY id FOR UPDATE
                ) RETURNING id
            """).bindparams(bindparam("ids", expanding=True)),
            {"category": fields.category, "ids": list(fields.ids),
             "visibility": fields.visibility, "actor": actor.id},
        ).scalars().all()
        if len(changed) != len(fields.ids):
            raise HTTPException(404, "Selected resources are unavailable")
        if fields.visibility == "public":
            for resource_id in changed:
                audit_resource(connection, actor.id, resource_id, "edit")


def resource_file(resource_id: UUID, session: SessionCookie) -> tuple[Path, str, str]:
    """Authorize downloads without disclosing another employee's resource."""
    with database().connect() as connection:
        actor = current_account(connection, session)
        row = (
            connection.execute(
                text("""
                SELECT name, media_type FROM resources WHERE id = :id AND NOT archived
                    AND (visibility = 'public' OR owner_id = :actor)
            """),
                {"id": resource_id, "actor": actor.id},
            )
            .mappings()
            .one_or_none()
        )
    path = resource_path(resource_id)
    if row is None or not path.is_file():
        raise HTTPException(404, "Resource not found")
    return path, row["name"], row["media_type"]


@router.get("/{resource_id}/preview")
def preview_file(
    resource_id: UUID,
    page: Annotated[int, Query(ge=1)] = 1,
    thumbnail: bool = False,
    session: SessionCookie = None,
) -> Response:
    path, _, media_type = resource_file(resource_id, session)
    return resource_preview(path, media_type, page, thumbnail)


@router.get("/{resource_id}/file")
def download(
    resource_id: UUID, session: SessionCookie = None, preview: bool = False
) -> FileResponse:
    path, name, media_type = resource_file(resource_id, session)
    if preview and media_type not in {"image/png", "image/jpeg"}:
        raise HTTPException(415, "This resource cannot be previewed inline")
    return FileResponse(
        path,
        media_type=media_type,
        filename=name,
        content_disposition_type="inline" if preview else "attachment",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def change_resource(
    resource_id: UUID,
    fields: ResourceFields | None,
    session: str | None,
    csrf: str | None,
) -> Resource:
    """Restrict changes to the owner or the administrator of public resources."""
    with database().begin() as connection:
        actor = current_account(connection, session, csrf, write=True)
        row = (
            connection.execute(
                text("""
                UPDATE resources SET archived = :archived,
                    name = coalesce(:name, name), category = coalesce(:category, category),
                    description = coalesce(:description, description)
                WHERE id = :id AND NOT archived
                    AND (owner_id = :actor OR (visibility = 'public' AND :admin))
                RETURNING id, visibility, name, category, description, media_type, size_bytes, sha256
            """),
                {
                    "id": resource_id,
                    "actor": actor.id,
                    "admin": actor.role == "admin",
                    "archived": fields is None,
                    "name": fields.name if fields else None,
                    "category": fields.category if fields else None,
                    "description": fields.description if fields and "description" in fields.model_fields_set else None,
                },
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise HTTPException(404, "Resource not found")
        result = Resource.model_validate(row)
        if result.visibility == "public":
            audit_resource(
                connection,
                actor.id,
                resource_id,
                "archive" if fields is None else "edit",
            )
        return result


@router.patch("/{resource_id}")
def edit(
    resource_id: UUID,
    fields: ResourceFields,
    session: SessionCookie = None,
    csrf: CsrfHeader = None,
) -> Resource:
    """Rename or reclassify an accessible resource."""
    return change_resource(resource_id, fields, session, csrf)


@router.delete("/{resource_id}", status_code=204)
def archive(
    resource_id: UUID, session: SessionCookie = None, csrf: CsrfHeader = None
) -> None:
    """Remove a resource from active use while retaining its file."""
    change_resource(resource_id, None, session, csrf)
