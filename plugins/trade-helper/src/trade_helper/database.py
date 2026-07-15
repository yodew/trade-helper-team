from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

from .config import configured_path


CUSTOMER_FIELDS = (
    "name", "company", "email", "phone", "whatsapp", "country", "region", "city",
    "source", "stage", "priority", "interested_products", "target_price", "quantity",
    "packaging_requirements", "certification_requirements", "payment_terms", "trade_terms",
    "destination_port", "next_follow_up_at", "notes",
)
APPEND_FIELDS = {"interested_products", "packaging_requirements", "certification_requirements", "notes"}
SEARCH_FIELDS = set(CUSTOMER_FIELDS) - {"interested_products", "packaging_requirements", "certification_requirements"}
COUNTRY_FILTER_GROUPS = (
    {"美国", "美國", "usa", "us", "u.s.", "u.s.a.", "united states", "united states of america", "america"},
    {"英国", "英國", "uk", "u.k.", "united kingdom", "great britain", "britain"},
    {"德国", "德國", "germany", "deutschland"},
    {"法国", "法國", "france"},
    {"加拿大", "canada"},
    {"澳大利亚", "澳大利亞", "澳洲", "australia"},
    {"日本", "japan"},
    {"韩国", "韓國", "south korea", "korea", "republic of korea"},
)
FILTER_VALUE_ALIASES = {
    "stage": {
        "潜在客户": "potential customer", "潛在客戶": "potential customer",
        "新客户": "new customer", "新客戶": "new customer",
        "待跟进": "follow-up needed", "待跟進": "follow-up needed",
        "已报价": "quoted", "已報價": "quoted",
        "样品阶段": "sample sent", "樣品階段": "sample sent", "已寄样": "sample sent", "已寄樣": "sample sent",
        "已成交": "customer", "沉默客户": "inactive", "沉默客戶": "inactive",
    },
    "priority": {
        "高": "high", "高优先级": "high", "高優先級": "high",
        "中": "medium", "中优先级": "medium", "中優先級": "medium",
        "低": "low", "低优先级": "low", "低優先級": "low",
    },
}


class CustomerError(ValueError):
    pass


class AmbiguousCustomerError(CustomerError):
    pass


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def normalize(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(item).strip() for item in value if str(item).strip())
    text = " ".join(str(value).strip().split())
    return text or None


def split_tags(value: Any) -> list[str]:
    values = value if isinstance(value, list) else [value]
    result: list[str] = []
    seen: set[str] = set()
    for item in values:
        if item is None:
            continue
        for part in str(item).replace("，", ",").split(","):
            tag = normalize(part)
            if tag and tag.casefold() not in seen:
                seen.add(tag.casefold())
                result.append(tag)
    return result


def append_unique(existing: str | None, incoming: str | None) -> str | None:
    if not incoming:
        return existing
    if not existing:
        return incoming
    parts = [part.strip() for part in existing.split(" | ") if part.strip()]
    seen = {part.casefold() for part in parts}
    if incoming.casefold() not in seen:
        parts.append(incoming)
    return " | ".join(parts)


def filter_terms(field: str, value: str) -> list[str]:
    """Expand common UI filter aliases while keeping unknown values unchanged."""
    if field == "country":
        folded = value.casefold()
        for group in COUNTRY_FILTER_GROUPS:
            if folded in {item.casefold() for item in group}:
                return sorted(group, key=str.casefold)
    alias = FILTER_VALUE_ALIASES.get(field, {}).get(value)
    return [alias or value]


