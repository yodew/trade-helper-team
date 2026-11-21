"""Atomic claims and acknowledgements for already-confirmed email plans."""

from __future__ import annotations

from pydantic import ValidationError

from .customer_operations import CustomerEvent, append_event
from .customer_time import next_customer_timestamp
from .database import CustomerDatabase, now_iso
from .email_models import DeliveryRow, PlanStatus, StoredPlan
from .email_prepare import PreparedBatch
from .email_values import EmailPlanError


def load_plan(database: CustomerDatabase, plan_id: str) -> StoredPlan:
    with database.connect(read_only=True) as conn:
        row = conn.execute("SELECT * FROM send_plans WHERE id=?", (plan_id,)).fetchone()
    if row is None:
        raise EmailPlanError(f"Send plan not found: {plan_id}")
    try:
        return StoredPlan.model_validate(dict(row))
    except ValidationError:
        raise EmailPlanError("The saved preview format is invalid. Generate a new preview.") from None


def claim_plan(database: CustomerDatabase, plan: StoredPlan, batch: PreparedBatch) -> tuple[DeliveryRow, ...]:
    with database.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        raw_rows = conn.execute("SELECT * FROM email_deliveries WHERE plan_id=? ORDER BY id", (plan.id,)).fetchall()
        try:
            rows = tuple(DeliveryRow.model_validate(dict(row)) for row in raw_rows)
        except ValidationError:
            raise EmailPlanError("Delivery records are invalid. Generate a new preview.") from None
        if any(row.status in {"sending", "unknown"} for row in rows):
            conn.execute("UPDATE email_deliveries SET status='unknown',error=? WHERE plan_id=? AND status='sending'", ("Previous delivery result is uncertain; verify before making a new preview.", plan.id))
            conn.execute("UPDATE send_plans SET status='needs_review',completed_at=? WHERE id=?", (now_iso(), plan.id))
            conn.commit()
            raise EmailPlanError("A previous delivery result is uncertain. Verify it before making a new preview; it will not be retried.")
        if batch.single_attempt and plan.status != "previewed":
            raise EmailPlanError("This workbench preview has already been used. Inspect its saved results.")
        if plan.status == "sending":
            conn.execute("UPDATE send_plans SET status='failed' WHERE id=? AND status='sending'", (plan.id,))
        elif plan.status not in {"previewed", "partial", "failed"}:
            raise EmailPlanError("This preview cannot be sent from its current state.")
        expected = {item.customer_id: item.email for item in batch.recipients}
        if set(expected) != {row.customer_id for row in rows}:
            raise EmailPlanError("The selected customers have changed. Generate a new preview.")
        for row in rows:
            customer = conn.execute("SELECT email FROM customers WHERE id=?", (row.customer_id,)).fetchone()
            if customer is None or customer[0] != expected[row.customer_id] or row.recipient_email != expected[row.customer_id]:
                raise EmailPlanError("A recipient address has changed. Generate a new preview.")
            if row.status not in {"pending", "failed", "sent"}:
                raise EmailPlanError("An unsupported delivery state requires manual review.")
        deliveries = tuple(row for row in rows if row.status in {"pending", "failed"})
        if not deliveries:
            conn.execute("UPDATE send_plans SET status='completed',completed_at=? WHERE id=?", (now_iso(), plan.id))
            conn.commit()
            raise EmailPlanError("This preview has already been sent; it will not be sent again.")
        result = conn.execute(
            "UPDATE send_plans SET status='sending',completed_at=NULL WHERE id=? AND plan_hash=? AND confirmation_hash=? AND status IN ('previewed','partial','failed')",
            (plan.id, plan.plan_hash, plan.confirmation_hash),
        )
        if result.rowcount != 1:
            raise EmailPlanError("The preview changed after confirmation. Reload and confirm the current preview.")
        conn.commit()
        return deliveries


def begin_delivery(database: CustomerDatabase, delivery: DeliveryRow, message_id: str) -> None:
    with database.connect() as conn:
        result = conn.execute("UPDATE email_deliveries SET status='sending',attempted_at=?,message_id=?,error=NULL WHERE id=? AND status IN ('pending','failed')", (now_iso(), message_id, delivery.id))
        if result.rowcount != 1:
            raise EmailPlanError("This delivery has already been claimed.")
        conn.commit()


def acknowledge_delivery(database: CustomerDatabase, delivery: DeliveryRow, event: CustomerEvent | None) -> None:
    with database.connect() as conn:
        result = conn.execute("UPDATE email_deliveries SET status='sent',sent_at=?,error=NULL WHERE id=? AND status='sending'", (now_iso(), delivery.id))
        if result.rowcount != 1:
            raise EmailPlanError("Delivery acknowledgement could not be recorded safely.")
        if event is not None:
            append_event(conn, event)
        else:
            row = conn.execute("SELECT updated_at FROM customers WHERE id=?", (delivery.customer_id,)).fetchone()
            if row is None:
                raise EmailPlanError("The customer changed during delivery; verify the delivery result.")
            conn.execute("UPDATE customers SET updated_at=? WHERE id=?", (next_customer_timestamp(row[0]), delivery.customer_id))
        conn.commit()


def mark_failure(database: CustomerDatabase, delivery: DeliveryRow, uncertain: bool) -> None:
    status = "unknown" if uncertain else "failed"
    message = "Delivery result is uncertain; verify before making a new preview." if uncertain else "SMTP definitively refused this message."
    with database.connect() as conn:
        conn.execute("UPDATE email_deliveries SET status=?,error=? WHERE id=? AND status='sending'", (status, message, delivery.id))
        conn.commit()


def fail_unfinished(database: CustomerDatabase, plan_id: str, *, preserve_pending: bool = False) -> None:
    with database.connect() as conn:
        conn.execute("UPDATE email_deliveries SET status='unknown',error=? WHERE plan_id=? AND status='sending'", ("Delivery result is uncertain; verify before making a new preview.", plan_id))
        if not preserve_pending:
            conn.execute("UPDATE email_deliveries SET status='failed',error=? WHERE plan_id=? AND status='pending'", ("SMTP session did not complete before this delivery started.", plan_id))
        conn.commit()


def finish_plan(database: CustomerDatabase, plan_id: str) -> tuple[dict[str, int], PlanStatus]:
    with database.connect() as conn:
        counts = {str(row[0]): int(row[1]) for row in conn.execute("SELECT status,COUNT(*) FROM email_deliveries WHERE plan_id=? GROUP BY status", (plan_id,))}
        status: PlanStatus
        if counts.get("unknown", 0) or counts.get("sending", 0):
            status = "needs_review"
        elif counts.get("failed", 0) or counts.get("pending", 0):
            status = "partial" if counts.get("sent", 0) else "failed"
        elif counts.get("sent", 0):
            status = "completed"
        else:
            status = "failed"
        conn.execute("UPDATE send_plans SET status=?,completed_at=? WHERE id=?", (status, now_iso(), plan_id))
        conn.commit()
        return counts, status
