"""Read-only migration of historical personal-workbench customers."""

import hashlib
import json
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .accounts import Account
from .customer_models import Contact, CustomerFields, CustomerTag
from .customers import canonical, insert_customer
from .database import database


class MigrationError(Exception):
    """Migration input or authorization is invalid."""


class LegacyRecord(BaseModel):
    """Preserve source fields and optionally parse a team customer."""

    model_config = ConfigDict(frozen=True)

    id: int
    owner: str
    original: dict[str, str | int | float | None]
    tags: tuple[str, ...]
    events: tuple[dict[str, str | int | float | None], ...]
    fields: CustomerFields | None


class Mapping(BaseModel):
    """Default owner with explicit optional per-record overrides."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    admin: str
    default_owner: str = ""
    overrides: dict[int, str] = Field(default_factory=dict)
    source_time_zone: str


class Summary(BaseModel):
    """Return only row disposition and the snapshot fingerprint."""

    model_config = ConfigDict(frozen=True)

    id: int
    owner: str
    company: str
    market: str
    status: Literal["ready", "invalid", "conflict", "imported", "already_imported"]


def stamp(value: str, zone: ZoneInfo) -> datetime | None:
    """Translate old naive or zoned dates without losing their original string."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (
        parsed.replace(tzinfo=zone).astimezone(UTC)
        if parsed.tzinfo is None
        else parsed.astimezone(UTC)
    )


def legacy_customer(row: sqlite3.Row, zone: ZoneInfo, tags: tuple[str, ...]) -> CustomerFields | None:
    """Map supported fields and preserve unsupported ones separately."""
    values = dict(row)
    name = str(values.get("name") or "").strip()
    email = str(values.get("email") or "").strip()
    phone = str(values.get("phone") or values.get("whatsapp") or "").strip()
    try:
        contact = (
            Contact(name=name or email or phone, email=email, phone=phone)
            if any((name, email, phone))
            else None
        )
    except ValidationError:
        contact = Contact(name=(name or phone or "历史联系人")[:150], phone=phone[:80])
    labels: dict[str, str] = {}
    validator = TypeAdapter(CustomerTag)
    for value in tags:
        try:
            label = validator.validate_python(value)
        except ValidationError:
            continue
        labels.setdefault(label.casefold(), label)
    try:
        return CustomerFields(
            company=str(values.get("company") or name).strip(),
            market=str(values.get("country") or "").strip(),
            contacts=(contact,) if contact else (),
            notes=str(values.get("notes") or "")[:8000],
            next_follow_up=stamp(str(values.get("next_follow_up_at") or ""), zone),
            tags=tuple(labels.values())[:20],
        )
    except ValidationError:
        return None


