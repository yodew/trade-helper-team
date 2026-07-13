from __future__ import annotations

import hashlib
import json
import os
import secrets
import smtplib
import ssl
import time
import uuid
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path
from string import Formatter
from typing import Any

from .attachments import AttachmentError, collect_sample_attachments, sha256_file
from .config import configured_path, load_config
from .database import CustomerDatabase, now_iso


class EmailPlanError(ValueError):
    pass


class SafeValues(dict[str, str]):
    def __missing__(self, key: str) -> str:
        raise EmailPlanError(f"Unknown template placeholder: {key}")


def render_template(template: str, values: dict[str, str]) -> str:
    formatter = Formatter()
    output: list[str] = []
    for literal, field_name, format_spec, conversion in formatter.parse(template):
        output.append(literal)
        if field_name is None:
            continue
        if "." in field_name or "[" in field_name:
            raise EmailPlanError(f"Unsafe template placeholder: {field_name}")
        value: Any = SafeValues(values)[field_name]
        if conversion == "r":
            value = repr(value)
        elif conversion == "s":
            value = str(value)
        if format_spec:
            value = format(value, format_spec)
        output.append(str(value))
    return "".join(output)


def template_fields(template: str) -> set[str]:
    return {field for _, field, _, _ in Formatter().parse(template) if field}


def _first_name(name: str | None) -> str:
    return name.strip().split()[0] if name and name.strip() else ""