class CustomerDatabase:
    def __init__(self, path: Path | None = None) -> None:
        self.path = (path or configured_path("customer_db")).expanduser().resolve()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 10000")
        try:
            yield conn
        finally:
            conn.close()

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS customers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT, company TEXT, email TEXT, phone TEXT, whatsapp TEXT,
                    country TEXT, region TEXT, city TEXT, source TEXT, stage TEXT, priority TEXT,
                    interested_products TEXT, target_price TEXT, quantity TEXT,
                    packaging_requirements TEXT, certification_requirements TEXT,
                    payment_terms TEXT, trade_terms TEXT, destination_port TEXT,
                    next_follow_up_at TEXT, notes TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS customer_tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    tag TEXT NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(customer_id, tag)
                );
                CREATE TABLE IF NOT EXISTS customer_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL, content TEXT NOT NULL,
                    event_at TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS send_plans (
                    id TEXT PRIMARY KEY, plan_hash TEXT NOT NULL, confirmation_hash TEXT NOT NULL,
                    status TEXT NOT NULL, attachment_path TEXT NOT NULL, attachment_sha256 TEXT NOT NULL,
                    payload_json TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
                    completed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS email_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plan_id TEXT NOT NULL REFERENCES send_plans(id) ON DELETE CASCADE,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    recipient_email TEXT NOT NULL, message_id TEXT, status TEXT NOT NULL,
                    error TEXT, attempted_at TEXT, sent_at TEXT,
                    UNIQUE(plan_id, customer_id)
                );
                CREATE INDEX IF NOT EXISTS idx_customers_company ON customers(company COLLATE NOCASE);
                CREATE INDEX IF NOT EXISTS idx_customers_country ON customers(country COLLATE NOCASE);
                CREATE INDEX IF NOT EXISTS idx_customers_stage ON customers(stage COLLATE NOCASE);
                CREATE INDEX IF NOT EXISTS idx_customer_tags_tag ON customer_tags(tag COLLATE NOCASE);
                CREATE INDEX IF NOT EXISTS idx_customer_events_at ON customer_events(event_at);
                CREATE INDEX IF NOT EXISTS idx_delivery_status ON email_deliveries(plan_id, status);
                """
            )
            conn.execute(
                "DELETE FROM customer_tags WHERE id NOT IN (SELECT MIN(id) FROM customer_tags GROUP BY customer_id, lower(trim(tag)))"
            )
            for field in ("email", "phone", "whatsapp"):
                try:
                    conn.execute(
                        f"CREATE UNIQUE INDEX IF NOT EXISTS uq_customers_{field}_ci "
                        f"ON customers(lower(trim({field}))) WHERE {field} IS NOT NULL AND trim({field}) <> ''"
                    )
                except sqlite3.IntegrityError:
                    pass
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_customer_tags_ci ON customer_tags(customer_id, lower(trim(tag)))"
            )
            conn.execute("PRAGMA user_version = 2")
            conn.commit()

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
            timestamp = now_iso()
            changed: list[str] = []
            if matches:
                row = matches[0]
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
                values = {**clean, "created_at": timestamp, "updated_at": timestamp}
                fields = list(values)
                conn.execute(
                    f"INSERT INTO customers({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})",
                    tuple(values[field] for field in fields),
                )
                customer_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
                changed = [field for field, value in clean.items() if value]
                action = "inserted"
            added_tags: list[str] = []
            for tag in tags:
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
                conn.execute(
                    "INSERT INTO customer_events(customer_id,event_type,content,event_at,created_at) VALUES (?,?,?,?,?)",
                    (customer_id, event_type, event_content, normalize(data.get("event_at")) or date.today().isoformat(), timestamp),
                )
            conn.commit()
        return {"action": action, "customer_id": customer_id, "changed_fields": changed, "tags_added": added_tags, "customer": self.get(customer_id)}

    def get(self, customer_id: int) -> dict[str, Any]:
        self.initialize()
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone()
            if not row:
                raise CustomerError(f"Customer not found: {customer_id}")
            return self._enrich(conn, row, event_limit=5)

    def update_fields(self, customer_id: int, changes: dict[str, Any], expected_updated_at: str = "") -> dict[str, Any]:
        """Update a known customer by ID with optimistic concurrency protection."""
        allowed = {
            "name", "company", "email", "phone", "whatsapp", "country", "city",
            "stage", "priority", "interested_products", "next_follow_up_at", "notes",
        }
        unknown = sorted(set(changes) - allowed)
        if unknown:
            raise CustomerError("Unsupported customer fields: " + ", ".join(unknown))
        updates = {field: normalize(value) for field, value in changes.items() if field in allowed}
        if not updates:
            return self.get(customer_id)
        if updates.get("email") and "@" not in str(updates["email"]):
            raise CustomerError("Email address is invalid.")
        timestamp = datetime.now().isoformat(sep=" ", timespec="microseconds")
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT updated_at FROM customers WHERE id=?", (customer_id,)).fetchone()
            if not row:
                raise CustomerError(f"Customer not found: {customer_id}")
            if expected_updated_at and row["updated_at"] != expected_updated_at:
                raise CustomerError("Customer record changed after the card was loaded. Refresh the card and try again.")
            updates["updated_at"] = timestamp
            try:
                conn.execute(
                    "UPDATE customers SET " + ", ".join(f"{field}=?" for field in updates) + " WHERE id=?",
                    (*updates.values(), customer_id),
                )
            except sqlite3.IntegrityError as exc:
                raise CustomerError(f"Customer update conflicts with another record: {exc}") from exc
            conn.commit()
        return self.get(customer_id)

    def _enrich(self, conn: sqlite3.Connection, row: sqlite3.Row, event_limit: int = 1) -> dict[str, Any]:
        result = dict(row)
        result["tags"] = [r[0] for r in conn.execute(
            "SELECT tag FROM customer_tags WHERE customer_id=? ORDER BY tag COLLATE NOCASE", (row["id"],)
        ).fetchall()]
        result["events"] = [dict(r) for r in conn.execute(
            "SELECT event_type,content,event_at FROM customer_events WHERE customer_id=? ORDER BY event_at DESC,id DESC LIMIT ?",
            (row["id"], event_limit),
        ).fetchall()]
        return result

    def search(self, filters: dict[str, Any] | None = None, limit: int = 10, offset: int = 0) -> dict[str, Any]:
        self.initialize()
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
            clauses += ["EXISTS (SELECT 1 FROM customer_tags t WHERE t.customer_id=c.id AND lower(t.tag) LIKE lower(?))", "EXISTS (SELECT 1 FROM customer_events e WHERE e.customer_id=c.id AND lower(e.content) LIKE lower(?))"]
            where.append("(" + " OR ".join(clauses) + ")")
            params.extend([f"%{query}%"] * len(clauses))
        predicate = " WHERE " + " AND ".join(where) if where else ""
        with self.connect() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM customers c" + predicate, params).fetchone()[0])
            rows = conn.execute(
                "SELECT c.* FROM customers c" + predicate + " ORDER BY COALESCE(c.next_follow_up_at,'9999-12-31'), c.updated_at DESC, c.id DESC LIMIT ? OFFSET ?",
                (*params, max(1, min(limit, 100)), max(0, offset)),
            ).fetchall()
            return {"total": total, "limit": limit, "offset": offset, "customers": [self._enrich(conn, row) for row in rows]}

    def add_event(self, customer_id: int, event_type: str, content: str, event_at: str | None = None, next_follow_up_at: str | None = None) -> dict[str, Any]:
        self.initialize()
        with self.connect() as conn:
            if not conn.execute("SELECT 1 FROM customers WHERE id=?", (customer_id,)).fetchone():
                raise CustomerError(f"Customer not found: {customer_id}")
            timestamp = now_iso()
            conn.execute(
                "INSERT INTO customer_events(customer_id,event_type,content,event_at,created_at) VALUES (?,?,?,?,?)",
                (customer_id, normalize(event_type), normalize(content), event_at or date.today().isoformat(), timestamp),
            )
            conn.execute(
                "UPDATE customers SET updated_at=?, next_follow_up_at=COALESCE(?,next_follow_up_at) WHERE id=?",
                (timestamp, next_follow_up_at, customer_id),
            )
            conn.commit()
        return self.get(customer_id)
