#!/usr/bin/env python3
"""Preview and send personalized sample emails to customers from the local CRM DB."""

from __future__ import annotations

import argparse
import json
import os
import smtplib
import sqlite3
import ssl
import sys
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from string import Formatter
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


def default_path(key: str, fallback: Path) -> Path:
    if path_from_config is not None:
        return path_from_config(key)
    return fallback


DEFAULT_CUSTOMER_DB = default_path("customer_db", PLUGIN_ROOT / "skills" / "customer-info-manager" / "data" / "customers.sqlite")
DEFAULT_OUT_DIR = default_path("outbox_dir", SKILL_DIR / "outbox")
DEFAULT_SMTP_CONFIG = default_path("smtp_config", SKILL_DIR / "config" / "smtp.json")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif"}


@dataclass
class Recipient:
    id: int
    name: str | None
    company: str | None
    email: str | None
    country: str | None
    city: str | None
    source: str | None
    stage: str | None
    priority: str | None
    interested_products: str | None
    packaging_requirements: str | None
    certification_requirements: str | None
    trade_terms: str | None
    payment_terms: str | None
    destination_port: str | None


class SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return ""


def connect_customer_db(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise SystemExit(f"Customer database not found: {path}")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def normalize_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def split_values(values: list[str] | None) -> list[str]:
    if not values:
        return []
    result: list[str] = []
    for value in values:
        for part in value.replace("，", ",").split(","):
            text = part.strip()
            if text:
                result.append(text)
    return result


def build_customer_query(args: argparse.Namespace) -> tuple[str, list[Any], dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []
    used: dict[str, Any] = {}

    customer_ids = split_values(args.customer_id)
    if customer_ids:
        placeholders = ", ".join("?" for _ in customer_ids)
        where.append(f"c.id IN ({placeholders})")
        params.extend(customer_ids)
        used["customer_id"] = customer_ids

    emails = split_values(args.email)
    if emails:
        placeholders = ", ".join("lower(?)" for _ in emails)
        where.append(f"lower(c.email) IN ({placeholders})")
        params.extend(emails)
        used["email"] = emails

    def like(field: str, value: str | None, label: str | None = None) -> None:
        if value:
            where.append(f"lower(c.{field}) LIKE lower(?)")
            params.append(f"%{value}%")
            used[label or field] = value

    for field in ["name", "company", "country", "city", "source", "stage", "priority"]:
        like(field, getattr(args, field), field)
    like("interested_products", args.product, "product")

    for tag in args.tag or []:
        where.append("EXISTS (SELECT 1 FROM customer_tags t WHERE t.customer_id = c.id AND lower(t.tag) = lower(?))")
        params.append(tag)
        used.setdefault("tag", []).append(tag)

    if args.query:
        fields = [
            "c.name",
            "c.company",
            "c.email",
            "c.country",
            "c.city",
            "c.source",
            "c.stage",
            "c.priority",
            "c.interested_products",
            "c.packaging_requirements",
            "c.certification_requirements",
            "c.trade_terms",
            "c.payment_terms",
            "c.destination_port",
            "c.notes",
        ]
        clauses = [f"lower({field}) LIKE lower(?)" for field in fields]
        clauses.append("EXISTS (SELECT 1 FROM customer_tags t WHERE t.customer_id = c.id AND lower(t.tag) LIKE lower(?))")
        clauses.append("EXISTS (SELECT 1 FROM customer_events e WHERE e.customer_id = c.id AND lower(e.content) LIKE lower(?))")
        where.append("(" + " OR ".join(clauses) + ")")
        params.extend([f"%{args.query}%"] * len(clauses))
        used["query"] = args.query

    if not where:
        raise SystemExit("Select recipients from customer-info-manager using --customer-id, --email, or search filters.")

    sql = """
        SELECT c.*
        FROM customers c
    """
    sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY c.company COLLATE NOCASE, c.name COLLATE NOCASE, c.id"
    return sql, params, used


def load_recipients(args: argparse.Namespace) -> tuple[list[Recipient], dict[str, Any]]:
    conn = connect_customer_db(args.customer_db)
    try:
        sql, params, used = build_customer_query(args)
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    recipients = [
        Recipient(
            id=row["id"],
            name=row["name"],
            company=row["company"],
            email=row["email"],
            country=row["country"],
            city=row["city"],
            source=row["source"],
            stage=row["stage"],
            priority=row["priority"],
            interested_products=row["interested_products"],
            packaging_requirements=row["packaging_requirements"],
            certification_requirements=row["certification_requirements"],
            trade_terms=row["trade_terms"],
            payment_terms=row["payment_terms"],
            destination_port=row["destination_port"],
        )
        for row in rows
    ]
    return recipients, used


def create_zip(sample_dir: Path, out_dir: Path, include_all: bool = False) -> Path:
    if not sample_dir.exists() or not sample_dir.is_dir():
        raise SystemExit(f"Sample directory not found: {sample_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    zip_path = out_dir / f"{sample_dir.name}-samples-{timestamp}.zip"
    files: list[Path] = []
    for path in sorted(sample_dir.rglob("*")):
        if not path.is_file() or path.name.startswith("."):
            continue
        if include_all or path.suffix.lower() in IMAGE_EXTENSIONS:
            files.append(path)
    if not files:
        raise SystemExit(f"No sample image files found in: {sample_dir}")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            zf.write(path, path.relative_to(sample_dir))
    return zip_path


def read_template(args: argparse.Namespace) -> tuple[str, str]:
    subject = args.subject_template
    if args.subject_template_file:
        subject = Path(args.subject_template_file).read_text(encoding="utf-8").strip()
    body = args.body_template
    if args.body_template_file:
        body = Path(args.body_template_file).read_text(encoding="utf-8")
    if not subject:
        raise SystemExit("Provide --subject-template or --subject-template-file.")
    if not body:
        raise SystemExit("Provide --body-template or --body-template-file.")
    return subject, body


def first_name(name: str | None) -> str:
    if not name:
        return ""
    return name.strip().split()[0]


def template_values(recipient: Recipient, smtp_config: dict[str, Any] | None = None) -> SafeDict:
    config = smtp_config or {}
    return SafeDict(
        {
            "id": str(recipient.id),
            "name": recipient.name or "",
            "first_name": first_name(recipient.name),
            "company": recipient.company or "",
            "email": recipient.email or "",
            "country": recipient.country or "",
            "city": recipient.city or "",
            "source": recipient.source or "",
            "stage": recipient.stage or "",
            "priority": recipient.priority or "",
            "interested_products": recipient.interested_products or "the sample options",
            "packaging_requirements": recipient.packaging_requirements or "",
            "certification_requirements": recipient.certification_requirements or "",
            "trade_terms": recipient.trade_terms or "",
            "payment_terms": recipient.payment_terms or "",
            "destination_port": recipient.destination_port or "",
            "sender_name": config.get("from_name") or os.getenv("SMTP_FROM_NAME", ""),
            "sender_company": config.get("sender_company") or os.getenv("SMTP_SENDER_COMPANY", ""),
            "sender_email": config.get("from_email") or os.getenv("SMTP_FROM_EMAIL", ""),
        }
    )


def render_template(template: str, values: SafeDict) -> str:
    formatter = Formatter()
    parts: list[str] = []
    for literal, field_name, format_spec, conversion in formatter.parse(template):
        parts.append(literal)
        if field_name is not None:
            value = values[field_name]
            if conversion == "r":
                value = repr(value)
            elif conversion == "s":
                value = str(value)
            if format_spec:
                value = format(value, format_spec)
            parts.append(str(value))
    return "".join(parts)


def load_smtp_config(path: Path | None) -> dict[str, Any]:
    config: dict[str, Any] = {}
    if path:
        config.update(json.loads(path.read_text(encoding="utf-8")))

    env_map = {
        "host": "SMTP_HOST",
        "port": "SMTP_PORT",
        "username": "SMTP_USERNAME",
        "password": "SMTP_PASSWORD",
        "from_email": "SMTP_FROM_EMAIL",
        "from_name": "SMTP_FROM_NAME",
        "reply_to": "SMTP_REPLY_TO",
        "sender_company": "SMTP_SENDER_COMPANY",
    }
    for key, env_name in env_map.items():
        if key not in config and os.getenv(env_name):
            config[key] = os.getenv(env_name)
    for key, env_name in {"use_tls": "SMTP_USE_TLS", "use_ssl": "SMTP_USE_SSL"}.items():
        if key not in config and os.getenv(env_name):
            config[key] = os.getenv(env_name, "").lower() in {"1", "true", "yes", "on"}
    if "port" in config:
        config["port"] = int(config["port"])
    return config


def validate_smtp_config(config: dict[str, Any]) -> None:
    missing = [key for key in ["host", "port", "username", "password", "from_email"] if not config.get(key)]
    if missing:
        raise SystemExit(f"Missing SMTP config fields: {', '.join(missing)}")


def build_message(
    recipient: Recipient,
    subject: str,
    body: str,
    zip_path: Path,
    smtp_config: dict[str, Any],
) -> EmailMessage:
    msg = EmailMessage()
    from_email = smtp_config["from_email"]
    from_name = smtp_config.get("from_name") or from_email
    msg["From"] = formataddr((from_name, from_email))
    msg["To"] = formataddr((recipient.name or recipient.company or recipient.email or "", recipient.email or ""))
    msg["Subject"] = subject
    if smtp_config.get("reply_to"):
        msg["Reply-To"] = smtp_config["reply_to"]
    msg.set_content(body)
    msg.add_attachment(
        zip_path.read_bytes(),
        maintype="application",
        subtype="zip",
        filename=zip_path.name,
    )
    return msg


def smtp_send(messages: list[EmailMessage], config: dict[str, Any]) -> None:
    validate_smtp_config(config)
    host = config["host"]
    port = config["port"]
    if config.get("use_ssl"):
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(host, port, context=context, timeout=30) as server:
            server.login(config["username"], config["password"])
            for message in messages:
                server.send_message(message)
        return

    with smtplib.SMTP(host, port, timeout=30) as server:
        if config.get("use_tls", True):
            server.starttls(context=ssl.create_default_context())
        server.login(config["username"], config["password"])
        for message in messages:
            server.send_message(message)


def record_sent_events(customer_db: Path, sent: list[Recipient], zip_path: Path, subject_by_id: dict[int, str]) -> None:
    conn = connect_customer_db(customer_db)
    try:
        now = datetime.now().replace(microsecond=0).isoformat(sep=" ")
        today = date.today().isoformat()
        for recipient in sent:
            conn.execute(
                """
                INSERT INTO customer_events(customer_id, event_type, content, event_at, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    recipient.id,
                    "sample_email_sent",
                    f"Sent sample email: {subject_by_id.get(recipient.id, '')}; attachment: {zip_path.name}",
                    today,
                    now,
                ),
            )
            conn.execute("UPDATE customers SET updated_at = ? WHERE id = ?", (now, recipient.id))
        conn.commit()
    finally:
        conn.close()


def body_excerpt(body: str, length: int = 220) -> str:
    text = " ".join(body.split())
    if len(text) <= length:
        return text
    return text[: length - 3].rstrip() + "..."


def run_preview_or_send(args: argparse.Namespace, do_send: bool) -> None:
    recipients, used_filters = load_recipients(args)
    if not recipients:
        print("No matching customers found.")
        print("Recipient filters: " + json.dumps(used_filters, ensure_ascii=False))
        return

    zip_path = create_zip(args.sample_dir, args.out_dir, args.include_all)
    smtp_config_path = args.smtp_config or (DEFAULT_SMTP_CONFIG if do_send else None)
    smtp_config = load_smtp_config(smtp_config_path) if smtp_config_path else {}
    subject_template, body_template = read_template(args)

    ready: list[tuple[Recipient, str, str]] = []
    skipped: list[tuple[Recipient, str]] = []
    for recipient in recipients:
        if not recipient.email:
            skipped.append((recipient, "missing email"))
            continue
        values = template_values(recipient, smtp_config)
        subject = render_template(subject_template, values).strip()
        body = render_template(body_template, values).strip()
        ready.append((recipient, subject, body))

    print(f"Mode: {'send' if do_send else 'preview'}")
    print(f"Matched customers: {len(recipients)}")
    print(f"Ready recipients: {len(ready)}")
    print(f"Skipped recipients: {len(skipped)}")
    print(f"Attachment ZIP: {zip_path}")
    print("")

    for index, (recipient, subject, body) in enumerate(ready, start=1):
        print(f"{index}. #{recipient.id} {recipient.name or 'Unnamed'} | {recipient.company or 'No company'} | {recipient.email}")
        print(f"   Subject: {subject}")
        print(f"   Body preview: {body_excerpt(body)}")
        print("")

    if skipped:
        print("Skipped:")
        for recipient, reason in skipped:
            print(f"- #{recipient.id} {recipient.name or recipient.company or 'Unnamed'}: {reason}")
        print("")

    if not do_send:
        print("Preview only. Run the same command with `send` and --smtp-config after confirming recipients and content.")
        return

    messages: list[EmailMessage] = []
    subject_by_id: dict[int, str] = {}
    for recipient, subject, body in ready:
        messages.append(build_message(recipient, subject, body, zip_path, smtp_config))
        subject_by_id[recipient.id] = subject

    smtp_send(messages, smtp_config)
    if args.record_events:
        record_sent_events(args.customer_db, [recipient for recipient, _, _ in ready], zip_path, subject_by_id)

    print(f"Sent sample emails: {len(messages)}")
    if args.record_events:
        print("Customer events recorded: sample_email_sent")


def write_config_template(output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    config = {
        "host": "smtp.example.com",
        "port": 587,
        "username": "sender@example.com",
        "password": "app-password",
        "from_email": "sender@example.com",
        "from_name": "Your Name",
        "reply_to": "sender@example.com",
        "use_tls": True,
        "use_ssl": False,
        "sender_company": "Your Company",
    }
    output.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"SMTP config template written: {output}")
    print("Do not commit real SMTP passwords.")


def add_recipient_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--customer-db", type=Path, default=DEFAULT_CUSTOMER_DB)
    parser.add_argument("--customer-id", action="append", help="Customer id. May be repeated or comma-separated.")
    parser.add_argument("--email", action="append", help="Email already present in the customer DB. May be repeated.")
    parser.add_argument("--name")
    parser.add_argument("--company")
    parser.add_argument("--country")
    parser.add_argument("--city")
    parser.add_argument("--source")
    parser.add_argument("--stage")
    parser.add_argument("--priority")
    parser.add_argument("--tag", action="append")
    parser.add_argument("--product")
    parser.add_argument("--query")


def add_email_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--sample-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--include-all", action="store_true", help="Zip all files, not only image files.")
    parser.add_argument("--subject-template")
    parser.add_argument("--subject-template-file", type=Path)
    parser.add_argument("--body-template")
    parser.add_argument("--body-template-file", type=Path)
    parser.add_argument("--smtp-config", type=Path)
    parser.add_argument("--record-events", action=argparse.BooleanOptionalAction, default=True)
    add_recipient_args(parser)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Preview and send sample-image ZIP emails to CRM customers.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    preview = subparsers.add_parser("preview", help="Create ZIP and preview personalized messages.")
    add_email_args(preview)

    send = subparsers.add_parser("send", help="Create ZIP and send personalized messages through SMTP.")
    add_email_args(send)

    config = subparsers.add_parser("config-template", help="Write an SMTP config JSON template.")
    config.add_argument("--output", type=Path, required=True)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command == "config-template":
        write_config_template(args.output)
    elif args.command == "preview":
        run_preview_or_send(args, do_send=False)
    elif args.command == "send":
        run_preview_or_send(args, do_send=True)
    else:
        raise SystemExit(f"Unknown command: {args.command}")


if __name__ == "__main__":
    main()
