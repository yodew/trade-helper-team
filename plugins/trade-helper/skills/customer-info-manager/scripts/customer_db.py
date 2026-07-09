#!/usr/bin/env python3
"""Local SQLite customer manager for the customer-info-manager skill."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any


SKILL_DIR = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = SKILL_DIR.parents[1]
PLUGIN_SCRIPTS = PLUGIN_ROOT / "scripts"
if PLUGIN_SCRIPTS.exists() and str(PLUGIN_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(PLUGIN_SCRIPTS))

try:
    from trade_helper_config import path_from_config
except ImportError:
    path_from_config = None


def default_db_path() -> Path:
    if path_from_config is not None:
        return path_from_config("customer_db")
    return SKILL_DIR / "data" / "customers.sqlite"


DEFAULT_DB = default_db_path()

CUSTOMER_FIELDS = [
    "name",
    "company",
    "email",
    "phone",
    "whatsapp",
    "country",
    "region",
    "city",
    "source",
    "stage",
    "priority",
    "interested_products",
    "target_price",
    "quantity",
    "packaging_requirements",
    "certification_requirements",
    "payment_terms",
    "trade_terms",
    "destination_port",
    "next_follow_up_at",
    "notes",
]

APPEND_FIELDS = {
    "interested_products",
    "packaging_requirements",
    "certification_requirements",
    "notes",
}


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def today_iso() -> str:
    return date.today().isoformat()


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            company TEXT,
            email TEXT,
            phone TEXT,
            whatsapp TEXT,
            country TEXT,
            region TEXT,
            city TEXT,
            source TEXT,
            stage TEXT,
            priority TEXT,
            interested_products TEXT,
            target_price TEXT,
            quantity TEXT,
            packaging_requirements TEXT,
            certification_requirements TEXT,
            payment_terms TEXT,
            trade_terms TEXT,
            destination_port TEXT,
            next_follow_up_at TEXT,
            notes TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS customer_tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
            tag TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(customer_id, tag)
        );

        CREATE TABLE IF NOT EXISTS customer_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
            event_type TEXT NOT NULL,
            content TEXT NOT NULL,
            event_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_customers_email ON customers(email);
        CREATE INDEX IF NOT EXISTS idx_customers_company ON customers(company);
        CREATE INDEX IF NOT EXISTS idx_customers_country ON customers(country);
        CREATE INDEX IF NOT EXISTS idx_customers_stage ON customers(stage);
        CREATE INDEX IF NOT EXISTS idx_customers_priority ON customers(priority);
        CREATE INDEX IF NOT EXISTS idx_customer_tags_tag ON customer_tags(tag);
        CREATE INDEX IF NOT EXISTS idx_customer_events_type ON customer_events(event_type);
        CREATE INDEX IF NOT EXISTS idx_customer_events_at ON customer_events(event_at);
        """
    )
    conn.commit()


def normalize_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v).strip() for v in value if str(v).strip())
    text = str(value).strip()
    return text or None


def normalize_tag(tag: str) -> str:
    return " ".join(tag.strip().split())


def split_tags(values: list[str] | str | None) -> list[str]:
    if not values:
        return []
    if isinstance(values, str):
        raw_values = [values]
    else:
        raw_values = values
    tags: list[str] = []
    for value in raw_values:
        for part in str(value).replace("，", ",").split(","):
            tag = normalize_tag(part)
            if tag and tag.lower() not in {t.lower() for t in tags}:
                tags.append(tag)
    return tags


def load_data(args: argparse.Namespace) -> dict[str, Any]:
    if args.data:
        return json.loads(args.data)
    if args.file:
        return json.loads(Path(args.file).read_text(encoding="utf-8"))
    raise SystemExit("Provide --data JSON or --file JSON.")


def append_unique(existing: str | None, incoming: str | None, separator: str = " | ") -> str | None:
    if not incoming:
        return existing
    if not existing:
        return incoming
    existing_parts = [p.strip() for p in existing.split(separator) if p.strip()]
    incoming_parts = [p.strip() for p in incoming.split(separator) if p.strip()]
    lowered = {p.lower() for p in existing_parts}
    for part in incoming_parts:
        if part.lower() not in lowered:
            existing_parts.append(part)
            lowered.add(part.lower())
    return separator.join(existing_parts)


