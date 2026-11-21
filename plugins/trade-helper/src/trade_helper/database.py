from __future__ import annotations

import sqlite3
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any, Iterator

from .config import load_config
from .customer_operations import CustomerEdit, CustomerEvent, append_event, apply_edit, check_revision, insert_customer, record_event
from .customer_time import next_customer_timestamp
from .database_lock import database_lock


from .database_schema import initialize_database, open_database, require_compatible
from .database_values import (
    APPEND_FIELDS, CUSTOMER_FIELDS, AmbiguousCustomerError, CustomerError,
    append_unique, filter_terms, normalize, split_tags,
)
from .database_values import COUNTRY_FILTER_GROUPS as COUNTRY_FILTER_GROUPS
from .database_values import FILTER_VALUE_ALIASES as FILTER_VALUE_ALIASES
from .database_values import SEARCH_FIELDS as SEARCH_FIELDS
from .database_values import now_iso as now_iso


class CustomerDatabase:
    def __init__(self, path: Path | None = None, timezone_name: str | None = None) -> None:
        config = load_config() if path is None else {}
        self.path = (path if path is not None else Path(str(config["customer_db"]))).expanduser().resolve()
        self.timezone_name = timezone_name or str(config.get("business_timezone", "Asia/Shanghai"))

    @contextmanager
    def connect(self, *, read_only: bool = False) -> Iterator[sqlite3.Connection]:
        """Open an existing compatible database without implicit creation or migration."""
        with open_database(self.path, read_only=read_only) as conn:
            with nullcontext() if read_only else database_lock(self.path):
                if read_only:
                    conn.execute("BEGIN")
                require_compatible(conn, self.path, read_only=read_only)
                yield conn

    def initialize(self) -> None:
        """Create a new database; leave every recognized existing database unchanged."""
        initialize_database(self.path)

    def _matches(self, conn: sqlite3.Connection, data: dict[str, Any]) -> list[sqlite3.Row]:
        strong_matches: dict[int, sqlite3.Row] = {}
        for field in ("email", "whatsapp", "phone"):
            value = normalize(data.get(field))
            if value:
                rows = conn.execute(
                    f"SELECT * FROM customers WHERE lower(trim({field})) = lower(trim(?))", (value,)
                ).fetchall()
                strong_matches.update({int(row["id"]): row for row in rows})
        if strong_matches:
            return list(strong_matches.values())
        name = normalize(data.get("name"))
        company = normalize(data.get("company"))
        if name and company:
            return conn.execute(
                "SELECT * FROM customers WHERE lower(trim(name))=lower(trim(?)) AND lower(trim(company))=lower(trim(?))",
                (name, company),
            ).fetchall()
        if company and not name:
            return conn.execute(
                "SELECT * FROM customers WHERE lower(trim(company))=lower(trim(?))", (company,)
            ).fetchall()
        if name and not company:
            return conn.execute(
                "SELECT * FROM customers WHERE lower(trim(name))=lower(trim(?))", (name,)
            ).fetchall()
        return []

    def upsert(self, data: dict[str, Any]) -> dict[str, Any]:
        self.initialize()
        clean = {field: normalize(data.get(field)) for field in CUSTOMER_FIELDS}
        if not any(clean.get(field) for field in ("email", "phone", "whatsapp", "name", "company")):
            raise CustomerError("Provide at least one customer identifier: email, phone, WhatsApp, name, or company.")
        tags = split_tags(data.get("tags"))
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            matches = self._matches(conn, data)
            if len(matches) > 1:
                ids = ", ".join(str(row["id"]) for row in matches)
                raise AmbiguousCustomerError(f"Customer information matches multiple records: {ids}")
            timestamp = next_customer_timestamp(matches[0]["updated_at"] if matches else None)
            changed: list[str] = []
            if matches:
                row = matches[0]
                check_revision(row["updated_at"], data.get("expected_updated_at") or "")
                updates: dict[str, str] = {}
                for field, value in clean.items():
                    if not value:
                        continue
                    merged = append_unique(row[field], value) if field in APPEND_FIELDS else value
                    if merged != row[field]:
                        updates[field] = merged
                if updates:
                    updates["updated_at"] = timestamp
                    conn.execute(
                        "UPDATE customers SET " + ", ".join(f"{key}=?" for key in updates) + " WHERE id=?",
                        (*updates.values(), row["id"]),
                    )
                    changed = [key for key in updates if key != "updated_at"]
                customer_id = int(row["id"])
                action = "updated"
            else:
                if data.get("expected_updated_at"):
                    raise CustomerError("The customer no longer matches the selected identity. Refresh before trying again.")
                customer_id = insert_customer(conn, clean, timestamp)
                changed = [field for field, value in clean.items() if value]
                action = "inserted"
            added_tags: list[str] = []
            for tag in tags:
                if conn.execute(
                    "SELECT 1 FROM customer_tags WHERE customer_id=? AND lower(trim(tag))=lower(trim(?))",
                    (customer_id, tag),
                ).fetchone():
                    continue
                before = conn.total_changes
                conn.execute(
                    "INSERT OR IGNORE INTO customer_tags(customer_id, tag, created_at) VALUES (?, ?, ?)",
                    (customer_id, tag, timestamp),
                )
                if conn.total_changes > before:
                    added_tags.append(tag)
            event_type = normalize(data.get("event_type"))
            event_content = normalize(data.get("event_content"))
            if event_type and event_content:
                append_event(conn, CustomerEvent(customer_id, event_type, event_content, normalize(data.get("event_at")), timezone_name=self.timezone_name))
            elif added_tags:
                conn.execute("UPDATE customers SET updated_at=? WHERE id=?", (timestamp, customer_id))
            customer = self._enrich(conn, conn.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone(), event_limit=5)
            conn.commit()
        return {"action": action, "customer_id": customer_id, "changed_fields": changed, "tags_added": added_tags, "customer": customer}

    def get(self, customer_id: int) -> dict[str, Any]:
        with self.connect(read_only=True) as conn:
            row = conn.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone()
            if not row:
                raise CustomerError(f"Customer not found: {customer_id}")
            return self._enrich(conn, row, event_limit=5)

    def update_fields(self, customer_id: int, changes: dict[str, Any], expected_updated_at: str = "") -> dict[str, Any]:
        """Legacy adapter: new interfaces may use an immutable CustomerEdit directly."""
        updates = tuple((field, normalize(value)) for field, value in changes.items())
        return self.edit(CustomerEdit(customer_id, updates, expected_updated_at))

    def edit(self, request: CustomerEdit) -> dict[str, Any]:
        with self.connect() as conn:
            row = apply_edit(conn, request)
            customer = self._enrich(conn, row, event_limit=5)
            conn.commit()
            return customer

    def _enrich(self, conn: sqlite3.Connection, row: sqlite3.Row, event_limit: int = 1) -> dict[str, Any]:
        # Unknown binary extensions remain available through SQLite and full backups.
        result = {key: row[key] for key in row.keys() if not isinstance(row[key], bytes)}
        result["tags"] = [r[0] for r in conn.execute(
            "SELECT tag FROM customer_tags WHERE customer_id=? ORDER BY tag COLLATE NOCASE", (row["id"],)
        ).fetchall()]
        result["events"] = [dict(r) for r in conn.execute(
            "SELECT event_type,content,event_at FROM customer_events WHERE customer_id=? ORDER BY event_at DESC,id DESC LIMIT ?",
            (row["id"], event_limit),
        ).fetchall()]
        return result

    def search(self, filters: dict[str, Any] | None = None, limit: int = 10, offset: int = 0) -> dict[str, Any]:
        filters = filters or {}
        where: list[str] = []
        params: list[Any] = []
        aliases = {"product": "interested_products", "packaging": "packaging_requirements", "certification": "certification_requirements"}
        for key, raw in filters.items():
            field = aliases.get(key, key)
            value = normalize(raw)
            if not value or field not in set(CUSTOMER_FIELDS):
                continue
            terms = filter_terms(field, value)
            exact = field in {"stage", "priority"} or (field == "country" and len(terms) > 1)
            operator = f"lower(trim(c.{field})) = lower(?)" if exact else f"lower(c.{field}) LIKE lower(?)"
            where.append("(" + " OR ".join(operator for _ in terms) + ")")
            params.extend(terms if exact else (f"%{term}%" for term in terms))
        for tag in split_tags(filters.get("tags") or filters.get("tag")):
            where.append("EXISTS (SELECT 1 FROM customer_tags t WHERE t.customer_id=c.id AND lower(t.tag) LIKE lower(?))")
            params.append(f"%{tag}%")
        query = normalize(filters.get("query"))
        if query:
            fields = ["name", "company", "email", "phone", "whatsapp", "country", "city", "source", "stage", "priority", "interested_products", "notes"]
            clauses = [f"lower(c.{field}) LIKE lower(?)" for field in fields]
            clauses += ["EXISTS (SELECT 1 FROM customer_tags t WHERE t.customer_id=c.id AND lower(t.tag) LIKE lower(?))", "c.id IN (SELECT customer_id FROM customer_events WHERE lower(content) LIKE lower(?))"]
            where.append("(" + " OR ".join(clauses) + ")")
            params.extend([f"%{query}%"] * len(clauses))
        predicate = " WHERE " + " AND ".join(where) if where else ""
        with self.connect(read_only=True) as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM customers c" + predicate, params).fetchone()[0])
            rows = conn.execute(
                "SELECT c.* FROM customers c" + predicate + " ORDER BY COALESCE(c.next_follow_up_at,'9999-12-31'), c.updated_at DESC, c.id DESC LIMIT ? OFFSET ?",
                (*params, max(1, min(limit, 100)), max(0, offset)),
            ).fetchall()
            return {"total": total, "limit": limit, "offset": offset, "customers": [self._enrich(conn, row) for row in rows]}

    def add_event(self, customer_id: int, event_type: str, content: str, event_at: str | None = None, next_follow_up_at: str | None = None, *, expected_updated_at: str = "") -> dict[str, Any]:
        # Keep legacy positional arguments; new interfaces use the typed event request.
        request = CustomerEvent(
            customer_id, normalize(event_type) or "", normalize(content) or "", event_at,
            next_follow_up_at, expected_updated_at, self.timezone_name,
        )
        return self.record_event(request)

    def record_event(self, request: CustomerEvent) -> dict[str, Any]:
        with self.connect() as conn:
            row = record_event(conn, request)
            customer = self._enrich(conn, row, event_limit=5)
            conn.commit()
            return customer
