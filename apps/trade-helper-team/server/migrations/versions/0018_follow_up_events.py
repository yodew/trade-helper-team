"""Classify existing and new customer follow-ups by their source event."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0018_follow_up_events"
down_revision: Final = "0017_mail_follow_ups"


def upgrade() -> None:
    op.add_column(
        "mail_deliveries",
        sa.Column("is_reply", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute("UPDATE mail_deliveries SET is_reply=true WHERE in_reply_to IS NOT NULL")
    op.add_column(
        "customer_follow_ups",
        sa.Column("event_type", sa.String(24), nullable=False, server_default="manual"),
    )
    op.execute("""
        UPDATE customer_follow_ups AS f
        SET event_type=CASE WHEN d.is_reply THEN 'email_reply_sent' ELSE 'email_sent' END
        FROM mail_deliveries AS d WHERE d.id=f.mail_delivery_id
    """)
    op.create_check_constraint(
        "customer_follow_ups_event_source",
        "customer_follow_ups",
        """
        (mail_delivery_id IS NULL AND event_type IN ('manual','phone','instant_message','meeting'))
        OR (mail_delivery_id IS NOT NULL AND event_type IN ('email_sent','email_reply_sent'))
        """,
    )


def downgrade() -> None:
    op.drop_constraint("customer_follow_ups_event_source", "customer_follow_ups", type_="check")
    op.drop_column("customer_follow_ups", "event_type")
    op.drop_column("mail_deliveries", "is_reply")
