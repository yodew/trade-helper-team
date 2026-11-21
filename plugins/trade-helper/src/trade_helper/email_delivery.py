"""Confirmed SMTP delivery with cross-process exclusion and uncertain-result stops."""

from __future__ import annotations

import secrets
import smtplib
import ssl
import time
from dataclasses import dataclass
from datetime import datetime
from email.utils import make_msgid

from pydantic import ValidationError
from typing_extensions import assert_never

from .config import load_config
from .customer_operations import CustomerEvent
from .customer_time import business_zone
from .database import CustomerDatabase
from .database_lock import database_lock, delivery_maintenance_lock
from .email_delivery_state import acknowledge_delivery, begin_delivery, claim_plan, fail_unfinished, finish_plan, load_plan, mark_failure
from .email_models import DeliveryResponse, DeliveryRow, SendLimits, SendRequest, SendResponse
from .email_prepare import PreparedBatch, build_message, prepare_batch
from .email_smtp import load_smtp_settings
from .email_values import EmailPlanError, hash_text
from .maintenance_models import MaintenanceError
from .runtime_activity import runtime_activity_lock


@dataclass(frozen=True, slots=True)
class DeliverySession:
    database: CustomerDatabase
    batch: PreparedBatch
    server: smtplib.SMTP


def _deliver(session: DeliverySession, delivery: DeliveryRow) -> DeliveryResponse:
    database, batch, server = session.database, session.batch, session.server
    # SMTP is irreversible; preparation happens before the durable 'sending' marker.
    recipient = next(item for item in batch.recipients if item.customer_id == delivery.customer_id)
    message_id = make_msgid(domain=batch.settings.from_email.partition("@")[2] or None)
    message = build_message(recipient, batch, message_id)
    begin_delivery(database, delivery, message_id)
    try:
        refused = server.send_message(message)
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as refusal:
        match refusal:
            case smtplib.SMTPRecipientsRefused():
                definitive = bool(refusal.recipients) and all(400 <= value[0] < 600 for value in refusal.recipients.values())
            case smtplib.SMTPSenderRefused() | smtplib.SMTPDataError():
                definitive = 400 <= refusal.smtp_code < 600
            case unexpected:
                assert_never(unexpected)
        mark_failure(database, delivery, uncertain=not definitive)
        if definitive:
            return {"customer_id": delivery.customer_id, "status": "failed", "error": "SMTP refused this message."}
        return {"customer_id": delivery.customer_id, "status": "unknown", "error": "SMTP response is ambiguous; verify before making a new preview."}
    except Exception:  # noqa: BLE001  # BROAD_EXCEPT_OK: transport outcome may be irreversible and must not be retried.
        mark_failure(database, delivery, uncertain=True)
        return {"customer_id": delivery.customer_id, "status": "unknown", "error": "Delivery result is uncertain; verify before making a new preview."}
    if refused:
        mark_failure(database, delivery, uncertain=False)
        return {"customer_id": delivery.customer_id, "status": "failed", "error": "SMTP refused this message."}
    event = CustomerEvent(
        delivery.customer_id, "sample_email_sent",
        f"Sent sample email: {recipient.subject}; attachments: {len(batch.attachments)} image(s)",
        timezone_name=database.timezone_name,
    ) if batch.limits.record_send_events else None
    try:
        acknowledge_delivery(database, delivery, event)
    except Exception:  # noqa: BLE001  # BROAD_EXCEPT_OK: accepted SMTP message with failed local acknowledgement is uncertain.
        mark_failure(database, delivery, uncertain=True)
        return {"customer_id": delivery.customer_id, "status": "unknown", "error": "Message may have been accepted; local acknowledgement failed. Verify before making a new preview."}
    return {"customer_id": delivery.customer_id, "status": "sent", "message_id": message_id}


def _send_locked(database: CustomerDatabase, request: SendRequest, limits: SendLimits) -> SendResponse:
    plan = load_plan(database, request.plan_id)
    if not secrets.compare_digest(plan.confirmation_hash, hash_text(request.confirmation_token)):
        raise EmailPlanError("Invalid confirmation token. Preview the batch again before sending.")
    if plan.expires_at < datetime.now(plan.expires_at.tzinfo):
        raise EmailPlanError("Send plan has expired. Preview the batch again.")
    settings = load_smtp_settings(request.smtp_config_path)
    batch = prepare_batch(plan, limits, settings)
    deliveries = claim_plan(database, plan, batch)
    results: list[DeliveryResponse] = []
    try:
        connection = smtplib.SMTP_SSL(settings.host, settings.port, timeout=30, context=ssl.create_default_context()) if settings.use_ssl else smtplib.SMTP(host=settings.host, port=settings.port, timeout=30)
        with connection as server:
            if settings.use_tls and not settings.use_ssl:
                server.starttls(context=ssl.create_default_context())
            if settings.username:
                server.login(settings.username, settings.password.get_secret_value())
            session = DeliverySession(database, batch, server)
            for index, delivery in enumerate(deliveries):
                result = _deliver(session, delivery)
                results.append(result)
                match result["status"]:
                    case "unknown":
                        break
                    case "sent" | "failed":
                        pass
                    case unexpected:
                        assert_never(unexpected)
                if index + 1 < len(deliveries) and limits.send_delay_seconds:
                    time.sleep(limits.send_delay_seconds)
    except Exception:  # noqa: BLE001  # BROAD_EXCEPT_OK: SMTP session boundary never exposes credential-bearing exception text.
        try:
            fail_unfinished(database, plan.id, preserve_pending=batch.single_attempt)
            finish_plan(database, plan.id)
        except Exception:  # noqa: BLE001  # BROAD_EXCEPT_OK: durable 'sending' markers remain non-retryable when storage is unavailable.
            raise EmailPlanError("Delivery state could not be saved. Verify delivery results before making a new preview.") from None
        raise EmailPlanError("SMTP session failed. Uncertain messages will not be retried; inspect delivery results.") from None
    counts, status = finish_plan(database, plan.id)
    return {"plan_id": plan.id, "status": status, "counts": counts, "deliveries": results}


def send_confirmed(request: SendRequest) -> SendResponse:
    try:
        limits = SendLimits.model_validate(load_config())
    except ValidationError:
        raise EmailPlanError("Send limits are invalid. Repair configuration before sending.") from None
    business_zone(limits.business_timezone)
    database = CustomerDatabase(request.customer_db, timezone_name=limits.business_timezone)
    lease = database.path.with_name(database.path.name + ".send-" + hash_text(request.plan_id))
    try:
        with runtime_activity_lock(), database_lock(lease, timeout=0), delivery_maintenance_lock(database.path):
            return _send_locked(database, request, limits)
    except MaintenanceError:
        raise EmailPlanError("Another send or maintenance operation is active. Inspect its result before trying again.") from None