def find_match(conn: sqlite3.Connection, data: dict[str, Any]) -> sqlite3.Row | None:
    checks = [
        ("email", normalize_text(data.get("email"))),
        ("whatsapp", normalize_text(data.get("whatsapp"))),
        ("phone", normalize_text(data.get("phone"))),
    ]
    for field, value in checks:
        if value:
            row = conn.execute(
                f"SELECT * FROM customers WHERE lower({field}) = lower(?) LIMIT 1",
                (value,),
            ).fetchone()
            if row:
                return row

    name = normalize_text(data.get("name"))
    company = normalize_text(data.get("company"))
    if name and company:
        return conn.execute(
            "SELECT * FROM customers WHERE lower(name) = lower(?) AND lower(company) = lower(?) LIMIT 1",
            (name, company),
        ).fetchone()
    return None


def add_tags(conn: sqlite3.Connection, customer_id: int, tags: list[str]) -> list[str]:
    added: list[str] = []
    for tag in tags:
        before = conn.total_changes
        conn.execute(
            "INSERT OR IGNORE INTO customer_tags(customer_id, tag, created_at) VALUES (?, ?, ?)",
            (customer_id, tag, now_iso()),
        )
        if conn.total_changes > before:
            added.append(tag)
    return added


def add_event(
    conn: sqlite3.Connection,
    customer_id: int,
    event_type: str,
    content: str,
    event_at: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO customer_events(customer_id, event_type, content, event_at, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (customer_id, event_type, content, event_at or today_iso(), now_iso()),
    )


def upsert_customer(conn: sqlite3.Connection, data: dict[str, Any]) -> str:
    init_db(conn)
    clean = {field: normalize_text(data.get(field)) for field in CUSTOMER_FIELDS}
    tags = split_tags(data.get("tags"))
    existing = find_match(conn, data)
    timestamp = now_iso()

    if existing:
        updates: dict[str, str] = {}
        for field, value in clean.items():
            if not value:
                continue
            old = existing[field]
            if field in APPEND_FIELDS:
                merged = append_unique(old, value)
                if merged != old:
                    updates[field] = merged
            elif old != value:
                updates[field] = value

        if updates:
            updates["updated_at"] = timestamp
            assignments = ", ".join(f"{field} = ?" for field in updates)
            conn.execute(
                f"UPDATE customers SET {assignments} WHERE id = ?",
                (*updates.values(), existing["id"]),
            )

        added_tags = add_tags(conn, existing["id"], tags)
        event_type = normalize_text(data.get("event_type"))
        event_content = normalize_text(data.get("event_content"))
        if event_type and event_content:
            add_event(conn, existing["id"], event_type, event_content, normalize_text(data.get("event_at")))

        conn.commit()
        changed = sorted(set(updates.keys()) - {"updated_at"})
        display_data = {field: existing[field] for field in CUSTOMER_FIELDS}
        display_data.update({field: value for field, value in updates.items() if field in CUSTOMER_FIELDS})
        return format_upsert_result("Updated existing customer", existing["id"], display_data, changed, added_tags)

    insert_data = {field: clean[field] for field in CUSTOMER_FIELDS}
    insert_data["created_at"] = timestamp
    insert_data["updated_at"] = timestamp
    fields = list(insert_data.keys())
    placeholders = ", ".join("?" for _ in fields)
    conn.execute(
        f"INSERT INTO customers({', '.join(fields)}) VALUES ({placeholders})",
        tuple(insert_data[field] for field in fields),
    )
    customer_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    added_tags = add_tags(conn, customer_id, tags)

    event_type = normalize_text(data.get("event_type"))
    event_content = normalize_text(data.get("event_content"))
    if event_type and event_content:
        add_event(conn, customer_id, event_type, event_content, normalize_text(data.get("event_at")))

    conn.commit()
    created_fields = [field for field, value in clean.items() if value]
    return format_upsert_result("Inserted new customer", customer_id, clean, created_fields, added_tags)


def format_upsert_result(title: str, customer_id: int, data: dict[str, Any], fields: list[str], tags: list[str]) -> str:
    name = data.get("name") or "Unnamed contact"
    company = data.get("company") or "Company not recorded"
    country = data.get("country") or "Country not recorded"
    lines = [
        f"{title}: #{customer_id}",
        "",
        f"Customer: {name} | {company} | {country}",
    ]
    if data.get("email") or data.get("whatsapp") or data.get("phone"):
        contact = " / ".join(v for v in [data.get("email"), data.get("whatsapp"), data.get("phone")] if v)
        lines.append(f"Contact: {contact}")
    if fields:
        lines.append(f"Fields saved: {', '.join(fields)}")
    if tags:
        lines.append(f"Tags added: {', '.join(tags)}")
    return "\n".join(lines)


def build_search(args: argparse.Namespace) -> tuple[str, list[Any], dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []
    used: dict[str, Any] = {}

    def like(field: str, value: str | None, label: str | None = None) -> None:
        if value:
            where.append(f"lower(c.{field}) LIKE lower(?)")
            params.append(f"%{value}%")
            used[label or field] = value

    for field in [
        "name",
        "company",
        "email",
        "phone",
        "whatsapp",
        "country",
        "region",
        "city",
        "source",
        "stage",
        "priority",
        "destination_port",
    ]:
        like(field, getattr(args, field), field)

    like("interested_products", args.product, "product")
    like("target_price", args.target_price, "target_price")
    like("quantity", args.quantity, "quantity")
    like("packaging_requirements", args.packaging, "packaging")
    like("certification_requirements", args.certification, "certification")
    like("payment_terms", args.payment_terms, "payment_terms")
    like("trade_terms", args.trade_terms, "trade_terms")
    like("notes", args.notes, "notes")

    if args.query:
        keyword_fields = [
            "c.name",
            "c.company",
            "c.email",
            "c.phone",
            "c.whatsapp",
            "c.country",
            "c.region",
            "c.city",
            "c.source",
            "c.stage",
            "c.priority",
            "c.interested_products",
            "c.target_price",
            "c.quantity",
            "c.packaging_requirements",
            "c.certification_requirements",
            "c.payment_terms",
            "c.trade_terms",
            "c.destination_port",
            "c.notes",
            "EXISTS (SELECT 1 FROM customer_tags t WHERE t.customer_id = c.id AND lower(t.tag) LIKE lower(?))",
            "EXISTS (SELECT 1 FROM customer_events e WHERE e.customer_id = c.id AND lower(e.content) LIKE lower(?))",
        ]
        text_clauses = [f"lower({f}) LIKE lower(?)" for f in keyword_fields[:-2]]
        text_clauses.extend(keyword_fields[-2:])
        where.append("(" + " OR ".join(text_clauses) + ")")
        params.extend([f"%{args.query}%"] * len(keyword_fields))
        used["query"] = args.query

    for tag in args.tag or []:
        where.append("EXISTS (SELECT 1 FROM customer_tags t WHERE t.customer_id = c.id AND lower(t.tag) = lower(?))")
        params.append(tag)
        used.setdefault("tag", []).append(tag)

    if args.event_type:
        where.append("EXISTS (SELECT 1 FROM customer_events e WHERE e.customer_id = c.id AND lower(e.event_type) = lower(?))")
        params.append(args.event_type)
        used["event_type"] = args.event_type

    date_filters = [
        ("created_after", "c.created_at >= ?"),
        ("created_before", "c.created_at <= ?"),
        ("updated_after", "c.updated_at >= ?"),
        ("updated_before", "c.updated_at <= ?"),
        ("follow_up_after", "c.next_follow_up_at >= ?"),
        ("follow_up_before", "c.next_follow_up_at <= ?"),
    ]
    for attr, clause in date_filters:
        value = getattr(args, attr)
        if value:
            where.append(clause)
            params.append(value)
            used[attr] = value

    if args.stale_days is not None:
        cutoff = (date.today() - timedelta(days=args.stale_days)).isoformat()
        where.append(
            """
            NOT EXISTS (
                SELECT 1 FROM customer_events e
                WHERE e.customer_id = c.id AND e.event_at >= ?
            )
            """
        )
        params.append(cutoff)
        used["stale_days"] = args.stale_days

    sql = "SELECT c.* FROM customers c"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY COALESCE(c.next_follow_up_at, '9999-12-31') ASC, c.updated_at DESC, c.id DESC"
    return sql, params, used


def get_tags(conn: sqlite3.Connection, customer_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT tag FROM customer_tags WHERE customer_id = ? ORDER BY lower(tag)",
        (customer_id,),
    ).fetchall()
    return [row["tag"] for row in rows]


def get_recent_events(conn: sqlite3.Connection, customer_id: int, limit: int = 3) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT event_type, content, event_at
        FROM customer_events
        WHERE customer_id = ?
        ORDER BY event_at DESC, id DESC
        LIMIT ?
        """,
        (customer_id, limit),
    ).fetchall()


def compact_customer(conn: sqlite3.Connection, row: sqlite3.Row, index: int) -> list[str]:
    tags = get_tags(conn, row["id"])
    events = get_recent_events(conn, row["id"], 1)
    title = " | ".join(
        part
        for part in [
            row["name"] or f"Customer #{row['id']}",
            row["company"],
            row["country"],
        ]
        if part
    )
    lines = [f"{index}. {title}"]
    if tags:
        lines.append(f"   Tags: {', '.join(tags)}")
    lines.append(
        "   Stage: {stage} | Priority: {priority} | Source: {source}".format(
            stage=row["stage"] or "not recorded",
            priority=row["priority"] or "not recorded",
            source=row["source"] or "not recorded",
        )
    )
    contact = " / ".join(v for v in [row["email"], row["whatsapp"], row["phone"]] if v)
    if contact:
        lines.append(f"   Contact: {contact}")
    if row["interested_products"]:
        lines.append(f"   Interest: {row['interested_products']}")
    if events:
        event = events[0]
        lines.append(f"   Last event: {event['event_at']} {event['event_type']} - {event['content']}")
    if row["next_follow_up_at"]:
        lines.append(f"   Next follow-up: {row['next_follow_up_at']}")
    return lines


def format_search_results(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
    used: dict[str, Any],
    limit: int,
) -> str:
    if not rows:
        lines = ["No matching customer found."]
        if used:
            lines.extend(["", "Search used: " + ", ".join(f"{k}={v}" for k, v in used.items())])
        lines.append(
            "Suggested next step: record this customer if it is new, or try a broader keyword such as company, email, product, country, or tag."
        )
        return "\n".join(lines)

    shown = rows[:limit]
    lines = [f"Found {len(rows)} customer{'s' if len(rows) != 1 else ''}", ""]
    if len(rows) == 1:
        return format_customer_profile(conn, rows[0])
    for index, row in enumerate(shown, start=1):
        lines.extend(compact_customer(conn, row, index))
        lines.append("")
    if len(rows) > limit:
        lines.append(f"Showing first {limit}; {len(rows) - limit} more not shown.")
    return "\n".join(lines).rstrip()


def format_customer_profile(conn: sqlite3.Connection, row: sqlite3.Row) -> str:
    tags = get_tags(conn, row["id"])
    events = get_recent_events(conn, row["id"], 5)
    title = row["name"] or f"Customer #{row['id']}"
    lines = [
        f"Customer profile: {title}",
        "",
        f"ID: {row['id']}",
        f"Company: {row['company'] or 'not recorded'}",
        f"Country: {row['country'] or 'not recorded'}",
    ]
    contact = " / ".join(v for v in [row["email"], row["whatsapp"], row["phone"]] if v)
    lines.append(f"Contact: {contact or 'not recorded'}")
    lines.append(f"Tags: {', '.join(tags) if tags else 'not recorded'}")
    lines.append(f"Stage: {row['stage'] or 'not recorded'}")
    lines.append(f"Priority: {row['priority'] or 'not recorded'}")
    lines.append(f"Source: {row['source'] or 'not recorded'}")
    lines.append(f"Interested products: {row['interested_products'] or 'not recorded'}")
    requirements = "; ".join(
        value
        for value in [row["packaging_requirements"], row["certification_requirements"]]
        if value
    )
    lines.append(f"Requirements: {requirements or 'not recorded'}")
    lines.append(f"Trade terms: {row['trade_terms'] or 'not recorded'}")
    lines.append(f"Payment terms: {row['payment_terms'] or 'not recorded'}")
    lines.append(f"Target price: {row['target_price'] or 'not recorded'}")
    lines.append(f"Quantity: {row['quantity'] or 'not recorded'}")
    lines.append(f"Destination port: {row['destination_port'] or 'not recorded'}")
    lines.append(f"Next follow-up: {row['next_follow_up_at'] or 'not recorded'}")
    lines.append("")
    lines.append("Recent events:")
    if events:
        for event in events:
            lines.append(f"- {event['event_at']} {event['event_type']}: {event['content']}")
    else:
        lines.append("- none recorded")
    lines.append("")
    lines.append("Notes:")
    lines.append(row["notes"] or "not recorded")
    return "\n".join(lines)


def search_customers(conn: sqlite3.Connection, args: argparse.Namespace) -> str:
    init_db(conn)
    sql, params, used = build_search(args)
    rows = conn.execute(sql, params).fetchall()
    return format_search_results(conn, rows, used, args.limit)


def resolve_customer(conn: sqlite3.Connection, args: argparse.Namespace) -> sqlite3.Row | None:
    if getattr(args, "customer_id", None):
        return conn.execute("SELECT * FROM customers WHERE id = ?", (args.customer_id,)).fetchone()
    data = {
        "email": getattr(args, "email", None),
        "whatsapp": getattr(args, "whatsapp", None),
        "phone": getattr(args, "phone", None),
        "name": getattr(args, "name", None),
        "company": getattr(args, "company", None),
    }
    row = find_match(conn, data)
    if row:
        return row
    if getattr(args, "query", None):
        search_args = argparse.Namespace(**vars(args))
        search_args.limit = 2
        search_args.tag = []
        search_args.event_type = None
        for attr in [
            "country",
            "region",
            "city",
            "source",
            "stage",
            "priority",
            "destination_port",
            "product",
            "target_price",
            "quantity",
            "packaging",
            "certification",
            "payment_terms",
            "trade_terms",
            "notes",
            "created_after",
            "created_before",
            "updated_after",
            "updated_before",
            "follow_up_after",
            "follow_up_before",
            "stale_days",
        ]:
            if not hasattr(search_args, attr):
                setattr(search_args, attr, None)
        sql, params, _ = build_search(search_args)
        matches = conn.execute(sql, params).fetchall()
        if len(matches) == 1:
            return matches[0]
    return None


def show_customer(conn: sqlite3.Connection, args: argparse.Namespace) -> str:
    init_db(conn)
    row = resolve_customer(conn, args)
    if not row:
        return "No matching customer found. Try an id, email, WhatsApp, phone, company + name, or broader query."
    return format_customer_profile(conn, row)


def add_event_command(conn: sqlite3.Connection, args: argparse.Namespace) -> str:
    init_db(conn)
    row = resolve_customer(conn, args)
    if not row:
        return "No matching customer found. Add the customer first or provide a more specific identifier."
    add_event(conn, row["id"], args.type, args.content, args.event_at)
    updates: dict[str, str] = {"updated_at": now_iso()}
    if args.next_follow_up_at:
        updates["next_follow_up_at"] = args.next_follow_up_at
    if args.stage:
        updates["stage"] = args.stage
    assignments = ", ".join(f"{field} = ?" for field in updates)
    conn.execute(f"UPDATE customers SET {assignments} WHERE id = ?", (*updates.values(), row["id"]))
    added_tags = add_tags(conn, row["id"], split_tags(args.tag))
    conn.commit()
    lines = [
        f"Added event for #{row['id']}: {row['name'] or 'Unnamed contact'}",
        f"Event: {args.event_at or today_iso()} {args.type} - {args.content}",
    ]
    if args.next_follow_up_at:
        lines.append(f"Next follow-up: {args.next_follow_up_at}")
    if args.stage:
        lines.append(f"Stage updated: {args.stage}")
    if added_tags:
        lines.append(f"Tags added: {', '.join(added_tags)}")
    return "\n".join(lines)


def list_tags(conn: sqlite3.Connection) -> str:
    init_db(conn)
    rows = conn.execute(
        """
        SELECT tag, COUNT(*) AS count
        FROM customer_tags
        GROUP BY tag
        ORDER BY lower(tag)
        """
    ).fetchall()
    if not rows:
        return "No tags recorded yet."
    lines = ["Customer tags:"]
    for row in rows:
        lines.append(f"- {row['tag']} ({row['count']})")
    return "\n".join(lines)


def add_search_args(parser: argparse.ArgumentParser) -> None:
    for field in [
        "name",
        "company",
        "email",
        "phone",
        "whatsapp",
        "country",
        "region",
        "city",
        "source",
        "stage",
        "priority",
        "destination_port",
    ]:
        parser.add_argument(f"--{field.replace('_', '-')}", dest=field)
    parser.add_argument("--query")
    parser.add_argument("--tag", action="append")
    parser.add_argument("--product")
    parser.add_argument("--target-price")
    parser.add_argument("--quantity")
    parser.add_argument("--packaging")
    parser.add_argument("--certification")
    parser.add_argument("--payment-terms")
    parser.add_argument("--trade-terms")
    parser.add_argument("--notes")
    parser.add_argument("--event-type")
    parser.add_argument("--created-after")
    parser.add_argument("--created-before")
    parser.add_argument("--updated-after")
    parser.add_argument("--updated-before")
    parser.add_argument("--follow-up-after")
    parser.add_argument("--follow-up-before")
    parser.add_argument("--stale-days", type=int)
    parser.add_argument("--limit", type=int, default=10)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage local foreign-trade customer records.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help=f"SQLite DB path. Default: {DEFAULT_DB}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Create database tables.")

    upsert = subparsers.add_parser("upsert", help="Insert or update a customer from JSON data.")
    upsert.add_argument("--data", help="Customer JSON object.")
    upsert.add_argument("--file", help="Path to a JSON file.")

    search = subparsers.add_parser("search", help="Search customers with readable output.")
    add_search_args(search)

    show = subparsers.add_parser("show", help="Show one customer profile.")
    show.add_argument("--customer-id", type=int)
    show.add_argument("--email")
    show.add_argument("--whatsapp")
    show.add_argument("--phone")
    show.add_argument("--name")
    show.add_argument("--company")
    show.add_argument("--query")

    event = subparsers.add_parser("add-event", help="Add an event to a customer.")
    event.add_argument("--customer-id", type=int)
    event.add_argument("--email")
    event.add_argument("--whatsapp")
    event.add_argument("--phone")
    event.add_argument("--name")
    event.add_argument("--company")
    event.add_argument("--query")
    event.add_argument("--type", required=True)
    event.add_argument("--content", required=True)
    event.add_argument("--event-at")
    event.add_argument("--next-follow-up-at")
    event.add_argument("--stage")
    event.add_argument("--tag", action="append")

    subparsers.add_parser("list-tags", help="List all tags with counts.")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    conn = connect(args.db)
    try:
        if args.command == "init":
            init_db(conn)
            print(f"Customer database ready: {args.db}")
        elif args.command == "upsert":
            print(upsert_customer(conn, load_data(args)))
        elif args.command == "search":
            print(search_customers(conn, args))
        elif args.command == "show":
            print(show_customer(conn, args))
        elif args.command == "add-event":
            print(add_event_command(conn, args))
        elif args.command == "list-tags":
            print(list_tags(conn))
        else:
            parser.error(f"Unknown command: {args.command}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