def read_legacy(path: Path, mapping: Mapping) -> tuple[LegacyRecord, ...]:
    """Use one read-only SQLite snapshot for customers, tags and events."""
    zone = ZoneInfo(mapping.source_time_zone)
    with closing(
        sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)
    ) as source:
        source.row_factory = sqlite3.Row
        source.execute("PRAGMA query_only=ON")
        source.execute("BEGIN")
        names = {
            row[0]
            for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "customers" not in names:
            raise MigrationError("The source is missing the customers table")
        tags = defaultdict(list)
        if "customer_tags" in names:
            for item in source.execute(
                "SELECT customer_id,tag FROM customer_tags ORDER BY id"
            ):
                tags[item["customer_id"]].append(item["tag"])
        events = defaultdict(list)
        if "customer_events" in names:
            for item in source.execute("SELECT * FROM customer_events ORDER BY id"):
                events[item["customer_id"]].append(dict(item))
        return tuple(
            LegacyRecord(
                id=row["id"],
                owner=mapping.overrides.get(row["id"], mapping.default_owner),
                original=dict(row),
                tags=tuple(tags[row["id"]]),
                events=tuple(events[row["id"]]),
                fields=legacy_customer(row, zone, tuple(tags[row["id"]])),
            )
            for row in source.execute("SELECT * FROM customers ORDER BY id")
        )


def find_account(
    connection: Connection, login: str, role: str, *, lock: bool
) -> Account | None:
    """Resolve an enabled target account and optionally serialize deactivation."""
    row = (
        connection.execute(
            text(f"""
            SELECT id,login_name,display_name,role,is_active FROM accounts
            WHERE login_name=:login AND role=:role AND is_active {"FOR UPDATE" if lock else ""}
        """),
            {"login": login, "role": role},
        )
        .mappings()
        .one_or_none()
    )
    return Account.model_validate(row) if row else None


def migrate(
    connection: Connection,
    records: tuple[LegacyRecord, ...],
    mapping: Mapping,
    source_hash: str,
    *,
    commit: bool,
) -> list[Summary]:
    """Validate the owner mapping and serialize imports in normalized company order."""
    if commit:
        connection.execute(text("SELECT pg_advisory_xact_lock(54017624)"))
    admin = find_account(connection, mapping.admin, "admin", lock=commit)
    if admin is None:
        raise MigrationError("An enabled administrator is required")
    owners = {
        login: find_account(connection, login, "employee", lock=commit)
        for login in sorted({row.owner for row in records})
    }
    zone = ZoneInfo(mapping.source_time_zone)
    summaries = []
    seen: set[tuple[str, str]] = set()
    ordered = sorted(
        records,
        key=lambda row: (
            (
                canonical(row.fields.company),
                canonical(row.fields.market),
                row.id,
            )
            if row.fields
            else ("", "", row.id)
        ),
    )
    for row in ordered:
        fields, employee = row.fields, owners[row.owner]
        values = {
            "id": row.id,
            "owner": row.owner,
            "company": fields.company if fields else "",
            "market": fields.market if fields else "",
        }
        key = (
            (canonical(fields.company), canonical(fields.market))
            if fields
            else ("", "")
        )
        already = connection.execute(
            text(
                "SELECT 1 FROM legacy_customer_imports WHERE source_hash=:source AND legacy_id=:id"
            ),
            {"source": source_hash, "id": row.id},
        ).scalar_one_or_none()
        if already is not None:
            summaries.append(Summary(**values, status="already_imported"))
            continue
        if (
            fields is None
            or employee is None
            or not all(key)
            or len(key[0]) > 500
            or len(key[1]) > 200
        ):
            summaries.append(Summary(**values, status="invalid"))
            continue
        exists = connection.execute(
            text(
                "SELECT 1 FROM customers WHERE company_key=:company AND market_key=:market"
            ),
            {"company": key[0], "market": key[1]},
        ).scalar_one_or_none()
        if key in seen or exists is not None:
            summaries.append(Summary(**values, status="conflict"))
            continue
        seen.add(key)
        if not commit:
            summaries.append(Summary(**values, status="ready"))
            continue
        try:
            customer = insert_customer(connection, employee, fields)
        except HTTPException as error:
            if error.status_code != 409:
                raise
            summaries.append(Summary(**values, status="conflict"))
            continue
        for event in row.events:
            when = stamp(
                str(event.get("event_at") or event.get("created_at") or ""), zone
            )
            body = str(event.get("content") or "").strip()
            if body and when is not None:
                connection.execute(
                    text("""
                        INSERT INTO customer_follow_ups(id,customer_id,actor_id,body,created_at)
                        VALUES(:id,:customer,:actor,:body,:date)
                    """),
                    {
                        "id": uuid4(),
                        "customer": customer.id,
                        "actor": admin.id,
                        "body": body[:8000],
                        "date": when,
                    },
                )
        connection.execute(
            text("""
                INSERT INTO legacy_customer_imports(source_hash,legacy_id,customer_id,admin_id,original)
                VALUES(:source,:legacy,:customer,:actor,CAST(:original AS jsonb))
            """),
            {
                "source": source_hash,
                "legacy": row.id,
                "customer": customer.id,
                "actor": admin.id,
                "original": json.dumps(
                    {"customer": row.original, "tags": row.tags, "events": row.events}
                ),
            },
        )
        summaries.append(Summary(**values, status="imported"))
    return sorted(summaries, key=lambda item: item.id)


def execute(
    path: Path, mapping: Mapping, expected: str | None
) -> tuple[str, list[Summary]]:
    """Bind confirmation to the exact source contents and owner mapping."""
    records = read_legacy(path, mapping)
    source_data = [
        row.model_dump(mode="json", exclude={"fields", "owner"}) for row in records
    ]
    source_hash = hashlib.sha256(
        json.dumps(source_data, sort_keys=True).encode()
    ).hexdigest()
    fingerprint = hashlib.sha256(
        (source_hash + mapping.model_dump_json()).encode()
    ).hexdigest()
    if expected is not None and expected != fingerprint:
        raise MigrationError(
            "The source or owner mapping changed; create a fresh preview"
        )
    with database().begin() as connection:
        results = migrate(
            connection, records, mapping, source_hash, commit=expected is not None
        )
    return fingerprint, results


def main() -> int:
    """Preview or explicitly confirm a historical migration from the host."""
    args = sys.argv[1:]
    match args:
        case ["preview", source, map_path]:
            expected = None
        case ["confirm", source, map_path, digest]:
            expected = digest
        case _:
            sys.stderr.write(
                "Usage: legacy_import preview SOURCE.sqlite MAPPING.json | "
                "confirm SOURCE.sqlite MAPPING.json PREVIEW_SHA256\n"
            )
            return 2
    try:
        mapping = Mapping.model_validate_json(Path(map_path).read_bytes())
        fingerprint, rows = execute(Path(source), mapping, expected)
    except (
        MigrationError,
        OSError,
        sqlite3.Error,
        ValidationError,
        ZoneInfoNotFoundError,
    ) as error:
        sys.stderr.write(f"Historical migration failed: {error}\n")
        return 1
    sys.stdout.write(
        json.dumps(
            {"fingerprint": fingerprint, "rows": [item.model_dump() for item in rows]},
            ensure_ascii=False,
        )
        + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
