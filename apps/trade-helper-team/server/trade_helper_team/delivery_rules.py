"""Delivery pacing and explicit contact preferences."""

from typing import Final

from sqlalchemy import text
from sqlalchemy.engine import Connection

ATTEMPTS: Final = """LEFT JOIN LATERAL (
    SELECT max(prior.started_at) AS last_start,
        count(*) FILTER (WHERE prior.started_at >=
            (date_trunc('day',now() AT TIME ZONE 'Asia/Shanghai') AT TIME ZONE 'Asia/Shanghai')) AS today
    FROM mail_batches AS history JOIN mail_deliveries AS prior ON prior.batch_id=history.id
    WHERE history.account_id=b.account_id AND lower(history.sender)=lower(b.sender)
        AND (m.daily_send_limit IS NOT NULL OR m.send_interval_seconds>0)
        AND prior.started_at >= LEAST(
            date_trunc('day',now() AT TIME ZONE 'Asia/Shanghai') AT TIME ZONE 'Asia/Shanghai',
            now()-interval '1 hour'
        )
) AS attempts ON TRUE"""

WAIT_REASON: Final = """CASE
    WHEN attempts.today >= m.daily_send_limit THEN 'daily_limit'
    WHEN attempts.last_start+make_interval(secs => m.send_interval_seconds)>now() THEN 'send_interval'
END"""


def lock_contact_address(connection: Connection, email: str) -> None:
    """Serialize stop changes with the queue's final decision for this address."""
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(lower(:email), 722))"), {"email": email})


def contact_is_stopped(connection: Connection, email: str) -> bool:
    return connection.execute(text("""
        SELECT stopped FROM mail_contact_preferences WHERE address_key=lower(:email)
    """), {"email": email}).scalar_one_or_none() is True