def _template_values(customer: dict[str, Any], sender: dict[str, Any] | None = None) -> dict[str, str]:
    sender = sender or {}
    values = {key: str(customer.get(key) or "") for key in (
        "name", "company", "email", "country", "city", "source", "stage", "priority",
        "packaging_requirements", "certification_requirements", "trade_terms", "payment_terms", "destination_port",
    )}
    values["id"] = str(customer["id"])
    values["first_name"] = _first_name(customer.get("name"))
    values["interested_products"] = str(customer.get("interested_products") or "the sample options")
    values["sender_name"] = str(sender.get("from_name") or "")
    values["sender_company"] = str(sender.get("sender_company") or "")
    values["sender_email"] = str(sender.get("from_email") or "")
    return values


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def load_smtp_config(path: Path | None = None) -> dict[str, Any]:
    config: dict[str, Any] = {}
    selected = path or configured_path("smtp_config")
    if selected.exists():
        loaded = json.loads(selected.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise EmailPlanError(f"SMTP config must contain a JSON object: {selected}")
        config.update(loaded)
    mapping = {
        "host": "SMTP_HOST", "port": "SMTP_PORT", "username": "SMTP_USERNAME",
        "password": "SMTP_PASSWORD", "from_email": "SMTP_FROM_EMAIL", "from_name": "SMTP_FROM_NAME",
        "reply_to": "SMTP_REPLY_TO", "sender_company": "SMTP_SENDER_COMPANY",
    }
    for key, env_name in mapping.items():
        if not config.get(key) and os.getenv(env_name):
            config[key] = os.environ[env_name]
    for key, env_name in {"use_tls": "SMTP_USE_TLS", "use_ssl": "SMTP_USE_SSL"}.items():
        if key not in config and os.getenv(env_name):
            config[key] = os.environ[env_name].casefold() in {"1", "true", "yes", "on"}
    if config.get("port"):
        config["port"] = int(config["port"])
    return config


def _validate_smtp(config: dict[str, Any]) -> None:
    missing = [field for field in ("host", "port", "from_email") if not config.get(field)]
    if missing:
        raise EmailPlanError("Missing SMTP fields: " + ", ".join(missing))
    if bool(config.get("use_ssl")) and bool(config.get("use_tls")):
        raise EmailPlanError("Choose either SMTP SSL or STARTTLS, not both.")


def _render_messages(customers: list[dict[str, Any]], subject_template: str, body_template: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for customer in customers:
        values = _template_values(customer)
        missing = sorted(
            field
            for field in template_fields(subject_template + "\n" + body_template)
            if field in {"name", "first_name", "company", "country", "city"} and not values.get(field)
        )
        if missing:
            raise EmailPlanError(
                f"Customer #{customer['id']} is missing template fields: {', '.join(missing)}. "
                "Use a neutral template or complete the customer record before previewing."
            )
        messages.append({
            "customer_id": customer["id"],
            "name": customer.get("name"),
            "company": customer.get("company"),
            "email": customer["email"],
            "subject": render_template(subject_template, values).strip(),
            "body": render_template(body_template, values).strip(),
        })
    return messages


def create_send_plan(
    *,
    sample_dir: Path,
    subject_template: str,
    body_template: str,
    customer_ids: list[int] | None = None,
    filters: dict[str, Any] | None = None,
    customer_db: Path | None = None,
    out_dir: Path | None = None,
    include_all: bool = False,
) -> dict[str, Any]:
    config = load_config()
    database = CustomerDatabase(customer_db)
    database.initialize()
    if customer_ids:
        customers = [database.get(customer_id) for customer_id in dict.fromkeys(customer_ids)]
    elif filters:
        result = database.search(filters, limit=int(config["max_batch_recipients"]) + 1)
        if result["total"] > int(config["max_batch_recipients"]):
            raise EmailPlanError(f"Recipient selection exceeds the {config['max_batch_recipients']}-customer batch limit.")
        customers = result["customers"]
    else:
        raise EmailPlanError("Select recipients by customer_ids or customer database filters.")
    ready = [customer for customer in customers if customer.get("email")]
    skipped = [{"customer_id": c["id"], "reason": "missing email"} for c in customers if not c.get("email")]
    if not ready:
        raise EmailPlanError("No selected customers have an email address.")
    messages = _render_messages(ready, subject_template, body_template)
    bundle = collect_sample_attachments(
        sample_dir,
        out_dir or Path(str(config["outbox_dir"])),
        include_all=include_all,
        max_files=int(config["max_attachment_files"]),
        max_bytes=int(config["max_attachment_bytes"]),
    )
    plan_id = str(uuid.uuid4())
    token = secrets.token_urlsafe(24)
    created = datetime.now().replace(microsecond=0)
    expires = created + timedelta(hours=float(config["plan_expiry_hours"]))
    payload = {
        "plan_id": plan_id,
        "templates": {"subject": subject_template, "body": body_template},
        "attachment": {"manifest_path": str(bundle.manifest_path), "sha256": bundle.sha256, "file_count": bundle.file_count, "total_bytes": bundle.source_bytes, "files": list(bundle.files), "items": list(bundle.attachments)},
        "messages": messages,
        "skipped": skipped,
    }
    plan_hash = _hash_text(_canonical_json(payload))
    with database.connect() as conn:
        conn.execute(
            "INSERT INTO send_plans(id,plan_hash,confirmation_hash,status,attachment_path,attachment_sha256,payload_json,created_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (plan_id, plan_hash, _hash_text(token), "previewed", str(bundle.manifest_path), bundle.sha256, _canonical_json(payload), created.isoformat(sep=" "), expires.isoformat(sep=" ")),
        )
        for message in messages:
            conn.execute(
                "INSERT INTO email_deliveries(plan_id,customer_id,recipient_email,status) VALUES (?,?,?,?)",
                (plan_id, message["customer_id"], message["email"], "pending"),
            )
        conn.commit()
    return {**payload, "plan_hash": plan_hash, "confirmation_token": token, "expires_at": expires.isoformat(sep=" "), "status": "previewed"}


def revise_send_plan(
    plan_id: str,
    *,
    body_template: str,
    subject_template: str | None = None,
    customer_db: Path | None = None,
) -> dict[str, Any]:
    """Revise a previewed plan in place and invalidate its previous confirmation token."""
    config = load_config()
    database = CustomerDatabase(customer_db)
    database.initialize()
    with database.connect() as conn:
        plan = conn.execute("SELECT * FROM send_plans WHERE id=?", (plan_id,)).fetchone()
    if not plan:
        raise EmailPlanError(f"Send plan not found: {plan_id}")
    if plan["status"] != "previewed":
        raise EmailPlanError("Only an unsent preview can be revised.")
    if datetime.fromisoformat(plan["expires_at"]) < datetime.now():
        raise EmailPlanError("Send plan has expired. Preview the batch again.")
    payload = json.loads(plan["payload_json"])
    current_templates = payload.get("templates")
    if not current_templates:
        raise EmailPlanError("This older preview cannot be revised. Preview the batch again once.")
    selected_subject = subject_template if subject_template is not None else str(current_templates["subject"])
    customer_ids = [int(item["customer_id"]) for item in payload["messages"]]
    customers = [database.get(customer_id) for customer_id in customer_ids]
    payload["messages"] = _render_messages(customers, selected_subject, body_template)
    payload["templates"] = {"subject": selected_subject, "body": body_template}
    token = secrets.token_urlsafe(24)
    revised = datetime.now().replace(microsecond=0)
    expires = revised + timedelta(hours=float(config["plan_expiry_hours"]))
    plan_hash = _hash_text(_canonical_json(payload))
    with database.connect() as conn:
        conn.execute(
            "UPDATE send_plans SET plan_hash=?,confirmation_hash=?,payload_json=?,expires_at=? WHERE id=? AND status='previewed'",
            (plan_hash, _hash_text(token), _canonical_json(payload), expires.isoformat(sep=" "), plan_id),
        )
        if conn.total_changes != 1:
            raise EmailPlanError("The preview changed while it was being revised. Please try again.")
        conn.commit()
    return {**payload, "plan_hash": plan_hash, "confirmation_token": token, "expires_at": expires.isoformat(sep=" "), "status": "previewed", "revised_at": revised.isoformat(sep=" ")}


def get_send_plan(
    plan_id: str,
    confirmation_token: str,
    customer_db: Path | None = None,
) -> dict[str, Any]:
    """Reload an unsent plan for an app that received only the structured summary."""
    database = CustomerDatabase(customer_db)
    database.initialize()
    with database.connect() as conn:
        plan = conn.execute("SELECT * FROM send_plans WHERE id=?", (plan_id,)).fetchone()
    if not plan:
        raise EmailPlanError(f"Send plan not found: {plan_id}")
    if plan["status"] not in {"previewed", "completed", "partial", "failed"}:
        raise EmailPlanError(f"Send plan cannot be loaded from status: {plan['status']}")
    if plan["status"] == "previewed" and datetime.fromisoformat(plan["expires_at"]) < datetime.now():
        raise EmailPlanError("Send plan has expired. Preview the batch again.")
    if not secrets.compare_digest(plan["confirmation_hash"], _hash_text(confirmation_token)):
        raise EmailPlanError("Invalid confirmation token.")
    payload = json.loads(plan["payload_json"])
    with database.connect() as conn:
        counts = {row["status"]: row["count"] for row in conn.execute(
            "SELECT status,COUNT(*) AS count FROM email_deliveries WHERE plan_id=? GROUP BY status", (plan_id,)
        ).fetchall()}
    return {
        **payload,
        "plan_hash": plan["plan_hash"],
        "confirmation_token": confirmation_token,
        "expires_at": plan["expires_at"],
        "status": plan["status"],
        "counts": counts,
        "completed_at": plan["completed_at"] or "",
    }


def _build_message(item: dict[str, Any], attachments: list[dict[str, Any]], smtp: dict[str, Any], message_id: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((str(smtp.get("from_name") or smtp["from_email"]), str(smtp["from_email"])))
    message["To"] = formataddr((str(item.get("name") or item.get("company") or item["email"]), str(item["email"])))
    message["Subject"] = str(item["subject"])
    message["Message-ID"] = message_id
    if smtp.get("reply_to"):
        message["Reply-To"] = str(smtp["reply_to"])
    message.set_content(str(item["body"]))
    for attachment in attachments:
        content_type = str(attachment["content_type"])
        maintype, _, subtype = content_type.partition("/")
        message.add_attachment(
            Path(attachment["path"]).read_bytes(),
            maintype=maintype or "application",
            subtype=subtype or "octet-stream",
            filename=str(attachment["name"]),
        )
    return message


def send_plan(
    plan_id: str,
    confirmation_token: str,
    smtp_config_path: Path | None = None,
    customer_db: Path | None = None,
) -> dict[str, Any]:
    config = load_config()
    database = CustomerDatabase(customer_db)
    database.initialize()
    with database.connect() as conn:
        plan = conn.execute("SELECT * FROM send_plans WHERE id=?", (plan_id,)).fetchone()
    if not plan:
        raise EmailPlanError(f"Send plan not found: {plan_id}")
    if plan["status"] not in {"previewed", "partial", "failed"}:
        raise EmailPlanError(f"Send plan cannot be sent from status: {plan['status']}")
    if not secrets.compare_digest(plan["confirmation_hash"], _hash_text(confirmation_token)):
        raise EmailPlanError("Invalid confirmation token. Preview the batch again before sending.")
    if datetime.fromisoformat(plan["expires_at"]) < datetime.now():
        raise EmailPlanError("Send plan has expired. Preview the batch again.")
    manifest = Path(plan["attachment_path"])
    if not manifest.is_file() or sha256_file(manifest) != plan["attachment_sha256"]:
        raise AttachmentError("The previewed attachment manifest is missing or has changed.")
    payload = json.loads(plan["payload_json"])
    attachments = payload["attachment"]["items"]
    for attachment in attachments:
        path = Path(attachment["path"])
        if not path.is_file() or sha256_file(path) != attachment["sha256"]:
            raise AttachmentError(f"The previewed image is missing or has changed: {attachment['relative_path']}")
    smtp = load_smtp_config(smtp_config_path)
    _validate_smtp(smtp)
    items = {int(item["customer_id"]): item for item in payload["messages"]}
    with database.connect() as conn:
        deliveries = conn.execute(
            "SELECT * FROM email_deliveries WHERE plan_id=? AND status <> 'sent' ORDER BY id", (plan_id,)
        ).fetchall()
    results: list[dict[str, Any]] = []
    server_class = smtplib.SMTP_SSL if smtp.get("use_ssl") else smtplib.SMTP
    server_kwargs = {"host": smtp["host"], "port": smtp["port"], "timeout": 30}
    if smtp.get("use_ssl"):
        server_kwargs["context"] = ssl.create_default_context()
    try:
        with server_class(**server_kwargs) as server:
            if not smtp.get("use_ssl") and smtp.get("use_tls", True):
                server.starttls(context=ssl.create_default_context())
            if smtp.get("username"):
                if not smtp.get("password"):
                    raise EmailPlanError("SMTP password is required when username is configured.")
                server.login(smtp["username"], smtp["password"])
            for index, delivery in enumerate(deliveries):
                item = items[int(delivery["customer_id"])]
                message_id = make_msgid(domain=str(smtp["from_email"]).partition("@")[2] or None)
                attempted = now_iso()
                with database.connect() as conn:
                    conn.execute("UPDATE email_deliveries SET status='sending',attempted_at=?,message_id=?,error=NULL WHERE id=?", (attempted, message_id, delivery["id"]))
                    conn.commit()
                try:
                    server.send_message(_build_message(item, attachments, smtp, message_id))
                except Exception as exc:
                    with database.connect() as conn:
                        conn.execute("UPDATE email_deliveries SET status='failed',error=? WHERE id=?", (str(exc)[:1000], delivery["id"]))
                        conn.commit()
                    results.append({"customer_id": delivery["customer_id"], "status": "failed", "error": str(exc)})
                else:
                    sent_at = now_iso()
                    with database.connect() as conn:
                        conn.execute("UPDATE email_deliveries SET status='sent',sent_at=? WHERE id=?", (sent_at, delivery["id"]))
                        if config.get("record_send_events", True):
                            conn.execute(
                                "INSERT INTO customer_events(customer_id,event_type,content,event_at,created_at) VALUES (?,?,?,?,?)",
                                (delivery["customer_id"], "sample_email_sent", f"Sent sample email: {item['subject']}; attachments: {len(attachments)} image(s)", sent_at[:10], sent_at),
                            )
                            conn.execute("UPDATE customers SET updated_at=? WHERE id=?", (sent_at, delivery["customer_id"]))
                        conn.commit()
                    results.append({"customer_id": delivery["customer_id"], "status": "sent", "message_id": message_id})
                if index + 1 < len(deliveries) and float(config.get("send_delay_seconds", 0)) > 0:
                    time.sleep(float(config["send_delay_seconds"]))
    except Exception as exc:
        with database.connect() as conn:
            conn.execute("UPDATE email_deliveries SET status='failed',error=? WHERE plan_id=? AND status IN ('pending','sending')", (str(exc)[:1000], plan_id))
            conn.commit()
        if isinstance(exc, EmailPlanError):
            raise
        raise EmailPlanError(f"SMTP session failed: {exc}") from exc
    with database.connect() as conn:
        counts = {row["status"]: row["count"] for row in conn.execute("SELECT status,COUNT(*) AS count FROM email_deliveries WHERE plan_id=? GROUP BY status", (plan_id,)).fetchall()}
        status = "completed" if counts.get("failed", 0) == 0 else ("partial" if counts.get("sent", 0) else "failed")
        conn.execute("UPDATE send_plans SET status=?,completed_at=? WHERE id=?", (status, now_iso(), plan_id))
        conn.commit()
    return {"plan_id": plan_id, "status": status, "counts": counts, "deliveries": results}
