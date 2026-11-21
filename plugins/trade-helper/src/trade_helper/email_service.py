from __future__ import annotations

import json
import re
import secrets
import smtplib as smtplib
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from string import Formatter
from typing import Any, Final
from pydantic import ValidationError

from .attachments import collect_sample_attachments
from .config import load_config
from .database import CustomerDatabase
from .email_delivery import send_confirmed
from .email_models import SendLimits, SendRequest, SendResponse
from .email_smtp import load_smtp_config as load_smtp_config
from .email_values import EmailPlanError as EmailPlanError
from .email_values import canonical_json as _canonical_json
from .email_values import hash_text as _hash_text


class SafeValues(dict[str, str]):
    def __missing__(self, key: str) -> str:
        raise EmailPlanError(f"Unknown template placeholder: {key}")


MAX_RENDERED_EMAIL_TEXT: Final = 65536


def _template_parts(template: str) -> tuple[tuple[str, str | None, str | None, str | None], ...]:
    try:
        return tuple(Formatter().parse(template))
    except ValueError:
        raise EmailPlanError("The template contains an invalid placeholder or unmatched brace.") from None


def render_template(template: str, values: dict[str, str]) -> str:
    safe_values = SafeValues(values)
    output: list[str] = []
    remaining = MAX_RENDERED_EMAIL_TEXT
    for literal, field_name, format_spec, conversion in _template_parts(template):
        parts = [literal]
        if field_name is not None:
            if "." in field_name or "[" in field_name:
                raise EmailPlanError("The template contains an unsupported placeholder.")
            value = safe_values[field_name]
            if conversion == "r":
                value = repr(value)
            if format_spec:
                for number in re.findall(r"\d+", format_spec):
                    significant = number.lstrip("0")
                    if len(significant) > 5 or int(significant or "0") > MAX_RENDERED_EMAIL_TEXT:
                        raise EmailPlanError("The template field width or precision exceeds the size limit.")
                try:
                    value = format(value, format_spec)
                except ValueError:
                    raise EmailPlanError("The template contains an invalid field format.") from None
            parts.append(value)
        remaining -= sum(map(len, parts))
        if remaining < 0:
            raise EmailPlanError("The rendered email exceeds the size limit.")
        output.extend(parts)
    return "".join(output)


def template_fields(template: str) -> set[str]:
    return {field for _, field, _, _ in _template_parts(template) if field}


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
    replace_preview: SendRequest | None = None,
    single_attempt: bool = False,
) -> dict[str, Any]:
    config = load_config()
    try:
        limits = SendLimits.model_validate(config)
    except ValidationError:
        raise EmailPlanError("Email preview limits are invalid. Repair configuration before previewing.") from None
    database = CustomerDatabase(customer_db)
    database.initialize()
    if customer_ids:
        if len(set(customer_ids)) > limits.max_batch_recipients:
            raise EmailPlanError(f"Recipient selection exceeds the {limits.max_batch_recipients}-customer batch limit.")
        customers = [database.get(customer_id) for customer_id in dict.fromkeys(customer_ids)]
    elif filters:
        result = database.search(filters, limit=min(limits.max_batch_recipients, 100))
        if result["total"] > limits.max_batch_recipients:
            raise EmailPlanError(f"Recipient selection exceeds the {limits.max_batch_recipients}-customer batch limit.")
        if result["total"] > len(result["customers"]):
            raise EmailPlanError("Select explicit customer IDs for a batch larger than one search page.")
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
        max_files=limits.max_attachment_files,
        max_bytes=limits.max_attachment_bytes,
    )
    plan_id = str(uuid.uuid4())
    token = secrets.token_urlsafe(24)
    created = datetime.now().replace(microsecond=0)
    expires = created + timedelta(hours=limits.plan_expiry_hours)
    payload = {
        "plan_id": plan_id,
        "templates": {"subject": subject_template, "body": body_template},
        "attachment": {"manifest_path": str(bundle.manifest_path), "sha256": bundle.sha256, "file_count": bundle.file_count, "total_bytes": bundle.source_bytes, "files": list(bundle.files), "items": list(bundle.attachments)},
        "messages": messages,
        "skipped": skipped,
    }
    if single_attempt:
        payload["single_attempt"] = True
    plan_hash = _hash_text(_canonical_json(payload))
    with database.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if replace_preview is not None:
            replacement = conn.execute(
                "UPDATE send_plans SET status='superseded' WHERE id=? AND confirmation_hash=? AND status='previewed'",
                (replace_preview.plan_id, _hash_text(replace_preview.confirmation_token)),
            )
            if replacement.rowcount != 1:
                raise EmailPlanError("The previous preview changed. Inspect it before preparing another preview.")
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
            "UPDATE send_plans SET plan_hash=?,confirmation_hash=?,payload_json=?,expires_at=? WHERE id=? AND status='previewed' AND plan_hash=?",
            (plan_hash, _hash_text(token), _canonical_json(payload), expires.isoformat(sep=" "), plan_id, plan["plan_hash"]),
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
    with database.connect(read_only=True) as conn:
        plan = conn.execute("SELECT * FROM send_plans WHERE id=?", (plan_id,)).fetchone()
        counts = {row["status"]: row["count"] for row in conn.execute(
            "SELECT status,COUNT(*) AS count FROM email_deliveries WHERE plan_id=? GROUP BY status", (plan_id,)
        ).fetchall()}
    if not plan:
        raise EmailPlanError(f"Send plan not found: {plan_id}")
    if plan["status"] not in {"previewed", "completed", "partial", "failed", "sending", "needs_review"}:
        raise EmailPlanError(f"Send plan cannot be loaded from status: {plan['status']}")
    if plan["status"] == "previewed" and datetime.fromisoformat(plan["expires_at"]) < datetime.now():
        raise EmailPlanError("Send plan has expired. Preview the batch again.")
    if not secrets.compare_digest(plan["confirmation_hash"], _hash_text(confirmation_token)):
        raise EmailPlanError("Invalid confirmation token.")
    payload = json.loads(plan["payload_json"])
    return {
        **payload,
        "plan_hash": plan["plan_hash"],
        "confirmation_token": confirmation_token,
        "expires_at": plan["expires_at"],
        "status": plan["status"],
        "counts": counts,
        "completed_at": plan["completed_at"] or "",
    }


def send_plan(
    plan_id: str,
    confirmation_token: str,
    smtp_config_path: Path | None = None,
    customer_db: Path | None = None,
) -> SendResponse:
    """Keep the original public arguments; delivery consumes one typed request."""
    return send_confirmed(SendRequest(plan_id, confirmation_token, smtp_config_path, customer_db))
